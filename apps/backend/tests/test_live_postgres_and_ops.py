"""Live PostgreSQL 16, ops scripts (backup/restore/doctor), and Docker build verification tests.

No mocks are used for PostgreSQL, migrations, backup/restore scripts, doctor, or Docker.
All disposable containers, temporary files, and built verification images are cleaned up in teardown.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Iterator
from urllib.parse import urlsplit, urlunsplit

import pytest
import uvicorn

from ago.db.migrations import (
    CHECKSUMS_FILE,
    MIGRATIONS_DIR,
    REQUIRED_CORE_TABLES,
    compute_normalized_sha256,
    discover_migrations,
    verify_migration_checksums,
)
from ago.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = REPO_ROOT / "scripts"
BACKEND_DIR = REPO_ROOT / "apps" / "backend"
DOCKERFILE_PATH = BACKEND_DIR / "Dockerfile"
POSTGRES_IMAGE = "postgres:16-alpine"
DOCKER_VERIFY_TAG = "ago-backend-verify:local"
PG_USER = "ago_test"
PG_PASSWORD = "ago_test_disposable_pw"
SOURCE_DB = "ago_source"
RESTORE_DB = "ago_restore_target"
EXPECTED_BASE_TABLE_COUNT = 35


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _find_free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    res = subprocess.run(
        ["docker", "info"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    return res.returncode == 0


def _rewrite_url_to_container_local(url: str) -> str:
    parts = urlsplit(url)
    userinfo = ""
    if parts.username is not None:
        userinfo = parts.username
        if parts.password is not None:
            userinfo = f"{userinfo}:{parts.password}"
        userinfo = f"{userinfo}@"
    netloc = f"{userinfo}127.0.0.1:5432"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _write_docker_pg_shims(bin_dir: Path, container_name: str) -> None:
    """Create thin executable shims for pg_dump/pg_restore backed by the live container."""
    bin_dir.mkdir(parents=True, exist_ok=True)

    pg_dump_shim = bin_dir / "pg_dump"
    pg_dump_shim.write_text(
        f"""#!/usr/bin/env python3
import subprocess, sys
from urllib.parse import urlsplit, urlunsplit

args = sys.argv[1:]
out_file = None
fwd = []
i = 0
while i < len(args):
    a = args[i]
    if a == "-f" and i + 1 < len(args):
        out_file = args[i + 1]
        i += 2
        continue
    if a.startswith("postgresql://") or a.startswith("postgres://"):
        p = urlsplit(a)
        ui = ""
        if p.username is not None:
            ui = p.username + (":" + p.password if p.password is not None else "") + "@"
        a = urlunsplit((p.scheme, ui + "127.0.0.1:5432", p.path, p.query, p.fragment))
    fwd.append(a)
    i += 1

cmd = ["docker", "exec", "{container_name}", "pg_dump", *fwd]
if out_file:
    with open(out_file, "wb") as fh:
        res = subprocess.run(cmd, stdout=fh, stderr=subprocess.PIPE, check=False)
    sys.stderr.buffer.write(res.stderr)
    sys.exit(res.returncode)
res = subprocess.run(cmd, check=False)
sys.exit(res.returncode)
""",
        encoding="utf-8",
    )
    pg_dump_shim.chmod(pg_dump_shim.stat().st_mode | stat.S_IXUSR)

    pg_restore_shim = bin_dir / "pg_restore"
    pg_restore_shim.write_text(
        f"""#!/usr/bin/env python3
import subprocess, sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

args = sys.argv[1:]
input_file = None
fwd = []
i = 0
while i < len(args):
    a = args[i]
    if a == "-d" and i + 1 < len(args):
        db_url = args[i + 1]
        p = urlsplit(db_url)
        ui = ""
        if p.username is not None:
            ui = p.username + (":" + p.password if p.password is not None else "") + "@"
        db_url = urlunsplit((p.scheme, ui + "127.0.0.1:5432", p.path, p.query, p.fragment))
        fwd.extend(["-d", db_url])
        i += 2
        continue
    if not a.startswith("-") and Path(a).is_file():
        input_file = a
        i += 1
        continue
    fwd.append(a)
    i += 1

cmd = ["docker", "exec", "-i", "{container_name}", "pg_restore", *fwd]
if input_file:
    with open(input_file, "rb") as fh:
        res = subprocess.run(cmd, stdin=fh, capture_output=True, check=False)
    sys.stdout.buffer.write(res.stdout)
    sys.stderr.buffer.write(res.stderr)
    sys.exit(res.returncode)
res = subprocess.run(cmd, check=False)
sys.exit(res.returncode)
""",
        encoding="utf-8",
    )
    pg_restore_shim.chmod(pg_restore_shim.stat().st_mode | stat.S_IXUSR)


def _psql_exec(container_name: str, dbname: str, sql: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            container_name,
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            PG_USER,
            "-d",
            dbname,
            "-t",
            "-A",
        ],
        input=sql,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _script_env(
    *,
    database_url: str,
    shim_dir: Path | None = None,
) -> dict[str, str]:
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{BACKEND_DIR}:{existing_pp}" if existing_pp else str(BACKEND_DIR)
    env["AGO_DATABASE_URL"] = database_url
    env["AGO_ENV"] = "development"
    env["AGO_BIND_HOST"] = "127.0.0.1"
    if shim_dir is not None:
        env["PATH"] = f"{shim_dir}:{env.get('PATH', '')}"
    return env


@pytest.fixture(scope="module")
def live_postgres(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, object]]:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    container_name = f"ago-pg-verify-{uuid.uuid4().hex[:10]}"
    shim_dir = tmp_path_factory.mktemp("pg_shims")
    host_port = _find_free_loopback_port()

    start_res = subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--name",
            container_name,
            "-e",
            f"POSTGRES_USER={PG_USER}",
            "-e",
            f"POSTGRES_PASSWORD={PG_PASSWORD}",
            "-e",
            f"POSTGRES_DB={SOURCE_DB}",
            "-p",
            f"127.0.0.1:{host_port}:5432",
            POSTGRES_IMAGE,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if start_res.returncode != 0:
        pytest.fail(f"Failed to start disposable Postgres container: {start_res.stderr}")

    try:
        ready = False
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            chk = subprocess.run(
                [
                    "docker",
                    "exec",
                    container_name,
                    "psql",
                    "-h",
                    "127.0.0.1",
                    "-p",
                    "5432",
                    "-U",
                    PG_USER,
                    "-d",
                    SOURCE_DB,
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-c",
                    "SELECT 1;",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if chk.returncode == 0:
                ready = True
                break
            time.sleep(0.5)
        assert ready, f"Postgres container {container_name} did not become ready within 30s"

        # Apply migrations 001..012 via psql -v ON_ERROR_STOP=1
        records = discover_migrations(MIGRATIONS_DIR)
        assert len(records) == 13
        for rec in records:
            res = _psql_exec(container_name, SOURCE_DB, rec.sql_content)
            assert res.returncode == 0, f"Migration {rec.filename} failed:\n{res.stderr}"

        # Create second empty database for restore verification
        create_db = _psql_exec(container_name, "postgres", f"CREATE DATABASE {RESTORE_DB};")
        assert create_db.returncode == 0, f"CREATE DATABASE failed:\n{create_db.stderr}"

        _write_docker_pg_shims(shim_dir, container_name)

        yield {
            "container_name": container_name,
            "host_port": host_port,
            "source_url": f"postgresql://{PG_USER}:{PG_PASSWORD}@127.0.0.1:{host_port}/{SOURCE_DB}",
            "restore_url": f"postgresql://{PG_USER}:{PG_PASSWORD}@127.0.0.1:{host_port}/{RESTORE_DB}",
            "shim_dir": shim_dir,
        }
    finally:
        subprocess.run(
            ["docker", "rm", "-f", container_name],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )


def test_migration_checksums_match_manifest() -> None:
    """All 12 migrations (001..012) must match checksums.json (LF-normalized SHA-256)."""
    manifest = json.loads(CHECKSUMS_FILE.read_text(encoding="utf-8"))
    expected: dict[str, str] = manifest["migrations"]
    assert len(expected) == 13

    records = discover_migrations(MIGRATIONS_DIR)
    assert [r.version for r in records] == [f"{i:03d}" for i in range(1, 14)]

    for rec in records:
        assert rec.filename in expected, f"Missing {rec.filename} in checksums.json"
        actual_sha = compute_normalized_sha256(rec.path.read_text(encoding="utf-8"))
        assert actual_sha == expected[rec.filename], (
            f"Checksum mismatch for {rec.filename}: {actual_sha} != {expected[rec.filename]}"
        )

    report = verify_migration_checksums()
    assert report.checksums_valid is True, f"verify_migration_checksums errors: {report.errors}"
    assert len(report.ordered_versions) == 13


def test_live_postgres_migrations_apply_and_create_34_tables(live_postgres: dict[str, object]) -> None:
    """Applying 001..012 via psql -v ON_ERROR_STOP=1 produces exactly 34 base tables."""
    container_name = str(live_postgres["container_name"])

    cnt_res = _psql_exec(
        container_name,
        SOURCE_DB,
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE';",
    )
    assert cnt_res.returncode == 0, cnt_res.stderr
    assert int(cnt_res.stdout.strip()) == EXPECTED_BASE_TABLE_COUNT

    names_res = _psql_exec(
        container_name,
        SOURCE_DB,
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name;",
    )
    assert names_res.returncode == 0, names_res.stderr
    actual_tables = set(names_res.stdout.strip().splitlines())
    missing = set(REQUIRED_CORE_TABLES) - actual_tables
    assert not missing, f"Missing required core tables in live PG: {sorted(missing)}"


def test_backup_and_restore_roundtrip_with_guards(
    live_postgres: dict[str, object],
    tmp_path: Path,
) -> None:
    """Verify backup_db.py manifest & no-overwrite guard, then restore_db.py into empty DB."""
    container_name = str(live_postgres["container_name"])
    source_url = str(live_postgres["source_url"])
    restore_url = str(live_postgres["restore_url"])
    shim_dir = live_postgres["shim_dir"]
    assert isinstance(shim_dir, Path)

    env = _script_env(database_url=source_url, shim_dir=shim_dir)
    backup_filename = "ago_verify.dump"
    dump_path = tmp_path / backup_filename
    manifest_path = tmp_path / f"{backup_filename}.manifest.json"

    # 1. Run backup_db.py against live source DB
    backup_res = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "backup_db.py"),
            "--output-dir",
            str(tmp_path),
            "--filename",
            backup_filename,
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert backup_res.returncode == 0, f"backup_db.py failed:\n{backup_res.stdout}\n{backup_res.stderr}"
    assert dump_path.is_file() and dump_path.stat().st_size > 0
    assert manifest_path.is_file()

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    actual_sha = _file_sha256(dump_path)
    assert manifest["sha256"] == actual_sha
    assert manifest["file_size_bytes"] == dump_path.stat().st_size
    assert PG_PASSWORD not in manifest.get("database_url_redacted", "")

    # 2. No-overwrite guard: re-running without --force must fail
    original_bytes = dump_path.read_bytes()
    overwrite_res = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "backup_db.py"),
            "--output-dir",
            str(tmp_path),
            "--filename",
            backup_filename,
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert overwrite_res.returncode == 1
    assert "refusing to overwrite" in overwrite_res.stderr.lower()
    assert dump_path.read_bytes() == original_bytes

    # 3. Restore confirmation guard: without --confirm-restore must fail
    unconfirmed_res = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "restore_db.py"),
            str(dump_path),
            "--target-db-url",
            restore_url,
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert unconfirmed_res.returncode == 1
    assert "--confirm-restore" in unconfirmed_res.stderr

    # 4. Run restore_db.py into second empty DB with --confirm-restore
    restore_res = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "restore_db.py"),
            str(dump_path),
            "--target-db-url",
            restore_url,
            "--confirm-restore",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert restore_res.returncode == 0, f"restore_db.py failed:\n{restore_res.stdout}\n{restore_res.stderr}"

    # 5. Verify table count=34 and full column schema match between source and restore DBs
    schema_query = (
        "SELECT table_name, column_name, data_type, is_nullable "
        "FROM information_schema.columns "
        "WHERE table_schema = 'public' "
        "ORDER BY table_name, ordinal_position;"
    )
    cnt_res = _psql_exec(
        container_name,
        RESTORE_DB,
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE';",
    )
    assert cnt_res.returncode == 0, cnt_res.stderr
    assert int(cnt_res.stdout.strip()) == EXPECTED_BASE_TABLE_COUNT

    src_schema = _psql_exec(container_name, SOURCE_DB, schema_query)
    dst_schema = _psql_exec(container_name, RESTORE_DB, schema_query)
    assert src_schema.returncode == 0 and dst_schema.returncode == 0
    assert src_schema.stdout == dst_schema.stdout


def test_doctor_live_health_server_and_db_checks(live_postgres: dict[str, object]) -> None:
    """Verify doctor.py against a live FastAPI health server + live PG, and unreachable PG."""
    source_url = str(live_postgres["source_url"])
    port = _find_free_loopback_port()

    app = create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    try:
        # Wait for live FastAPI /health/live
        live_ok = False
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health/live", timeout=2) as resp:
                    if resp.status == 200:
                        body = json.loads(resp.read().decode("utf-8"))
                        assert body["status"] == "alive"
                        live_ok = True
                        break
            except Exception:
                time.sleep(0.1)
        assert live_ok, "FastAPI health server did not come up in time"

        # 1. Run doctor.py against live PG (schema_migrations table not yet populated -> EXIT_MIGRATIONS_PENDING=30)
        res_live = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "doctor.py"), "--require-db"],
            env=_script_env(database_url=source_url),
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        assert res_live.returncode == 30, f"Unexpected doctor exit {res_live.returncode}:\n{res_live.stdout}\n{res_live.stderr}"
        payload_live = json.loads(res_live.stdout)
        assert payload_live["database_probe"]["connected"] is True
        assert payload_live["database_probe"]["readonly_verified"] is True
        assert payload_live["migrations"]["checksums_valid"] is True
        assert len(payload_live["migrations"]["pending_versions"]) == 13

        # 2. Bounded unreachable DB check -> EXIT_DB_UNREACHABLE=20
        dead_port = _find_free_loopback_port()
        dead_url = f"postgresql://{PG_USER}:{PG_PASSWORD}@127.0.0.1:{dead_port}/{SOURCE_DB}"
        res_dead = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "doctor.py"), "--require-db"],
            env=_script_env(database_url=dead_url),
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        assert res_dead.returncode == 20, f"Unexpected doctor exit {res_dead.returncode}:\n{res_dead.stdout}\n{res_dead.stderr}"
        payload_dead = json.loads(res_dead.stdout)
        assert payload_dead["status"] == "action_required"
        assert payload_dead["database_probe"]["connected"] is False
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_backend_dockerfile_builds_and_runs_as_non_root_65534() -> None:
    """Build apps/backend/Dockerfile, assert id -u == 65534, then remove the verification image."""
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    assert DOCKERFILE_PATH.is_file(), f"Dockerfile missing: {DOCKERFILE_PATH}"

    try:
        build_res = subprocess.run(
            [
                "docker",
                "build",
                "-f",
                str(DOCKERFILE_PATH),
                "-t",
                DOCKER_VERIFY_TAG,
                str(REPO_ROOT),
            ],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        assert build_res.returncode == 0, f"docker build failed:\n{build_res.stdout}\n{build_res.stderr}"

        uid_res = subprocess.run(
            ["docker", "run", "--rm", DOCKER_VERIFY_TAG, "id", "-u"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert uid_res.returncode == 0, f"docker run id -u failed:\n{uid_res.stderr}"
        assert uid_res.stdout.strip() == "65534", f"Expected UID 65534, got {uid_res.stdout.strip()!r}"
    finally:
        subprocess.run(
            ["docker", "rmi", "-f", DOCKER_VERIFY_TAG],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

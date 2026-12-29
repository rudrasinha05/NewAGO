"""Tests for architecture policy check, migrations checksums, core tables, constitutional laws, and FastAPI app mounts."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from ago.db.migrations import verify_migration_checksums, REQUIRED_CORE_TABLES
from ago.domain.constitution import CONSTITUTIONAL_LAWS, IMMUTABLE_LAW_IDS
from ago.main import create_app


def test_backend_architecture_policy_script() -> None:
    """Run check_backend_architecture.py and assert success with zero violations."""
    repo_root = Path(__file__).resolve().parent.parent.parent.parent
    script_path = repo_root / "check_backend_architecture.py"
    assert script_path.is_file(), f"check_backend_architecture.py not found at {script_path}"

    res = subprocess.run(
        [sys.executable, str(script_path)],
        capture_output=True,
        text=True,
        cwd=str(repo_root),
    )
    assert res.returncode == 0, f"Architecture check failed with exit code {res.returncode}:\n{res.stderr}"
    assert '"passed": true' in res.load() if hasattr(res, "load") else "passed" in res.stdout
    assert '"violation_count": 0' in res.stdout


def test_migrations_checksums_and_core_tables() -> None:
    """Verify all SQL migrations checksums are valid and 34+ required core tables are covered."""
    report = verify_migration_checksums()
    assert report.checksums_valid is True, f"Migration checksum verification failed: {report.errors}"
    assert len(report.ordered_versions) == 13, f"Expected 13 ordered migrations, found {len(report.ordered_versions)}"
    assert len(report.covered_tables) >= 34, f"Expected at least 34 covered tables, found {len(report.covered_tables)}"
    for tbl in REQUIRED_CORE_TABLES:
        assert tbl in report.covered_tables, f"Required core table {tbl!r} not found in migration DDL."


def test_constitutional_laws_invariant() -> None:
    """Verify exactly 7 constitutional laws with immutable laws defined."""
    assert len(CONSTITUTIONAL_LAWS) == 7
    expected_ids = {"LAW-001", "LAW-002", "LAW-003", "LAW-004", "LAW-005", "LAW-006", "LAW-007"}
    found_ids = {law.law_id for law in CONSTITUTIONAL_LAWS}
    assert found_ids == expected_ids
    assert len(IMMUTABLE_LAW_IDS) == 7


def test_fastapi_app_mounts_and_health_endpoints() -> None:
    """Verify create_app mounts /health/live, /health/ready, routers_core, and routers_exec."""
    app = create_app()
    client = TestClient(app)

    # Liveness probe
    res_live = client.get("/health/live")
    assert res_live.status_code == 200
    data_live = res_live.json()
    assert data_live["status"] == "alive"
    assert data_live["service"] == "ago-backend"

    # Readiness probe
    res_ready = client.get("/health/ready")
    assert res_ready.status_code in (200, 503)
    data_ready = res_ready.json()
    assert "status" in data_ready
    assert "migrations" in data_ready
    assert data_ready["migrations"]["checksums_valid"] is True

    # Check router mount reports
    mount_reports = getattr(app.state, "router_mount_reports", [])
    assert len(mount_reports) >= 2
    packages = {r["package"] for r in mount_reports}
    assert "ago.routers_core" in packages
    assert "ago.routers_exec" in packages

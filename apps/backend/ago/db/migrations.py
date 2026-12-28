"""Checksum-Verified Ordered SQL Migration Engine (S07 A07.02, A11.L01, LOC-002, LOC-010)."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ago.config import get_settings
from ago.db.pool import DatabasePool, DatabaseSession, GuardViolationError

MIGRATIONS_DIR: Path = Path(__file__).resolve().parent / "migrations"
CHECKSUMS_FILE: Path = MIGRATIONS_DIR / "checksums.json"
MIGRATION_FILENAME_RE = re.compile(r"^(?P<version>\d{3})_(?P<slug>[a-z0-9_]+)\.sql$")
CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?P<table>[a-z_][a-z0-9_]*)",
    re.IGNORECASE,
)
FORBIDDEN_NON_ADDITIVE_SQL_RE = re.compile(
    r"\b(DROP\s+TABLE|DROP\s+COLUMN|TRUNCATE\s+TABLE|TRUNCATE\s+[a-z_])\b",
    re.IGNORECASE,
)
ADVISORY_LOCK_KEY: int = 2026111007

REQUIRED_CORE_TABLES: tuple[str, ...] = (
    "tenants",
    "users",
    "rbac",
    "sessions",
    "departments",
    "employees",
    "board_seats",
    "constitution_dna",
    "skills",
    "skill_gaps",
    "projects",
    "project_modules",
    "stages",
    "tasks",
    "task_attempts",
    "approvals",
    "model_providers",
    "model_decisions",
    "qa_runs",
    "github_bindings",
    "releases",
    "bugs",
    "memory_records",
    "knowledge_nodes",
    "knowledge_edges",
    "events_outbox",
    "audit_logs",
    "virtual_credits",
    "marketplace_assets",
    "calendar_events",
    "digital_twin_snapshots",
)

SCHEMA_MIGRATIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version CHAR(3) PRIMARY KEY,
    filename TEXT NOT NULL UNIQUE,
    checksum_sha256 CHAR(64) NOT NULL,
    execution_ms INTEGER NOT NULL DEFAULT 0 CHECK (execution_ms >= 0),
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


class MigrationIntegrityError(RuntimeError):
    """Raised when migration ordering, checksum verification, or additive rules fail."""


@dataclass(frozen=True, slots=True)
class MigrationRecord:
    version: str
    slug: str
    filename: str
    path: Path
    checksum_sha256: str
    sql_content: str
    declared_tables: tuple[str, ...]


@dataclass
class MigrationStatusReport:
    checksums_valid: bool
    ordered_versions: list[str]
    applied_versions: list[str] = field(default_factory=list)
    pending_versions: list[str] = field(default_factory=list)
    drifted_versions: list[str] = field(default_factory=list)
    covered_tables: list[str] = field(default_factory=list)
    missing_required_tables: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def compute_normalized_sha256(sql_text: str) -> str:
    """Compute LF-normalized SHA-256 digest so Windows CRLF checkouts match Linux CI (LOC-007)."""
    normalized = sql_text.replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def discover_migrations(migrations_dir: Path = MIGRATIONS_DIR) -> list[MigrationRecord]:
    """Load and validate strictly contiguous ordered SQL migrations 001..N."""
    if not migrations_dir.is_dir():
        raise MigrationIntegrityError(f"Migrations directory missing: {migrations_dir}")

    records: list[MigrationRecord] = []
    for path in sorted(migrations_dir.glob("*.sql")):
        match = MIGRATION_FILENAME_RE.match(path.name)
        if not match:
            raise MigrationIntegrityError(
                f"Invalid migration filename {path.name!r}; expected NNN_snake_case.sql."
            )
        raw_sql = path.read_text(encoding="utf-8")
        if FORBIDDEN_NON_ADDITIVE_SQL_RE.search(raw_sql):
            raise MigrationIntegrityError(
                f"Migration {path.name} contains non-additive DROP/TRUNCATE SQL violating LOC-010."
            )
        tables = tuple(dict.fromkeys(m.group("table").lower() for m in CREATE_TABLE_RE.finditer(raw_sql)))
        records.append(
            MigrationRecord(
                version=match.group("version"),
                slug=match.group("slug"),
                filename=path.name,
                path=path,
                checksum_sha256=compute_normalized_sha256(raw_sql),
                sql_content=raw_sql.replace("\r\n", "\n"),
                declared_tables=tables,
            )
        )

    if not records:
        raise MigrationIntegrityError("No SQL migrations discovered.")

    for idx, rec in enumerate(records, start=1):
        expected_ver = f"{idx:03d}"
        if rec.version != expected_ver:
            raise MigrationIntegrityError(
                f"Non-contiguous migration ordering: expected version {expected_ver}, found {rec.version} ({rec.filename})."
            )

    return records


def verify_migration_checksums(
    migrations_dir: Path = MIGRATIONS_DIR,
    checksums_file: Path = CHECKSUMS_FILE,
) -> MigrationStatusReport:
    """Verify on-disk SQL migrations against checksums.json and required core table coverage (A07.02)."""
    errors: list[str] = []
    try:
        records = discover_migrations(migrations_dir)
    except MigrationIntegrityError as exc:
        return MigrationStatusReport(
            checksums_valid=False,
            ordered_versions=[],
            errors=[str(exc)],
        )

    if not checksums_file.is_file():
        return MigrationStatusReport(
            checksums_valid=False,
            ordered_versions=[r.version for r in records],
            errors=[f"Checksum manifest missing: {checksums_file}"],
        )

    manifest_data = json.loads(checksums_file.read_text(encoding="utf-8"))
    expected_map: dict[str, str] = manifest_data.get("migrations", {})
    drifted: list[str] = []

    disk_filenames = {r.filename for r in records}
    manifest_filenames = set(expected_map.keys())

    for missing_on_disk in sorted(manifest_filenames - disk_filenames):
        errors.append(f"Historical migration {missing_on_disk} removed from disk (violates LOC-010).")
    for untracked in sorted(disk_filenames - manifest_filenames):
        errors.append(f"Migration {untracked} is missing from checksums.json.")

    covered_tables_set: set[str] = set()
    for rec in records:
        covered_tables_set.update(rec.declared_tables)
        expected_sha = expected_map.get(rec.filename)
        if expected_sha and expected_sha != rec.checksum_sha256:
            drifted.append(rec.version)
            errors.append(
                f"Checksum drift in {rec.filename}: expected {expected_sha}, computed {rec.checksum_sha256}."
            )

    missing_tables = [t for t in REQUIRED_CORE_TABLES if t not in covered_tables_set]
    if missing_tables:
        errors.append(f"Missing required core schema tables: {missing_tables}")

    return MigrationStatusReport(
        checksums_valid=(len(errors) == 0 and len(drifted) == 0),
        ordered_versions=[r.version for r in records],
        drifted_versions=drifted,
        covered_tables=sorted(covered_tables_set),
        missing_required_tables=missing_tables,
        errors=errors,
    )


async def inspect_schema_readonly(session: DatabaseSession) -> MigrationStatusReport:
    """Read-only inspection of database schema_migrations vs on-disk checksums (LOC-002, A11.L01)."""
    report = verify_migration_checksums()
    if not session.is_connected:
        report.pending_versions = list(report.ordered_versions)
        return report

    reg = await session.fetch_one("SELECT to_regclass('public.schema_migrations')::text AS reg")
    if not reg or not reg.get("reg"):
        report.pending_versions = list(report.ordered_versions)
        return report

    applied_rows = await session.fetch_all(
        "SELECT version, filename, checksum_sha256 FROM schema_migrations ORDER BY version ASC"
    )
    records_by_version = {r.version: r for r in discover_migrations()}
    applied_versions: list[str] = []

    for row in applied_rows:
        ver = str(row["version"]).strip()
        applied_versions.append(ver)
        disk_rec = records_by_version.get(ver)
        if disk_rec is None:
            report.checksums_valid = False
            report.drifted_versions.append(ver)
            report.errors.append(
                f"Applied DB migration {ver} ({row['filename']}) is absent from local repository (LOC-010)."
            )
        elif str(row["checksum_sha256"]).strip() != disk_rec.checksum_sha256:
            report.checksums_valid = False
            report.drifted_versions.append(ver)
            report.errors.append(
                f"DB checksum mismatch for version {ver}: DB={row['checksum_sha256']} vs Disk={disk_rec.checksum_sha256}."
            )

    applied_set = set(applied_versions)
    report.applied_versions = applied_versions
    report.pending_versions = [v for v in report.ordered_versions if v not in applied_set]
    return report


async def apply_migrations(
    pool: DatabasePool,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Explicit additive migration runner with advisory locking and checksum verification (A07.02, LOC-010)."""
    preflight = verify_migration_checksums()
    if not preflight.checksums_valid:
        raise MigrationIntegrityError(
            f"Refusing to run migrations with invalid checksum manifest: {preflight.errors}"
        )

    records = discover_migrations()
    if dry_run:
        return {
            "dry_run": True,
            "checksums_valid": True,
            "migrations": [r.filename for r in records],
            "table_count": len(preflight.covered_tables),
        }

    opened = await pool.open()
    if not opened:
        raise GuardViolationError(
            "Cannot apply migrations: PostgreSQL connection unavailable or driver not installed."
        )

    newly_applied: list[str] = []
    async with pool.session(readonly=False) as sess:
        await sess.execute(f"SELECT pg_advisory_xact_lock({ADVISORY_LOCK_KEY})")
        await sess.execute(SCHEMA_MIGRATIONS_DDL)
        status = await inspect_schema_readonly(sess)
        if not status.checksums_valid:
            raise MigrationIntegrityError(
                f"Historical migration integrity check failed against live DB: {status.errors}"
            )

        pending_set = set(status.pending_versions)
        for rec in records:
            if rec.version not in pending_set:
                continue
            t0 = time.perf_counter()
            await sess.execute(rec.sql_content)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            await sess.execute(
                "INSERT INTO schema_migrations (version, filename, checksum_sha256, execution_ms) "
                "VALUES ($1, $2, $3, $4)",
                rec.version,
                rec.filename,
                rec.checksum_sha256,
                elapsed_ms,
            )
            newly_applied.append(rec.filename)

    return {
        "dry_run": False,
        "checksums_valid": True,
        "newly_applied": newly_applied,
        "total_migrations": len(records),
    }


class MigrationRunner:
    """Object-oriented facade over AGO's checksum-verified SQL migration subsystem."""

    def __init__(self, pool: DatabasePool | None = None) -> None:
        self.pool = pool or DatabasePool(get_settings())

    def verify_disk_checksums(self) -> MigrationStatusReport:
        return verify_migration_checksums()

    async def status(self) -> MigrationStatusReport:
        await self.pool.open()
        async with self.pool.session(readonly=True) as sess:
            return await inspect_schema_readonly(sess)

    async def upgrade(self, *, dry_run: bool = False) -> dict[str, Any]:
        return await apply_migrations(self.pool, dry_run=dry_run)


def cli_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AGO Checksum-Verified SQL Migration Tool (S07)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--verify-checksums", action="store_true", help="Verify on-disk SQL checksums & tables")
    group.add_argument("--status", action="store_true", help="Read-only inspection of DB migration ledger")
    group.add_argument("--apply", action="store_true", help="Apply pending verified additive SQL migrations")
    group.add_argument("--dry-run", action="store_true", help="Validate migration plan without touching DB")
    args = parser.parse_args(argv)

    if args.verify_checksums:
        rep = verify_migration_checksums()
        print(
            json.dumps(
                {
                    "checksums_valid": rep.checksums_valid,
                    "versions": rep.ordered_versions,
                    "covered_tables_count": len(rep.covered_tables),
                    "missing_required_tables": rep.missing_required_tables,
                    "errors": rep.errors,
                },
                indent=2,
            )
        )
        return 0 if rep.checksums_valid else 40

    runner = MigrationRunner()
    if args.dry_run:
        res = asyncio.run(runner.upgrade(dry_run=True))
        print(json.dumps(res, indent=2))
        return 0

    if args.status:
        rep = asyncio.run(runner.status())
        print(
            json.dumps(
                {
                    "checksums_valid": rep.checksums_valid,
                    "applied_versions": rep.applied_versions,
                    "pending_versions": rep.pending_versions,
                    "drifted_versions": rep.drifted_versions,
                    "errors": rep.errors,
                },
                indent=2,
            )
        )
        return 0 if rep.checksums_valid else 40

    if args.apply:
        res = asyncio.run(runner.upgrade(dry_run=False))
        print(json.dumps(res, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(cli_main())

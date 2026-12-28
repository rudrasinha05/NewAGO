"""Read-Only Local Preflight Doctor & Suspicious Record Provenance Reporter (A11.L02, LOC-002..008)."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from ago.config import ConfigSecurityError, AgoSettings, get_settings
from ago.db.migrations import inspect_schema_readonly, verify_migration_checksums
from ago.db.pool import DatabasePool, DatabaseSession

EXIT_OK = 0
EXIT_CONFIG_ERROR = 10
EXIT_DB_UNREACHABLE = 20
EXIT_MIGRATIONS_PENDING = 30
EXIT_CHECKSUM_MISMATCH = 40


def inspect_git_remote_vs_refs(repo_root: Path | None = None) -> dict[str, Any]:
    """LOC-008: Check git remote configuration separately from historical origin/develop refs."""
    cwd = repo_root or Path(__file__).resolve().parents[4]
    try:
        remotes = subprocess.run(
            ["git", "remote", "-v"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        branch = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        head_sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        return {
            "branch": branch.stdout.strip(),
            "head_sha": head_sha.stdout.strip(),
            "remotes": [line for line in remotes.stdout.splitlines() if line.strip()],
        }
    except Exception as exc:
        return {"error": str(exc)}


async def audit_suspicious_records_readonly(session: DatabaseSession) -> list[dict[str, Any]]:
    """LOC-006: Read-only report of suspicious/placeholder records with provenance; NEVER deletes rows."""
    if not session.is_connected:
        return []
    findings: list[dict[str, Any]] = []
    checks = (
        ("tenants", "slug", "SELECT id::text AS id, slug AS label, created_at::text AS created_at FROM tenants"),
        ("projects", "slug", "SELECT id::text AS id, slug AS label, created_at::text AS created_at FROM projects"),
        ("employees", "employee_code", "SELECT id::text AS id, employee_code AS label, created_at::text AS created_at FROM employees"),
    )
    suspicious_tokens = ("dummy", "mock", "fixture", "seed", "test_only", "placeholder")
    for table_name, field_name, query in checks:
        reg = await session.fetch_one("SELECT to_regclass($1)::text AS reg", f"public.{table_name}")
        if not reg or not reg.get("reg"):
            continue
        rows = await session.fetch_all(query)
        for row in rows:
            label = str(row.get("label", "")).lower()
            if any(tok in label for tok in suspicious_tokens):
                findings.append(
                    {
                        "table": table_name,
                        "field": field_name,
                        "record_id": row["id"],
                        "value": row["label"],
                        "created_at": row["created_at"],
                        "action_taken": "reported_only_never_deleted_pending_founder_decision",
                    }
                )
    return findings


async def run_doctor_preflight(
    settings: AgoSettings | None = None,
    *,
    require_db: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Execute read-only preflight checks and return (exit_code, diagnostic_report)."""
    cfg = settings or get_settings()
    try:
        config_warnings = cfg.validate_fail_closed()
    except ConfigSecurityError as exc:
        return EXIT_CONFIG_ERROR, {
            "status": "config_rejected",
            "exit_code": EXIT_CONFIG_ERROR,
            "error": str(exc),
        }

    disk_migrations = verify_migration_checksums()
    if not disk_migrations.checksums_valid:
        return EXIT_CHECKSUM_MISMATCH, {
            "status": "checksum_mismatch",
            "exit_code": EXIT_CHECKSUM_MISMATCH,
            "errors": disk_migrations.errors,
        }

    pool = DatabasePool(cfg)
    probe = await pool.check_connectivity_readonly()
    suspicious: list[dict[str, Any]] = []
    pending_versions = list(disk_migrations.ordered_versions)
    applied_versions: list[str] = []

    if probe.connected:
        async with pool.session(readonly=True) as sess:
            db_mig = await inspect_schema_readonly(sess)
            if not db_mig.checksums_valid:
                await pool.close()
                return EXIT_CHECKSUM_MISMATCH, {
                    "status": "db_checksum_mismatch",
                    "exit_code": EXIT_CHECKSUM_MISMATCH,
                    "errors": db_mig.errors,
                }
            applied_versions = db_mig.applied_versions
            pending_versions = db_mig.pending_versions
            suspicious = await audit_suspicious_records_readonly(sess)
    await pool.close()

    exit_code = EXIT_OK
    if require_db and not probe.connected:
        exit_code = EXIT_DB_UNREACHABLE
    elif require_db and pending_versions:
        exit_code = EXIT_MIGRATIONS_PENDING

    return exit_code, {
        "status": "ready" if exit_code == EXIT_OK else "action_required",
        "exit_code": exit_code,
        "config": cfg.redacted_summary(),
        "config_warnings": config_warnings,
        "migrations": {
            "checksums_valid": disk_migrations.checksums_valid,
            "total_on_disk": len(disk_migrations.ordered_versions),
            "covered_tables_count": len(disk_migrations.covered_tables),
            "applied_count": len(applied_versions),
            "pending_versions": pending_versions,
        },
        "database_probe": {
            "driver": probe.driver,
            "connected": probe.connected,
            "readonly_verified": probe.readonly_verified,
            "latency_ms": probe.latency_ms,
            "error": probe.error,
        },
        "suspicious_records_readonly": suspicious,
        "git_state": inspect_git_remote_vs_refs(),
    }


def cli_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AGO Read-Only Database & Environment Preflight Doctor")
    parser.add_argument(
        "--require-db",
        action="store_true",
        help="Return non-zero exit code if local PostgreSQL is unreachable or has pending migrations",
    )
    args = parser.parse_args(argv)
    code, payload = asyncio.run(run_doctor_preflight(require_db=args.require_db))
    print(json.dumps(payload, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(cli_main())

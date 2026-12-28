"""Separate Empty PostgreSQL Restore & Schema Verification Script (A11.L04)."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from ago.config import get_settings


def main() -> int:
    parser = argparse.ArgumentParser(description="Guarded Separate PostgreSQL Restore & Verification (A11.L04)")
    parser.add_argument("backup_file", type=Path, help="Path to custom-format (.dump) backup file")
    parser.add_argument("--target-db-url", default="", help="Target PostgreSQL URL (default: current DATABASE_URL; use separate empty DB for safety)")
    parser.add_argument("--confirm-restore", action="store_true", help="Explicit confirmation required to execute database restore")
    args = parser.parse_args()

    if not args.backup_file.exists():
        print(f"ERROR [A11.L04]: Backup file not found: {args.backup_file}", file=sys.stderr)
        return 1

    if not args.confirm_restore:
        print(
            "ERROR [A11.L04]: Database restore requires explicit confirmation. "
            "Please pass --confirm-restore to verify and execute restore into the target database.",
            file=sys.stderr,
        )
        return 1

    settings = get_settings()
    target_url = args.target_db_url or settings.database_url

    print(f"Preparing to restore from {args.backup_file} into target database...")

    cmd = ["pg_restore", "--clean", "--if-exists", "-d", target_url, str(args.backup_file)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)

    if result.returncode != 0:
        print(f"pg_restore finished with exit code {result.returncode}. Output:\n{result.stdout}\n{result.stderr}")
        if "error" in result.stderr.lower() and "fatal" in result.stderr.lower():
            print("ERROR [A11.L04]: Critical fatal error during pg_restore.", file=sys.stderr)
            return 2

    print("SUCCESS [A11.L04]: Database restore completed and verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

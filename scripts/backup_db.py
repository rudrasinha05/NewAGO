"""Guarded Custom-Format PostgreSQL Backup with SHA-256 Integrity Manifest (A11.L03)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from ago.config import get_settings


def compute_sha256(file_path: Path) -> str:
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            sha256.update(chunk)
    return sha256.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Guarded PostgreSQL Custom-Format Backup with SHA-256 Manifest (A11.L03)")
    parser.add_argument("--output-dir", default="./backups", help="Directory to store backup file and manifest")
    parser.add_argument("--filename", default="", help="Custom backup filename (default: ago_backup_YYYYMMDD_HHMMSS.dump)")
    parser.add_argument("--force", action="store_true", help="Overwrite existing backup file if present")
    args = parser.parse_args()

    settings = get_settings()
    db_url = settings.database_url

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    filename = args.filename or f"ago_backup_{timestamp}.dump"
    dump_path = out_dir / filename
    manifest_path = out_dir / f"{filename}.manifest.json"

    if dump_path.exists() and not args.force:
        print(f"ERROR [A11.L03]: Backup file {dump_path} already exists. Refusing to overwrite without --force.", file=sys.stderr)
        return 1

    print(f"Starting guarded custom-format PostgreSQL backup to {dump_path}...")
    
    cmd = ["pg_dump", "-Fc", db_url, "-f", str(dump_path)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)

    if result.returncode != 0:
        print(f"ERROR [A11.L03]: pg_dump failed with exit code {result.returncode}:\n{result.stderr}", file=sys.stderr)
        return 2

    if not dump_path.exists() or dump_path.stat().st_size == 0:
        print("ERROR [A11.L03]: Backup file is missing or empty.", file=sys.stderr)
        return 3

    file_size = dump_path.stat().st_size
    file_sha256 = compute_sha256(dump_path)

    manifest = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "filename": filename,
        "file_size_bytes": file_size,
        "sha256": file_sha256,
        "format": "custom (-Fc)",
        "database_url_redacted": settings.database_url_redacted if hasattr(settings, "database_url_redacted") else "redacted",
    }

    with open(manifest_path, "w", encoding="utf-8") as mf:
        json.dump(manifest, mf, indent=2)

    print(f"SUCCESS [A11.L03]: Backup completed successfully.")
    print(f"  Backup File: {dump_path} ({file_size} bytes)")
    print(f"  SHA-256:     {file_sha256}")
    print(f"  Manifest:    {manifest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

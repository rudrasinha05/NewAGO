"""Guarded Loopback-Only Startup Script with Read-Only Schema Preflight (A11.L01)."""

from __future__ import annotations

import argparse
import asyncio
import sys
import uvicorn

from ago.db.doctor import run_doctor_preflight


def main() -> int:
    parser = argparse.ArgumentParser(description="AGO Guarded Loopback Startup Runner (A11.L01)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (must be loopback unless --allow-non-loopback is passed)")
    parser.add_argument("--port", type=int, default=8000, help="Bind port")
    parser.add_argument("--allow-non-loopback", action="store_true", help="Explicitly permit non-loopback interface binding (production warning)")
    parser.add_argument("--skip-preflight", action="store_true", help="Skip read-only schema preflight check")
    parser.add_argument("--require-db", action="store_true", help="Require reachable DB and up-to-date schema during preflight")
    args = parser.parse_args()

    # Guard 1: Loopback-only enforcement
    loopback_hosts = {"127.0.0.1", "localhost", "::1"}
    if args.host not in loopback_hosts and not args.allow_non_loopback:
        print(
            f"ERROR [A11.L01]: Startup refused for non-loopback host '{args.host}'. "
            "AGO local runner strictly requires loopback (127.0.0.1 / localhost) unless --allow-non-loopback is explicitly specified.",
            file=sys.stderr,
        )
        return 10

    # Guard 2: Read-only schema preflight (NO automatic migrations)
    if not args.skip_preflight:
        print("Running read-only schema preflight before startup (no automatic migrations)...")
        exit_code, report = asyncio.run(run_doctor_preflight(require_db=args.require_db))
        print(f"Preflight status: {report.get('status')} (exit code: {exit_code})")
        if exit_code != 0 and args.require_db:
            print(
                f"ERROR [A11.L01]: Preflight check failed with exit code {exit_code}. "
                "Database is unreachable or migrations are pending. Run migrations explicitly with `ago-migrate`.",
                file=sys.stderr,
            )
            return exit_code

    print(f"Starting AGO FastAPI backend on {args.host}:{args.port} (loopback guarded, no auto-migrations)...")
    uvicorn.run("ago.main:app", host=args.host, port=args.port, reload=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())

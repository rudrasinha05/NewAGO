#!/usr/bin/env python3
"""Founder-started bounded durable AGO project runner (ACC-152).

Runs headless without a browser across stages 1-5 (`discovery`, `architecture`,
`implementation`, `quality`, `release`) with a hard <= 24-hour wall-clock bound
and atomic JSON state checkpointing for restart recovery.

Exit codes:
    0  Project completed all stages cleanly
    1  Unexpected fatal error
    2  Invalid CLI arguments (e.g., max-hours > 24 or missing title/brief)
    3  Paused cleanly — Founder approval or decision required
    4  Bounded runtime/step limit reached cleanly (checkpoint saved)
    5  Blocked / halted on unknown external outcome or conflict
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_ROOT = REPO_ROOT / "apps" / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from ago.projects import (  # noqa: E402
    ProjectOrchestrator,
    ProjectRecord,
    ProjectRunStatus,
    STAGE_ORDER,
)

MAX_ALLOWED_HOURS = 24.0

EXIT_COMPLETED = 0
EXIT_FATAL = 1
EXIT_INVALID_ARGS = 2
EXIT_FOUNDER_NEEDED = 3
EXIT_BOUND_REACHED = 4
EXIT_BLOCKED = 5


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(f"{path.suffix}.tmp.{os.getpid()}")
    tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp_path, path)


def _save_checkpoint(
    state_file: Path | None,
    record: ProjectRecord,
    steps_log: list[dict[str, Any]],
    *,
    exit_code: int,
    reason: str,
) -> None:
    if state_file is None:
        return
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "saved_at": _utc_now(),
        "exit_code": exit_code,
        "reason": reason,
        "stage_order": [s.value for s in STAGE_ORDER],
        "project": record.model_dump(mode="json"),
        "steps_executed": steps_log,
    }
    _atomic_write_json(state_file, payload)


def _load_checkpoint(state_file: Path) -> tuple[ProjectRecord, list[dict[str, Any]]]:
    raw = json.loads(state_file.read_text(encoding="utf-8"))
    record = ProjectRecord.model_validate(raw["project"])
    steps_log = list(raw.get("steps_executed", []))
    return record, steps_log


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ago_project_runner",
        description="Founder-started bounded durable AGO project runner (max 24h, no browser required).",
    )
    parser.add_argument("--title", help="Project title (required for new project).")
    parser.add_argument("--brief", help="Founder brief text (required for new project).")
    parser.add_argument("--brief-file", type=Path, help="Path to file containing Founder brief text.")
    parser.add_argument("--project-id", help="Resume an existing project ID from --state-file.")
    parser.add_argument("--tenant-id", default="default-tenant", help="Tenant identifier.")
    parser.add_argument("--founder-id", default="founder-01", help="Founder actor identifier.")
    parser.add_argument("--budget", type=float, default=1000.0, help="Virtual credit budget (not real currency).")
    parser.add_argument(
        "--max-hours",
        type=float,
        default=24.0,
        help="Hard wall-clock runtime bound in hours (must be > 0 and <= 24.0).",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=30,
        help="Maximum orchestrator steps to execute in this bounded run.",
    )
    parser.add_argument(
        "--state-file",
        type=Path,
        help="Optional JSON checkpoint file for durable pause/resume across restarts.",
    )
    parser.add_argument(
        "--approve-plan",
        action="store_true",
        help="Explicit Founder flag authorizing module plan approval if paused at architecture gate.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate configuration and print planned stages without executing steps.",
    )
    return parser


def _print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def run_cli(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.max_hours <= 0.0 or args.max_hours > MAX_ALLOWED_HOURS:
        print(
            f"ERROR: --max-hours must be > 0 and <= {MAX_ALLOWED_HOURS} (got {args.max_hours}).",
            file=sys.stderr,
        )
        return EXIT_INVALID_ARGS

    if args.max_steps < 1:
        print(f"ERROR: --max-steps must be >= 1 (got {args.max_steps}).", file=sys.stderr)
        return EXIT_INVALID_ARGS

    brief_text = args.brief
    if args.brief_file is not None:
        if not args.brief_file.is_file():
            print(f"ERROR: --brief-file not found: {args.brief_file}", file=sys.stderr)
            return EXIT_INVALID_ARGS
        brief_text = args.brief_file.read_text(encoding="utf-8")

    resuming = bool(args.state_file and args.state_file.is_file())
    if not resuming and (not args.title or not brief_text):
        print(
            "ERROR: New project runs require --title and either --brief or --brief-file (or an existing --state-file to resume).",
            file=sys.stderr,
        )
        return EXIT_INVALID_ARGS

    if args.dry_run:
        _print_json(
            {
                "mode": "dry_run",
                "resuming": resuming,
                "max_hours": args.max_hours,
                "max_steps": args.max_steps,
                "stage_order": [s.value for s in STAGE_ORDER],
                "state_file": str(args.state_file) if args.state_file else None,
            }
        )
        return EXIT_COMPLETED

    orchestrator = ProjectOrchestrator()
    steps_log: list[dict[str, Any]] = []

    try:
        if resuming and args.state_file is not None:
            record, steps_log = _load_checkpoint(args.state_file)
            if args.project_id and record.project_id != args.project_id:
                print(
                    f"ERROR: Checkpoint project_id {record.project_id!r} != --project-id {args.project_id!r}.",
                    file=sys.stderr,
                )
                return EXIT_INVALID_ARGS
            orchestrator.import_project(record)
            orchestrator.recover_interrupted_work(record.project_id)
            project_id = record.project_id
        else:
            record = orchestrator.intake_founder_brief(
                title=str(args.title).strip(),
                brief=str(brief_text).strip(),
                tenant_id=args.tenant_id,
                founder_id=args.founder_id,
                virtual_credit_budget=args.budget,
            )
            project_id = record.project_id

        deadline = time.monotonic() + (args.max_hours * 3600.0)
        exit_code = EXIT_BOUND_REACHED
        reason = "max_steps_reached"
        plan_approved_once = False

        for _ in range(args.max_steps):
            if time.monotonic() >= deadline:
                exit_code = EXIT_BOUND_REACHED
                reason = "max_hours_reached"
                break

            result = orchestrator.next_safe_step(project_id)
            entry = asdict(result)
            entry["project_status"] = result.project_status.value
            entry["current_stage"] = result.current_stage.value
            entry["current_phase"] = result.current_phase.value
            entry["timestamp"] = _utc_now()
            steps_log.append(entry)

            current_record = orchestrator.get_project(project_id)

            if result.project_status == ProjectRunStatus.COMPLETED:
                exit_code = EXIT_COMPLETED
                reason = "project_completed"
                _save_checkpoint(args.state_file, current_record, steps_log, exit_code=exit_code, reason=reason)
                break

            if result.project_status == ProjectRunStatus.BLOCKED:
                exit_code = EXIT_BLOCKED
                reason = f"blocked:{result.action_taken}"
                _save_checkpoint(args.state_file, current_record, steps_log, exit_code=exit_code, reason=reason)
                break

            if result.stopped_for_founder or result.project_status == ProjectRunStatus.FOUNDER_NEEDED:
                if args.approve_plan and not plan_approved_once and result.current_phase.value == "founder_approval":
                    orchestrator.approve_module_plan(project_id, founder_id=args.founder_id)
                    plan_approved_once = True
                    continue
                exit_code = EXIT_FOUNDER_NEEDED
                reason = f"founder_needed:{result.current_phase.value}"
                _save_checkpoint(args.state_file, current_record, steps_log, exit_code=exit_code, reason=reason)
                break

            if result.project_status == ProjectRunStatus.FAILED:
                exit_code = EXIT_BLOCKED
                reason = f"failed:{result.action_taken}"
                _save_checkpoint(args.state_file, current_record, steps_log, exit_code=exit_code, reason=reason)
                break

            _save_checkpoint(args.state_file, current_record, steps_log, exit_code=EXIT_BOUND_REACHED, reason="in_progress")

        final_record = orchestrator.get_project(project_id)
        if exit_code == EXIT_BOUND_REACHED:
            _save_checkpoint(args.state_file, final_record, steps_log, exit_code=exit_code, reason=reason)

        _print_json(
            {
                "project_id": project_id,
                "status": final_record.status.value,
                "current_stage": final_record.current_stage.value,
                "current_phase": final_record.current_phase.value,
                "steps_executed_total": len(steps_log),
                "exit_code": exit_code,
                "reason": reason,
                "state_file": str(args.state_file) if args.state_file else None,
            }
        )
        return exit_code
    except Exception as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        return EXIT_FATAL


if __name__ == "__main__":
    sys.exit(run_cli())

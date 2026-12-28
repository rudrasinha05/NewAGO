"""Prototype + Integration module pipeline enforcing Founder plan approval and No-Regression rules (PROJ-014, PROJ-016)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Literal, Optional, Sequence, Tuple

from .models import (
    IntegratedSourceSnapshot,
    ModuleSpec,
    PipelinePhase,
    ProjectEventLog,
    ProjectFailureCategory,
    ProjectFileEntry,
    ProjectRecord,
    StageName,
    StageStatus,
    TaskAttemptRecord,
    utc_now_iso,
)


class PipelineShortcutForbiddenError(PermissionError):
    """Raised when an operation attempts to bypass Founder approval, prototype, or module integration gates (PROJ-016)."""


class IntegratedFileOverwriteError(PermissionError):
    """Raised when a new module attempts to modify or overwrite an already-integrated file (PROJ-016)."""


@dataclass
class SandboxPortOutcome:
    """Result contract returned by the isolated test runner port."""

    run_id: str
    passed: bool
    tests_ran: int
    failure_category: str
    summary: str


@dataclass
class StageQAPortOutcome:
    """Result contract returned by the independent AI QA reviewer port."""

    qa_receipt_id: str
    verdict: Literal["PASS", "FAIL"]
    reasons: List[str]


SandboxPortCallable = Callable[[str, str, Optional[str], int, Sequence[ProjectFileEntry]], SandboxPortOutcome]
StageQAPortCallable = Callable[
    [str, str, Optional[str], int, str, str, str, str, Optional[SandboxPortOutcome]],
    StageQAPortOutcome,
]


_BRIEF_MODULE_RE = re.compile(
    r"(?:^|\n)\s*(?:[-*•]\s*)?(M\d{2,3})\s*(?:[:\-—–]\s*|\s+)"
    r"(?:\[(P[012])\]\s*|\((P[012])\)\s*)?([^\n]+)",
    re.IGNORECASE,
)
_ARCHITECT_MODULES_LINE_RE = re.compile(r"(?:^|\n)\s*MODULES\s*:\s*([^\n]+)", re.IGNORECASE)
_PRIORITY_TAG_RE = re.compile(r"\b(P[012])\b", re.IGNORECASE)


def compute_tree_sha256(files: Dict[str, ProjectFileEntry]) -> str:
    """Compute a deterministic SHA-256 over sorted `(path, sha256)` entries of an integrated snapshot."""
    hasher = hashlib.sha256()
    for path in sorted(files):
        hasher.update(f"{path}:{files[path].sha256}\n".encode("utf-8"))
    return hasher.hexdigest()


def extract_module_plan_from_brief(
    brief: str,
    architect_notes: str = "",
) -> List[ModuleSpec]:
    """Parse ordered modules (e.g. M01..M13, P0 first) from Founder brief or architect MODULES line (PROJ-014)."""
    raw_items: List[Tuple[str, Literal["P0", "P1", "P2"], str, str]] = []
    seen_ids: set[str] = set()

    for match in _BRIEF_MODULE_RE.finditer(brief):
        mod_id = match.group(1).upper()
        if mod_id in seen_ids:
            continue
        seen_ids.add(mod_id)
        prio_raw = match.group(2) or match.group(3)
        body = match.group(4).strip()
        if not prio_raw:
            p_hit = _PRIORITY_TAG_RE.search(body)
            prio_raw = p_hit.group(1).upper() if p_hit else "P0"
        prio: Literal["P0", "P1", "P2"] = (
            prio_raw.upper() if prio_raw.upper() in ("P0", "P1", "P2") else "P0"  # type: ignore[assignment]
        )
        cleaned_body = re.sub(r"^\s*[\[\(]?P[012][\]\)]?\s*[:\-—]?\s*", "", body, flags=re.IGNORECASE).strip()
        title = cleaned_body.split(":", 1)[0].split("—", 1)[0].strip()[:80] or mod_id
        raw_items.append((mod_id, prio, title, cleaned_body or title))

    if not raw_items and architect_notes:
        arch_match = _ARCHITECT_MODULES_LINE_RE.search(architect_notes)
        if arch_match:
            chunks = [c.strip() for c in re.split(r"[,;|]", arch_match.group(1)) if c.strip()]
            for idx, chunk in enumerate(chunks, start=1):
                m_hit = re.match(r"^(M\d{2,3})\s*[:\-]?\s*(.*)$", chunk, re.IGNORECASE)
                if m_hit:
                    mod_id = m_hit.group(1).upper()
                    title = m_hit.group(2).strip() or f"Module {idx:02d}"
                else:
                    mod_id = f"M{idx:02d}"
                    title = chunk[:80]
                if mod_id not in seen_ids:
                    seen_ids.add(mod_id)
                    raw_items.append((mod_id, "P0", title, title))

    if not raw_items:
        sentences = [
            s.strip(" -•*\t")
            for s in re.split(r"[\n.;]+", brief)
            if len(s.strip(" -•*\t")) >= 12
        ]
        if len(sentences) < 2:
            sentences = [
                f"Core domain model and validation for {brief.strip()[:60] or 'project'}",
                f"Application service workflow and audit layer for {brief.strip()[:60] or 'project'}",
            ]
        for idx, sent in enumerate(sentences[:6], start=1):
            mod_id = f"M{idx:02d}"
            prio = "P0" if idx <= 2 else "P1"
            raw_items.append((mod_id, prio, sent[:72], sent))

    priority_rank = {"P0": 0, "P1": 1, "P2": 2}
    indexed = list(enumerate(raw_items))
    indexed.sort(key=lambda pair: (priority_rank[pair[1][1]], pair[0]))

    plan: List[ModuleSpec] = []
    for order_idx, (_orig_idx, (mod_id, prio, title, desc)) in enumerate(indexed):
        plan.append(
            ModuleSpec(
                module_id=mod_id,
                title=title,
                priority=prio,
                description=desc,
                order_index=order_idx,
                status="planned",
            )
        )
    return plan


def _append_event(
    project: ProjectRecord,
    *,
    event_type: str,
    actor_id: str,
    summary: str,
    stage_name: Optional[StageName] = None,
    module_id: Optional[str] = None,
) -> None:
    project.events.append(
        ProjectEventLog(
            seq=len(project.events) + 1,
            project_id=project.project_id,
            event_type=event_type,
            actor_id=actor_id,
            stage_name=stage_name,
            module_id=module_id,
            summary=summary,
        )
    )
    project.updated_at = utc_now_iso()


class PrototypeIntegrationPipeline:
    """Enforce PROJ-014 and PROJ-016 Prototype + Integration order and No-Regression invariants."""

    def __init__(
        self,
        *,
        sandbox_port: SandboxPortCallable,
        qa_port: StageQAPortCallable,
    ) -> None:
        self._sandbox_port = sandbox_port
        self._qa_port = qa_port

    def approve_module_plan(
        self,
        project: ProjectRecord,
        *,
        founder_id: str,
    ) -> ProjectRecord:
        """Record explicit Founder approval of the module plan so prototype & module integration can start (PROJ-016)."""
        if not founder_id.lower().startswith("founder"):
            raise PipelineShortcutForbiddenError(
                "PROJ-016 violation: Only the human Founder may approve the project module plan."
            )
        if not project.module_plan:
            raise PipelineShortcutForbiddenError("Cannot approve an empty module plan.")

        project.module_plan_approved_by_founder = True
        project.module_plan_approved_at = utc_now_iso()
        for mod in project.module_plan:
            if mod.status == "planned":
                mod.status = "approved"

        project.current_phase = PipelinePhase.WORKING_PROTOTYPE
        project.lifecycle.development_status = "prototyping"
        impl_stage = project.stages[StageName.IMPLEMENTATION]
        if impl_stage.status == StageStatus.FOUNDER_NEEDED:
            impl_stage.status = StageStatus.READY

        _append_event(
            project,
            event_type="module_plan_approved",
            actor_id=founder_id,
            stage_name=StageName.IMPLEMENTATION,
            summary=f"Founder approved module plan ({len(project.module_plan)} modules: "
            + ", ".join(m.module_id for m in project.module_plan)
            + ").",
        )
        return project

    def integrate_working_prototype(
        self,
        project: ProjectRecord,
        *,
        worker_id: str,
        reviewer_id: str,
        prototype_files: Sequence[ProjectFileEntry],
    ) -> IntegratedSourceSnapshot:
        """Build, sandbox-test, independently QA, and snapshot the baseline working prototype (v0) (PROJ-014, PROJ-016)."""
        if not project.module_plan_approved_by_founder:
            raise PipelineShortcutForbiddenError(
                "PROJ-016 violation: Implementation & prototype must wait for the Founder's module plan approval."
            )
        if project.prototype_integrated:
            raise PipelineShortcutForbiddenError("Working prototype is already integrated; add modules incrementally.")
        if not prototype_files:
            raise ValueError("Working prototype requires source and test files.")

        has_src = any(f.kind == "source" for f in prototype_files)
        has_test = any(f.kind == "test" or f.path.startswith("tests/") for f in prototype_files)
        if not (has_src and has_test):
            raise ValueError("Working prototype must contain both source and test files (AI-005, QA-003).")

        impl_stage = project.stages[StageName.IMPLEMENTATION]
        attempt_no = len(impl_stage.attempts) + 1
        project.current_phase = PipelinePhase.WORKING_PROTOTYPE

        sandbox_res = self._sandbox_port(
            project.project_id,
            StageName.IMPLEMENTATION.value,
            "PROTOTYPE",
            attempt_no,
            prototype_files,
        )
        qa_res = self._qa_port(
            project.project_id,
            StageName.IMPLEMENTATION.value,
            "PROTOTYPE",
            attempt_no,
            worker_id,
            project.active_pm_id,
            reviewer_id,
            f"Working prototype candidate ({len(prototype_files)} files): {sandbox_res.summary}",
            sandbox_res,
        )

        passed = sandbox_res.passed and sandbox_res.tests_ran > 0 and qa_res.verdict == "PASS"
        attempt = TaskAttemptRecord(
            attempt_number=attempt_no,
            stage_name=StageName.IMPLEMENTATION,
            module_id="PROTOTYPE",
            worker_employee_id=worker_id,
            approved_by_chain=list(impl_stage.approval_chain),
            status="succeeded" if passed else "failed",
            failure_category=ProjectFailureCategory.NONE if passed else ProjectFailureCategory.QA_FAIL,
            artifact_summary=f"Prototype v0 ({len(prototype_files)} files)",
            sandbox_run_id=sandbox_res.run_id,
            qa_receipt_id=qa_res.qa_receipt_id,
            qa_verdict=qa_res.verdict,
            finished_at=utc_now_iso(),
        )
        impl_stage.attempts.append(attempt)
        impl_stage.latest_sandbox_run_id = sandbox_res.run_id
        impl_stage.latest_qa_receipt_id = qa_res.qa_receipt_id
        impl_stage.latest_qa_verdict = qa_res.verdict

        if not passed:
            impl_stage.failure_category = ProjectFailureCategory.QA_FAIL
            _append_event(
                project,
                event_type="prototype_qa_failed",
                actor_id=reviewer_id,
                stage_name=StageName.IMPLEMENTATION,
                module_id="PROTOTYPE",
                summary=f"Prototype failed sandbox/QA: {'; '.join(qa_res.reasons)}",
            )
            raise RuntimeError(f"Prototype failed QA verification: {'; '.join(qa_res.reasons)}")

        files_map = {f.path: f.model_copy(deep=True) for f in prototype_files}
        snapshot = IntegratedSourceSnapshot(
            version=0,
            unit_id="PROTOTYPE",
            files=files_map,
            tree_sha256=compute_tree_sha256(files_map),
            sandbox_run_id=sandbox_res.run_id,
            qa_receipt_id=qa_res.qa_receipt_id,
            tests_ran=sandbox_res.tests_ran,
            integrated_by_pm_id=project.active_pm_id,
        )
        project.integrated_snapshots.append(snapshot)
        project.prototype_integrated = True
        project.current_phase = PipelinePhase.INDIVIDUAL_MODULE_DEVELOPMENT
        project.lifecycle.development_status = "integrating_modules"

        _append_event(
            project,
            event_type="prototype_integrated",
            actor_id=project.active_pm_id,
            stage_name=StageName.IMPLEMENTATION,
            module_id="PROTOTYPE",
            summary=f"Integrated working prototype v0 ({len(files_map)} files, {sandbox_res.tests_ran} tests passed).",
        )
        return snapshot

    def integrate_module_unit(
        self,
        project: ProjectRecord,
        *,
        module_id: str,
        worker_id: str,
        reviewer_id: str,
        new_module_files: Sequence[ProjectFileEntry],
    ) -> Tuple[bool, Optional[IntegratedSourceSnapshot], str]:
        """Develop, regression-test with all prior integrated files, QA-review, and integrate one module (PROJ-014, PROJ-016).

        Enforces:
        1. Founder approval & working prototype must already exist.
        2. No-Overwrite Rule: a module touching any already-integrated file is rejected BEFORE running tests.
        3. No-Regression Rule: new module files run together with ALL integrated files & tests; if any older or
           new test fails, QA fails and integrated snapshots remain completely unchanged.
        """
        if not project.module_plan_approved_by_founder:
            raise PipelineShortcutForbiddenError(
                "PROJ-016 violation: Cannot run or integrate a module before Founder approves the module plan."
            )
        if not project.prototype_integrated or not project.integrated_snapshots:
            raise PipelineShortcutForbiddenError(
                "PROJ-016 violation: Working prototype must be integrated before individual modules."
            )

        target_mod: Optional[ModuleSpec] = None
        for mod in project.module_plan:
            if mod.module_id == module_id:
                target_mod = mod
                break
        if target_mod is None:
            raise KeyError(f"Module '{module_id}' is not in the approved module plan.")
        if target_mod.status == "integrated":
            raise PipelineShortcutForbiddenError(f"Module '{module_id}' is already integrated.")

        for earlier in project.module_plan:
            if earlier.order_index < target_mod.order_index and earlier.status != "integrated":
                raise PipelineShortcutForbiddenError(
                    f"PROJ-016 order violation: Earlier module '{earlier.module_id}' ({earlier.priority}) "
                    f"must be integrated before '{module_id}'."
                )

        if not new_module_files:
            raise ValueError(f"Module '{module_id}' candidate contains zero files.")

        latest_snapshot = project.integrated_snapshots[-1]
        existing_paths = set(latest_snapshot.files.keys())
        overlapping = sorted(f.path for f in new_module_files if f.path in existing_paths)
        if overlapping:
            target_mod.status = "qa_failed"
            target_mod.attempts_count += 1
            _append_event(
                project,
                event_type="module_overwrite_blocked",
                actor_id=worker_id,
                stage_name=StageName.IMPLEMENTATION,
                module_id=module_id,
                summary=(
                    f"PROJ-016 violation blocked before test run: module '{module_id}' attempted to overwrite "
                    f"integrated file(s) {overlapping}."
                ),
            )
            raise IntegratedFileOverwriteError(
                f"PROJ-016 violation: Module '{module_id}' cannot rewrite already-integrated file(s): {overlapping}."
            )

        has_src = any(f.kind == "source" for f in new_module_files)
        has_test = any(f.kind == "test" or f.path.startswith("tests/") for f in new_module_files)
        if not (has_src and has_test):
            raise ValueError(f"Module '{module_id}' must supply its own new source and test files (PROJ-014).")

        target_mod.status = "in_progress"
        target_mod.attempts_count += 1
        project.current_phase = PipelinePhase.MODULE_TESTING_AND_QA

        combined_map: Dict[str, ProjectFileEntry] = {
            p: entry.model_copy(deep=True) for p, entry in latest_snapshot.files.items()
        }
        for nf in new_module_files:
            combined_map[nf.path] = nf.model_copy(deep=True)
        combined_list = [combined_map[p] for p in sorted(combined_map)]

        impl_stage = project.stages[StageName.IMPLEMENTATION]
        attempt_no = len(impl_stage.attempts) + 1

        sandbox_res = self._sandbox_port(
            project.project_id,
            StageName.IMPLEMENTATION.value,
            module_id,
            attempt_no,
            combined_list,
        )
        qa_res = self._qa_port(
            project.project_id,
            StageName.IMPLEMENTATION.value,
            module_id,
            attempt_no,
            worker_id,
            project.active_pm_id,
            reviewer_id,
            f"Module {module_id} ({target_mod.title}) + prior integrated suite: {sandbox_res.summary}",
            sandbox_res,
        )

        passed = sandbox_res.passed and sandbox_res.tests_ran >= latest_snapshot.tests_ran and qa_res.verdict == "PASS"
        attempt = TaskAttemptRecord(
            attempt_number=attempt_no,
            stage_name=StageName.IMPLEMENTATION,
            module_id=module_id,
            worker_employee_id=worker_id,
            approved_by_chain=list(impl_stage.approval_chain),
            status="succeeded" if passed else "failed",
            failure_category=ProjectFailureCategory.NONE if passed else ProjectFailureCategory.QA_FAIL,
            artifact_summary=f"Module {module_id} integration candidate ({len(new_module_files)} new files)",
            sandbox_run_id=sandbox_res.run_id,
            qa_receipt_id=qa_res.qa_receipt_id,
            qa_verdict=qa_res.verdict,
            finished_at=utc_now_iso(),
        )
        impl_stage.attempts.append(attempt)
        impl_stage.latest_sandbox_run_id = sandbox_res.run_id
        impl_stage.latest_qa_receipt_id = qa_res.qa_receipt_id
        impl_stage.latest_qa_verdict = qa_res.verdict

        if not passed:
            target_mod.status = "qa_failed"
            target_mod.sandbox_run_id = sandbox_res.run_id
            target_mod.qa_receipt_id = qa_res.qa_receipt_id
            impl_stage.failure_category = ProjectFailureCategory.QA_FAIL
            reason = (
                f"Module '{module_id}' failed combined regression/QA (sandbox_passed={sandbox_res.passed}, "
                f"qa_verdict={qa_res.verdict}); integrated snapshot v{latest_snapshot.version} untouched."
            )
            _append_event(
                project,
                event_type="module_regression_failed",
                actor_id=reviewer_id,
                stage_name=StageName.IMPLEMENTATION,
                module_id=module_id,
                summary=reason,
            )
            return False, None, reason

        project.current_phase = PipelinePhase.MODULE_INTEGRATION
        new_version = latest_snapshot.version + 1
        snapshot = IntegratedSourceSnapshot(
            version=new_version,
            unit_id=module_id,
            files=combined_map,
            tree_sha256=compute_tree_sha256(combined_map),
            sandbox_run_id=sandbox_res.run_id,
            qa_receipt_id=qa_res.qa_receipt_id,
            tests_ran=sandbox_res.tests_ran,
            integrated_by_pm_id=project.active_pm_id,
        )
        project.integrated_snapshots.append(snapshot)
        target_mod.status = "integrated"
        target_mod.integrated_snapshot_version = new_version
        target_mod.sandbox_run_id = sandbox_res.run_id
        target_mod.qa_receipt_id = qa_res.qa_receipt_id
        target_mod.added_files = [f.path for f in new_module_files]

        all_done = self.is_all_modules_integrated(project)
        if all_done:
            project.current_phase = PipelinePhase.COMPLETE_REGRESSION_TESTING
            project.lifecycle.development_status = "code_complete"
        else:
            project.current_phase = PipelinePhase.INDIVIDUAL_MODULE_DEVELOPMENT

        msg = (
            f"Integrated module '{module_id}' as append-only snapshot v{new_version} "
            f"({len(combined_map)} total files, {sandbox_res.tests_ran} combined tests passed)."
        )
        _append_event(
            project,
            event_type="module_integrated",
            actor_id=project.active_pm_id,
            stage_name=StageName.IMPLEMENTATION,
            module_id=module_id,
            summary=msg,
        )
        return True, snapshot, msg

    def is_all_modules_integrated(self, project: ProjectRecord) -> bool:
        """Verify PROJ-016: a project is NEVER complete with only a prototype; every module must be integrated."""
        if not project.module_plan_approved_by_founder:
            return False
        if not project.prototype_integrated:
            return False
        if not project.module_plan:
            return False
        return all(mod.status == "integrated" for mod in project.module_plan)

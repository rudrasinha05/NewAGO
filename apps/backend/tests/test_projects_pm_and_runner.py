"""Behaviour tests for PROJ-006, PROJ-010, PROJ-014..017, and ACC-152."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import List, Sequence

import pytest

from ago.projects import (
    DynamicPMRegistry,
    EmployeeProfile,
    IntegratedFileOverwriteError,
    PIPELINE_PHASE_ORDER,
    PMConflictAuthorityError,
    PipelinePhase,
    PipelineShortcutForbiddenError,
    ProjectFailureCategory,
    ProjectFileEntry,
    ProjectOrchestrator,
    ProjectRunStatus,
    PromotionApprovalRequiredError,
    PrototypeIntegrationPipeline,
    STAGE_ORDER,
    SandboxPortOutcome,
    StageName,
    StageQAPortOutcome,
    StageStatus,
    UnstaffedProjectError,
    extract_module_plan_from_brief,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
RUNNER_SCRIPT = REPO_ROOT / "scripts" / "ago_project_runner.py"


def _make_module_files(prefix: str, module_label: str) -> List[ProjectFileEntry]:
    src = (
        f"def run_{prefix}() -> str:\n"
        f"    return '{module_label}'\n"
    )
    test = (
        f"import unittest\n"
        f"from {prefix} import run_{prefix}\n\n"
        f"class Test_{prefix.upper()}(unittest.TestCase):\n"
        f"    def test_{prefix}_ok(self) -> None:\n"
        f"        self.assertEqual(run_{prefix}(), '{module_label}')\n"
    )
    return [
        ProjectFileEntry(path=f"src/{prefix}.py", content=src, kind="source"),
        ProjectFileEntry(path=f"tests/test_{prefix}.py", content=test, kind="test"),
    ]


def test_proj014_proj016_full_ordered_pipeline_and_no_prototype_only_completion() -> None:
    """Enforce exact ordered pipeline and forbid completing with only a prototype."""
    brief = (
        "M02 [P1]: Reporting dashboard exports\n"
        "M01 [P0]: Student admission validation core"
    )
    plan = extract_module_plan_from_brief(brief)
    assert [m.module_id for m in plan] == ["M01", "M02"]
    assert [m.priority for m in plan] == ["P0", "P1"]

    orch = ProjectOrchestrator()
    project = orch.intake_founder_brief(
        title="Campus Admission App",
        brief=brief,
        founder_id="founder-01",
    )
    assert project.current_stage == StageName.DISCOVERY
    assert project.current_phase == PipelinePhase.REQUIREMENT_ANALYSIS

    # Proposed team notices never become executable tasks automatically
    assert all(n.is_executable_task is False for n in project.proposed_team_notices)

    # Cannot skip Discovery to authorize Architecture
    with pytest.raises(PipelineShortcutForbiddenError):
        orch.authorize_stage_staffing_and_hierarchy(project.project_id, StageName.ARCHITECTURE)

    # Walk until paused at Founder Approval
    steps = orch.advance_until_founder_needed(project.project_id, max_steps=15)
    assert any(s.action_taken == "discovery_completed" for s in steps)
    assert any(s.action_taken == "architecture_completed" for s in steps)
    assert steps[-1].stopped_for_founder is True
    assert project.status == ProjectRunStatus.FOUNDER_NEEDED
    assert project.current_stage == StageName.IMPLEMENTATION
    assert project.current_phase == PipelinePhase.FOUNDER_APPROVAL

    # Non-founder cannot approve module plan
    with pytest.raises(PipelineShortcutForbiddenError):
        orch.approve_module_plan(project.project_id, founder_id="emp-pm-atlas")

    # Cannot integrate prototype before Founder approval
    with pytest.raises(PipelineShortcutForbiddenError):
        orch.pipeline.integrate_working_prototype(
            project,
            worker_id="emp-eng-forge",
            reviewer_id="emp-qa-sentinel",
            prototype_files=_make_module_files("proto_skip", "PROTO"),
        )

    # Founder approves module plan -> WORKING_PROTOTYPE
    orch.approve_module_plan(project.project_id, founder_id="founder-01")
    assert project.module_plan_approved_by_founder is True
    assert project.current_phase == PipelinePhase.WORKING_PROTOTYPE

    # Next single step integrates working prototype ONLY
    proto_step = orch.next_safe_step(project.project_id)
    assert proto_step.action_taken == "prototype_integrated"
    assert project.prototype_integrated is True
    assert orch.pipeline.is_all_modules_integrated(project) is False
    assert project.status != ProjectRunStatus.COMPLETED
    assert project.stages[StageName.IMPLEMENTATION].status != StageStatus.COMPLETED

    # Cannot jump to Quality with only a prototype integrated
    with pytest.raises(PipelineShortcutForbiddenError):
        orch.authorize_stage_staffing_and_hierarchy(project.project_id, StageName.QUALITY)

    # Cannot integrate M02 before M01 (order enforcement)
    with pytest.raises(PipelineShortcutForbiddenError):
        orch.pipeline.integrate_module_unit(
            project,
            module_id="M02",
            worker_id="emp-eng-forge",
            reviewer_id="emp-qa-sentinel",
            new_module_files=_make_module_files("mod_m02_early", "M02"),
        )

    # Finish M01 -> M02 -> Quality (full regression) -> Release
    tail = orch.advance_until_founder_needed(project.project_id, max_steps=15)
    actions = [s.action_taken for s in tail]
    assert "module_M01_integrated" in actions
    assert "module_M02_integrated" in actions
    assert "complete_regression_passed" in actions
    assert "release_verification_completed" in actions
    assert actions.index("module_M01_integrated") < actions.index("module_M02_integrated")
    assert actions.index("module_M02_integrated") < actions.index("complete_regression_passed")
    assert actions.index("complete_regression_passed") < actions.index("release_verification_completed")

    assert project.status == ProjectRunStatus.COMPLETED
    assert project.current_stage == StageName.RELEASE
    assert project.current_phase == PipelinePhase.FINAL_PRODUCT_VERIFICATION
    assert orch.pipeline.is_all_modules_integrated(project) is True
    assert all(project.stages[st].status == StageStatus.COMPLETED for st in STAGE_ORDER)
    assert len(PIPELINE_PHASE_ORDER) == 9


def test_proj016_no_overwrite_and_no_regression_leaves_state_unchanged() -> None:
    """Modifying an integrated file is blocked before tests; breaking old tests leaves snapshots unchanged."""
    sandbox_calls: List[str] = []

    def tracking_sandbox(
        project_id: str,
        stage_name: str,
        module_id: str | None,
        attempt_no: int,
        files: Sequence[ProjectFileEntry],
    ) -> SandboxPortOutcome:
        del project_id, stage_name, files
        sandbox_calls.append(f"{module_id}:{attempt_no}")
        if module_id == "PROTOTYPE":
            return SandboxPortOutcome(run_id="sbx-proto", passed=True, tests_ran=2, failure_category="none", summary="proto ok")
        if module_id == "M01" and attempt_no == 2:
            # Simulate regression breaking an older prototype test
            return SandboxPortOutcome(
                run_id="sbx-m01-reg",
                passed=False,
                tests_ran=3,
                failure_category="regression_failure",
                summary="Prototype test test_proto_ok failed after adding M01",
            )
        return SandboxPortOutcome(run_id=f"sbx-{module_id}-{attempt_no}", passed=True, tests_ran=4, failure_category="none", summary="all ok")

    def tracking_qa(
        project_id: str,
        stage_name: str,
        module_id: str | None,
        attempt_no: int,
        author_id: str,
        pm_id: str,
        reviewer_id: str,
        summary: str,
        sbx: SandboxPortOutcome | None,
    ) -> StageQAPortOutcome:
        del project_id, stage_name, module_id, author_id, pm_id, reviewer_id, summary
        if sbx is not None and not sbx.passed:
            return StageQAPortOutcome(qa_receipt_id=f"qa-fail-{attempt_no}", verdict="FAIL", reasons=[sbx.summary])
        return StageQAPortOutcome(qa_receipt_id=f"qa-pass-{attempt_no}", verdict="PASS", reasons=["ok"])

    orch = ProjectOrchestrator(sandbox_port=tracking_sandbox, qa_port=tracking_qa)
    project = orch.intake_founder_brief(
        title="NoRegApp",
        brief="PROBLEM: test\nUSERS: devs\nFIRST_VERSION: v1\nM01 [P0]: Auth core\nM02 [P1]: Reports",
        founder_id="founder-01",
    )
    orch.approve_module_plan(project.project_id, founder_id="founder-01")

    proto_files = _make_module_files("proto_base", "BASE")
    v0 = orch.pipeline.integrate_working_prototype(
        project,
        worker_id="emp-eng-forge",
        reviewer_id="emp-qa-sentinel",
        prototype_files=proto_files,
    )
    assert v0.version == 0
    calls_after_proto = len(sandbox_calls)
    v0_sha = project.integrated_snapshots[-1].tree_sha256

    # 1. Overwriting an already-integrated file MUST be blocked BEFORE sandbox runs
    overwrite_candidate = [
        ProjectFileEntry(path="src/proto_base.py", content="def run_proto_base(): return 'TAMPERED'\n", kind="source"),
        ProjectFileEntry(path="tests/test_m01.py", content="def test_m01(): pass\n", kind="test"),
    ]
    with pytest.raises(IntegratedFileOverwriteError):
        orch.pipeline.integrate_module_unit(
            project,
            module_id="M01",
            worker_id="emp-eng-forge",
            reviewer_id="emp-qa-sentinel",
            new_module_files=overwrite_candidate,
        )
    assert len(sandbox_calls) == calls_after_proto
    assert len(project.integrated_snapshots) == 1
    assert project.integrated_snapshots[-1].tree_sha256 == v0_sha
    assert "TAMPERED" not in project.integrated_snapshots[-1].files["src/proto_base.py"].content

    # 2. Breaking an older test fails QA and leaves integrated snapshot state unchanged
    ok, snap, reason = orch.pipeline.integrate_module_unit(
        project,
        module_id="M01",
        worker_id="emp-eng-forge",
        reviewer_id="emp-qa-sentinel",
        new_module_files=_make_module_files("mod_m01", "M01"),
    )
    assert ok is False
    assert snap is None
    assert "untouched" in reason.lower()
    assert project.module_plan[0].status == "qa_failed"
    assert len(project.integrated_snapshots) == 1
    assert project.integrated_snapshots[-1].version == 0
    assert project.integrated_snapshots[-1].tree_sha256 == v0_sha

    # 3. Clean rework succeeds and appends v1 while preserving v0
    ok2, snap2, _ = orch.pipeline.integrate_module_unit(
        project,
        module_id="M01",
        worker_id="emp-eng-forge",
        reviewer_id="emp-qa-sentinel",
        new_module_files=_make_module_files("mod_m01", "M01"),
    )
    assert ok2 is True
    assert snap2 is not None and snap2.version == 1
    assert len(project.integrated_snapshots) == 2
    assert project.integrated_snapshots[0].tree_sha256 == v0_sha
    assert project.module_plan[0].status == "integrated"


def test_proj015_proj017_dynamic_pm_selection_multi_factor() -> None:
    """PM selection weighs expertise, availability, past performance, and complexity (not workload alone)."""
    registry = DynamicPMRegistry()

    # Give ATLAS (edtech expert, seniority 5, qa_pass_rate 0.93) a higher workload than HORIZON (0 active)
    atlas = registry._employees["emp-pm-atlas"]
    atlas.active_projects_count = 1
    horizon = registry._employees["emp-pm-horizon"]
    horizon.active_projects_count = 0
    meridian = registry._employees["emp-pm-meridian"]
    meridian.active_projects_count = 0

    # High-complexity edtech project MUST still pick ATLAS despite higher workload
    primary, backup, reason = registry.select_pm_and_backup(
        domain_tags=["edtech", "workflow"],
        complexity_tier="high",
    )
    assert primary.employee_id == "emp-pm-atlas"
    assert backup is not None
    assert backup.employee_id != primary.employee_id
    assert "expertise=" in reason and "perf=" in reason and "complexity_fit=" in reason and "availability=" in reason

    # If ATLAS is unavailable, selection adapts to another qualified PM
    registry.set_employee_availability("emp-pm-atlas", False)
    primary2, _, _ = registry.select_pm_and_backup(
        domain_tags=["mobile", "commerce"],
        complexity_tier="medium",
    )
    assert primary2.employee_id == "emp-pm-meridian"

    # Engineer with write flag and Founder Assistant are never selected as PM
    assert primary2.has_engineering_write_flag is False
    assert primary2.is_founder_assistant is False
    assert primary2.employee_id != "fa-01"


def test_proj015_single_pm_authority_no_conflicting_decisions() -> None:
    """Only the single active PM holds decision authority on a project."""
    orch = ProjectOrchestrator()
    project = orch.intake_founder_brief(
        title="Authority Check",
        brief="M01 [P0]: Core API service",
    )
    assert project.backup_pm_id is not None
    assert project.backup_pm_id != project.active_pm_id

    # Active PM allowed
    orch.pm_registry.assert_active_pm_authority(project, project.active_pm_id)

    # Backup PM cannot make conflicting decisions while primary is active
    with pytest.raises(PMConflictAuthorityError):
        orch.pm_registry.assert_active_pm_authority(project, project.backup_pm_id)

    # Any other PM cannot interfere either
    with pytest.raises(PMConflictAuthorityError):
        orch.pm_registry.assert_active_pm_authority(project, "emp-pm-other")


def test_proj015_proj017_backup_pm_lossless_handover() -> None:
    """Handover transfers authority to backup PM preserving approvals, snapshots, events, and progress."""
    orch = ProjectOrchestrator()
    project = orch.intake_founder_brief(
        title="Handover Project",
        brief="M01 [P0]: Ingestion\nM02 [P1]: Export",
        founder_id="founder-01",
    )
    # Advance through Discovery, Architecture, pause at Founder approval
    orch.advance_until_founder_needed(project.project_id, max_steps=15)
    orch.approve_module_plan(project.project_id, founder_id="founder-01")
    # Integrate prototype + M01
    assert orch.next_safe_step(project.project_id).action_taken == "prototype_integrated"
    assert orch.next_safe_step(project.project_id).action_taken == "module_M01_integrated"

    old_pm = project.active_pm_id
    old_backup = project.backup_pm_id
    assert old_backup is not None
    pre_scope = project.scope_statement
    pre_snapshots = len(project.integrated_snapshots)
    pre_events = len(project.events)
    pre_approvals = sum(1 for st in project.stages.values() if st.hierarchy_approved) + 1
    old_pm_load_before = orch.pm_registry.get_employee(old_pm).active_projects_count

    receipt = orch.trigger_automatic_pm_handover(project.project_id, reason="Primary PM quota exhausted")
    assert receipt.previous_pm_id == old_pm
    assert receipt.new_active_pm_id == old_backup
    assert receipt.preserved_approvals_count == pre_approvals
    assert receipt.preserved_snapshots_count == pre_snapshots
    assert receipt.preserved_events_count == pre_events
    assert len(receipt.context_sha256) == 64

    assert project.active_pm_id == old_backup
    assert project.scope_statement == pre_scope
    assert project.module_plan_approved_by_founder is True
    assert project.handover_context.handover_count == 1
    assert project.handover_context.integrated_modules == ["M01"]
    assert project.handover_context.pending_modules == ["M02"]

    # Previous PM is marked unavailable, load decremented, and loses authority
    old_pm_after = orch.pm_registry.get_employee(old_pm)
    assert old_pm_after.available is False
    assert old_pm_after.active_projects_count == max(0, old_pm_load_before - 1)
    with pytest.raises(PMConflictAuthorityError):
        orch.pm_registry.assert_active_pm_authority(project, old_pm)

    # New active PM seamlessly finishes the project without losing progress
    orch.advance_until_founder_needed(project.project_id, max_steps=15)
    assert project.status == ProjectRunStatus.COMPLETED
    assert len(project.integrated_snapshots) == pre_snapshots + 1


def test_proj017_existing_employees_first_and_promotion_requires_founder() -> None:
    """Refuse auto-creating duplicate PMs when none are eligible; promotions require Founder approval."""
    registry = DynamicPMRegistry()
    initial_count = len(registry.list_employees())

    # Mark all existing PMs unavailable
    for emp in registry.list_employees():
        if emp.role_category == "PM":
            registry.set_employee_availability(emp.employee_id, False)

    with pytest.raises(UnstaffedProjectError):
        registry.select_pm_and_backup(domain_tags=["web"], complexity_tier="medium")
    # Roster size unchanged (no unauthorized employee created)
    assert len(registry.list_employees()) == initial_count

    # Promotion workflow: propose does NOT mutate employee until Founder approves
    proposal = registry.propose_promotion(
        employee_id="emp-eng-pulse",
        proposed_designation="Principal Technical PM",
        proposed_role_category="PM",
        proposed_reports_to_id="emp-ceo-jarvis",
        proposed_by_id="emp-head-eng-stark",
        justification="Strong cross-functional delivery record",
    )
    assert proposal.status == "pending_founder_approval"
    assert registry.get_employee("emp-eng-pulse").role_category == "ENGINEER"

    # CEO / PM / Dept Head cannot finalize promotion
    with pytest.raises(PromotionApprovalRequiredError):
        registry.decide_promotion(proposal.proposal_id, actor_id="emp-ceo-jarvis", approve=True)
    with pytest.raises(PromotionApprovalRequiredError):
        registry.decide_promotion(proposal.proposal_id, actor_id="emp-head-eng-stark", approve=True)
    assert registry.get_employee("emp-eng-pulse").role_category == "ENGINEER"

    # Founder approval applies promotion and clears engineering write flag for PM role
    decided = registry.decide_promotion(proposal.proposal_id, actor_id="founder-01", approve=True)
    assert decided.status == "approved"
    assert decided.decided_by_founder_id == "founder-01"
    promoted = registry.get_employee("emp-eng-pulse")
    assert promoted.role_category == "PM"
    assert promoted.designation == "Principal Technical PM"
    assert promoted.has_engineering_write_flag is False

    # Founder Assistant cannot be reassigned/promoted
    with pytest.raises(PermissionError):
        registry.propose_promotion(
            employee_id="fa-01",
            proposed_designation="PM",
            proposed_role_category="PM",
            proposed_reports_to_id="emp-ceo-jarvis",
            proposed_by_id="emp-ceo-jarvis",
            justification="Attempt unauthorized reassignment",
        )


def test_proj010_concurrent_multi_project_fairness_isolation_and_budget() -> None:
    """Round-robin batch advances projects fairly, isolates tenants, and enforces per-project budgets."""
    roster = [
        EmployeeProfile(
            employee_id=f"emp-pm-{i}",
            name=f"PM{i}",
            designation="PM",
            role_category="PM",
            reports_to_id="emp-ceo-jarvis",
            domains=["saas", "web", "backend"],
            max_concurrent_projects=5,
        )
        for i in range(1, 4)
    ] + [
        EmployeeProfile(
            employee_id="emp-eng-1",
            name="ENG1",
            designation="Engineer",
            role_category="ENGINEER",
            reports_to_id="emp-head-eng-stark",
            domains=["saas", "web", "backend"],
            has_engineering_write_flag=True,
        ),
        EmployeeProfile(
            employee_id="emp-qa-1",
            name="QA1",
            designation="QA",
            role_category="QA",
            reports_to_id="emp-head-qa-veritas",
            domains=["qa", "testing"],
        ),
    ]
    orch = ProjectOrchestrator(pm_registry=DynamicPMRegistry(roster))

    p_low_budget = orch.intake_founder_brief(
        title="Tight Budget App",
        brief="PROBLEM: p1\nUSERS: u1\nFIRST_VERSION: v1\nM01 [P0]: Core",
        tenant_id="tenant-a",
        virtual_credit_budget=5.0,
    )
    p_b = orch.intake_founder_brief(
        title="Tenant B App",
        brief="PROBLEM: p2\nUSERS: u2\nFIRST_VERSION: v1\nM01 [P0]: Core",
        tenant_id="tenant-b",
        virtual_credit_budget=500.0,
    )
    p_c = orch.intake_founder_brief(
        title="Tenant C App",
        brief="PROBLEM: p3\nUSERS: u3\nFIRST_VERSION: v1\nM01 [P0]: Core",
        tenant_id="tenant-c",
        virtual_credit_budget=500.0,
    )

    batch = orch.claim_and_run_fair_multi_project_batch(max_total_steps=15)
    ids_run = [r.project_id for r in batch]
    # First 3 steps hit all 3 distinct projects in round-robin order
    assert set(ids_run[:3]) == {p_low_budget.project_id, p_b.project_id, p_c.project_id}

    # Tight budget project hits BLOCKED / CREDIT_EXHAUSTED without affecting B or C
    assert p_low_budget.status == ProjectRunStatus.BLOCKED
    assert p_low_budget.failure_category == ProjectFailureCategory.CREDIT_EXHAUSTED
    assert p_low_budget.virtual_credits_used == 5.0
    assert p_b.status == ProjectRunStatus.ACTIVE
    assert p_c.status == ProjectRunStatus.ACTIVE
    assert p_b.failure_category == ProjectFailureCategory.NONE
    assert p_c.failure_category == ProjectFailureCategory.NONE

    # Tenant listing isolation
    assert [p.project_id for p in orch.list_projects(tenant_id="tenant-a")] == [p_low_budget.project_id]
    assert [p.project_id for p in orch.list_projects(tenant_id="tenant-b")] == [p_b.project_id]
    assert [p.project_id for p in orch.list_projects(tenant_id="tenant-c")] == [p_c.project_id]


def test_proj006_acc152_project_runner_subprocess_checkpoint_resume_and_bounds(tmp_path: Path) -> None:
    """Real subprocess execution of ago_project_runner.py with --max-hours 25 rejection and atomic checkpoint/resume."""
    # 1. Hard bound rejection (--max-hours 25 -> exit 2)
    bad_high = subprocess.run(
        [sys.executable, str(RUNNER_SCRIPT), "--title", "Bad", "--brief", "M01 [P0]: Core", "--max-hours", "25"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert bad_high.returncode == 2
    assert "--max-hours" in bad_high.stderr

    bad_zero = subprocess.run(
        [sys.executable, str(RUNNER_SCRIPT), "--title", "Bad", "--brief", "M01 [P0]: Core", "--max-hours", "0"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert bad_zero.returncode == 2

    state_file = tmp_path / "runner_state.json"

    # 2. First run advances discovery -> architecture and pauses at founder_approval (exit 3)
    run1 = subprocess.run(
        [
            sys.executable,
            str(RUNNER_SCRIPT),
            "--title",
            "CLI Resume App",
            "--brief",
            "PROBLEM: need cli test\nUSERS: founders\nFIRST_VERSION: v1\nM01 [P0]: Core\nM02 [P1]: Export",
            "--state-file",
            str(state_file),
            "--max-steps",
            "10",
            "--max-hours",
            "1",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run1.returncode == 3, f"stderr={run1.stderr}\nstdout={run1.stdout}"
    out1 = json.loads(run1.stdout)
    project_id = out1["project_id"]
    assert out1["current_stage"] == "implementation"
    assert out1["current_phase"] == "founder_approval"
    assert state_file.is_file()
    # Atomic write leaves no stray tmp files
    assert list(tmp_path.glob("*.tmp.*")) == []
    ckpt1 = json.loads(state_file.read_text(encoding="utf-8"))
    assert ckpt1["schema_version"] == "1.0.0"
    assert ckpt1["stage_order"] == [s.value for s in STAGE_ORDER]
    steps_after_run1 = len(ckpt1["steps_executed"])
    assert steps_after_run1 == out1["steps_executed_total"]

    # 3. Second run resumes, approves plan, integrates prototype, hits step bound (exit 4)
    run2 = subprocess.run(
        [
            sys.executable,
            str(RUNNER_SCRIPT),
            "--state-file",
            str(state_file),
            "--project-id",
            project_id,
            "--approve-plan",
            "--max-steps",
            "2",
            "--max-hours",
            "1",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run2.returncode == 4, f"stderr={run2.stderr}\nstdout={run2.stdout}"
    out2 = json.loads(run2.stdout)
    assert out2["project_id"] == project_id
    assert out2["steps_executed_total"] > steps_after_run1
    ckpt2 = json.loads(state_file.read_text(encoding="utf-8"))
    assert ckpt2["project"]["prototype_integrated"] is True
    assert ckpt2["project"]["module_plan_approved_by_founder"] is True

    # 4. Third run resumes and completes remaining modules, full regression, and release (exit 0)
    run3 = subprocess.run(
        [
            sys.executable,
            str(RUNNER_SCRIPT),
            "--state-file",
            str(state_file),
            "--project-id",
            project_id,
            "--max-steps",
            "20",
            "--max-hours",
            "1",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run3.returncode == 0, f"stderr={run3.stderr}\nstdout={run3.stdout}"
    out3 = json.loads(run3.stdout)
    assert out3["status"] == "completed"
    assert out3["current_stage"] == "release"
    assert out3["current_phase"] == "final_product_verification"
    ckpt3 = json.loads(state_file.read_text(encoding="utf-8"))
    assert all(ckpt3["project"]["stages"][s.value]["status"] == "completed" for s in STAGE_ORDER)
    assert all(m["status"] == "integrated" for m in ckpt3["project"]["module_plan"])
    assert list(tmp_path.glob("*.tmp.*")) == []

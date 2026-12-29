"""One-to-one checklist tests for the next VM verification batch (12 items).

Each test function maps 1:1 to a single checklist item and cleans up its unique
temporary tenant in a `finally` block.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ago.db import pg_store
from ago.domain.primitives import (
    BusinessRuleViolation,
    ConstitutionalViolation,
    TenantIsolationViolation,
)
from ago.github.lifecycle import BugStatus, ReleaseAndBugTracker, ReleaseState
from ago.modules.api_platform import APIPlatformRepository
from ago.modules.economics import EconomicsRepository
from ago.modules.org_os import OrgOsService
from ago.modules.planning import PlanHorizon, PlanItem, PlanningRepository, TaskNode
from ago.modules.workforce_manager import EmployeeRecord, WorkforceManager
from ago.projects import (
    DynamicPMRegistry,
    ProjectLifecycleTracks,
    ProjectOrchestrator,
    StageName,
    StageStatus,
)
from ago.qa import (
    CandidateStagingArea,
    DockerSandboxRunner,
    QAVerdict,
    SandboxFailureCategory,
    SandboxSecurityProfile,
    SourceOnlyRepairCoordinator,
    StagedFileSpec,
    TestRewriteForbiddenError,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
OPERATOR_GUIDE = REPO_ROOT / "docs" / "OPERATOR_GUIDE.md"
LIVE_DOCKER_IMAGE = "python:3.12-slim"


def _tmp_tenant(prefix: str) -> str:
    return f"nextvm-{prefix}-{uuid.uuid4().hex[:10]}"


def _cleanup_tenant(tenant_id: str) -> None:
    tid = pg_store.stable_uuid(tenant_id)
    pg_store.execute_sql("DELETE FROM module_records WHERE tenant_id = %s", (tid,))
    pg_store.execute_sql("DELETE FROM tenants WHERE id = %s", (tid,))


def test_item_acc_21_oos_dispatch_lifecycle_concurrency() -> None:
    """ACC-21: Approved task schedule, dispatch, lifecycle transitions, and concurrency limit in PG."""
    tenant_id = _tmp_tenant("acc21")
    try:
        svc = OrgOsService()
        # Unauthorized role cannot schedule tasks
        with pytest.raises(BusinessRuleViolation):
            svc.schedule_task(
                tenant_id=tenant_id,
                task_id="t-denied",
                title="Unauthorized Task",
                worker_id="emp-eng-01",
                approved_by_role="Employee",
            )

        t1 = svc.schedule_task(
            tenant_id=tenant_id,
            task_id="t-1",
            title="Implement API",
            worker_id="emp-eng-01",
            approved_by_role="Manager",
            max_concurrent_per_worker=1,
        )
        t2 = svc.schedule_task(
            tenant_id=tenant_id,
            task_id="t-2",
            title="Write Docs",
            worker_id="emp-eng-01",
            approved_by_role="Manager",
            max_concurrent_per_worker=1,
        )
        assert t1["status"] == "approved"
        assert t2["status"] == "approved"

        # Cannot complete before dispatch
        with pytest.raises(BusinessRuleViolation):
            svc.complete_task(tenant_id=tenant_id, task_id="t-1", status="completed")

        # Dispatch t1 succeeds; dispatching t2 hits concurrency=1 limit
        d1 = svc.dispatch_task(tenant_id=tenant_id, task_id="t-1")
        assert d1["status"] == "dispatched"
        with pytest.raises(BusinessRuleViolation, match="concurrency"):
            svc.dispatch_task(tenant_id=tenant_id, task_id="t-2")

        # Complete t1 -> frees concurrency slot -> dispatch t2 succeeds
        c1 = svc.complete_task(tenant_id=tenant_id, task_id="t-1", status="completed", outcome="merged")
        assert c1["status"] == "completed"
        d2 = svc.dispatch_task(tenant_id=tenant_id, task_id="t-2")
        assert d2["status"] == "dispatched"

        # Persisted in PostgreSQL
        persisted = {r["task_id"]: r["status"] for r in svc.list_scheduled_tasks(tenant_id)}
        assert persisted["t-1"] == "completed"
        assert persisted["t-2"] == "dispatched"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_acc_23_multilevel_executable_task_dag() -> None:
    """ACC-23: Founder goal delegated as hierarchical, cycle-free executable task DAG in PG."""
    tenant_id = _tmp_tenant("acc23")
    try:
        repo = PlanningRepository()
        annual = repo.create_plan(
            PlanItem(
                plan_id="plan-annual",
                tenant_id=tenant_id,
                goal="Launch AGO v1",
                horizon=PlanHorizon.ANNUAL,
                owner_id="founder-01",
                budget_credits=1000.0,
            ),
            actor_id="founder-01",
        )
        weekly = repo.create_plan(
            PlanItem(
                plan_id="plan-weekly",
                tenant_id=tenant_id,
                goal="Deliver backend milestone",
                horizon=PlanHorizon.WEEKLY,
                parent_plan_id=annual.plan_id,
                owner_id="ceo-01",
                budget_credits=200.0,
            ),
            actor_id="ceo-01",
        )
        # Broader child horizon rejected
        with pytest.raises(BusinessRuleViolation):
            repo.create_plan(
                PlanItem(
                    plan_id="plan-invalid",
                    tenant_id=tenant_id,
                    goal="Bad hierarchy",
                    horizon=PlanHorizon.LIFETIME,
                    parent_plan_id=weekly.plan_id,
                )
            )

        repo.add_task(TaskNode(task_id="a", tenant_id=tenant_id, plan_id=weekly.plan_id, title="Design", estimated_hours=2.0))
        repo.add_task(
            TaskNode(
                task_id="b",
                tenant_id=tenant_id,
                plan_id=weekly.plan_id,
                title="Build",
                estimated_hours=4.0,
                dependencies=["a"],
            )
        )
        repo.add_task(
            TaskNode(
                task_id="c",
                tenant_id=tenant_id,
                plan_id=weekly.plan_id,
                title="Verify",
                estimated_hours=1.5,
                dependencies=["b"],
            )
        )
        # Self-dependency rejected
        with pytest.raises(BusinessRuleViolation):
            repo.add_task(
                TaskNode(
                    task_id="self-loop",
                    tenant_id=tenant_id,
                    plan_id=weekly.plan_id,
                    title="Loop",
                    dependencies=["self-loop"],
                )
            )

        dag = repo.get_dag_order(tenant_id, weekly.plan_id)
        assert dag["execution_order"] == ["a", "b", "c"]
        assert dag["critical_path_hours"] == 7.5
        assert dag["task_count"] == 3
    finally:
        _cleanup_tenant(tenant_id)


def test_item_acc_60_controlled_automatic_staffing() -> None:
    """ACC-60: Bounded CEO-chartered staffing proposal without duplicates or privilege escalation."""
    tenant_id = _tmp_tenant("acc60")
    try:
        wm = WorkforceManager(tenant_id=tenant_id)
        # Inactive charter rejected
        with pytest.raises(ConstitutionalViolation):
            wm.propose_staffing(
                proposal_id="sp-inactive",
                proposed_role="DataEngineer",
                proposed_name="Nova Data",
                requested_scopes=["data.read"],
                charter_allowed_scopes=["data.read"],
                charter_active=False,
            )
        # Privilege escalation rejected
        with pytest.raises(ConstitutionalViolation):
            wm.propose_staffing(
                proposal_id="sp-priv",
                proposed_role="Founder",
                proposed_name="Fake Founder",
                requested_scopes=["data.read"],
                charter_allowed_scopes=["data.read"],
                charter_active=True,
            )
        # Scope escalation rejected
        with pytest.raises(ConstitutionalViolation):
            wm.propose_staffing(
                proposal_id="sp-scope",
                proposed_role="DataEngineer",
                proposed_name="Nova Data",
                requested_scopes=["admin.root"],
                charter_allowed_scopes=["data.read"],
                charter_active=True,
            )
        # Duplicate role rejected ('QA' already exists in defaults)
        with pytest.raises(BusinessRuleViolation):
            wm.propose_staffing(
                proposal_id="sp-dup",
                proposed_role="QA",
                proposed_name="Duplicate QA",
                requested_scopes=["qa.run"],
                charter_allowed_scopes=["qa.run"],
                charter_active=True,
            )
        # Valid bounded proposal persisted in PG
        prop = wm.propose_staffing(
            proposal_id="sp-ok",
            proposed_role="DataEngineer",
            proposed_name="Nova Data",
            requested_scopes=["data.read"],
            charter_allowed_scopes=["data.read", "qa.run"],
            charter_active=True,
        )
        assert prop["status"] == "pending_approval"
        persisted = pg_store.get_record(tenant_id, "workforce_manager", "staffing_proposal", "sp-ok")
        assert persisted is not None
        assert persisted["proposed_role"] == "DataEngineer"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_org_012_unstaffed_stage_staffing_proposal() -> None:
    """ORG-012: Automatically staff an unstaffed project stage with independent QA and no duplicates."""
    tenant_id = _tmp_tenant("org012")
    try:
        registry = DynamicPMRegistry()
        orch = ProjectOrchestrator(pm_registry=registry)
        project = orch.intake_founder_brief(
            title="ORG-012 Staffing Test",
            brief="Verify unstaffed backend SaaS stage assignment with independent QA.",
            tenant_id=tenant_id,
        )
        stage = project.stages[StageName.DISCOVERY]
        assert stage.assigned_worker_id is None
        assert stage.qa_reviewer_id is None

        authorized = orch.authorize_stage_staffing_and_hierarchy(project.project_id, StageName.DISCOVERY)
        assert authorized.assigned_worker_id is not None
        assert authorized.qa_reviewer_id is not None
        assert authorized.assigned_worker_id != authorized.qa_reviewer_id
        assert authorized.assigned_worker_id != project.active_pm_id
        assert authorized.qa_reviewer_id != project.active_pm_id
        assert authorized.hierarchy_approved is True
        assert authorized.status == StageStatus.READY
    finally:
        _cleanup_tenant(tenant_id)


def test_item_acc_125_tenant_scoped_tool_execution() -> None:
    """ACC-125: Approved safe tools execute under employee-specific scopes with tenant isolation and audit."""
    tenant_a = _tmp_tenant("acc125a")
    tenant_b = _tmp_tenant("acc125b")
    try:
        repo = APIPlatformRepository()
        repo.register_tool(
            tenant_id=tenant_a,
            tool_id="tool-lint",
            name="Safe Linter",
            required_scope="code.lint",
            approved=True,
        )
        repo.register_tool(
            tenant_id=tenant_a,
            tool_id="tool-unapproved",
            name="Unapproved Tool",
            required_scope="code.lint",
            approved=False,
        )

        # Unapproved tool denied
        with pytest.raises(BusinessRuleViolation):
            repo.execute_tool(
                tenant_id=tenant_a,
                tool_id="tool-unapproved",
                employee_id="emp-dev-01",
                employee_scopes=["code.lint"],
            )
        # Missing employee scope denied and audited
        with pytest.raises(BusinessRuleViolation):
            repo.execute_tool(
                tenant_id=tenant_a,
                tool_id="tool-lint",
                employee_id="emp-ops-01",
                employee_scopes=["docs.read"],
            )
        # Cross-tenant execution denied
        with pytest.raises(TenantIsolationViolation):
            repo.execute_tool(
                tenant_id=tenant_b,
                tool_id="tool-lint",
                employee_id="emp-dev-01",
                employee_scopes=["code.lint"],
            )
        # Authorized scoped execution succeeds and records audit
        receipt = repo.execute_tool(
            tenant_id=tenant_a,
            tool_id="tool-lint",
            employee_id="emp-dev-01",
            employee_scopes=["code.lint"],
            payload={"target": "app.py"},
        )
        assert receipt["status"] == "executed"
        audit = repo.list_tool_audit(tenant_a)
        statuses = {a["status"] for a in audit}
        assert statuses == {"denied", "executed"}
    finally:
        _cleanup_tenant(tenant_a)
        _cleanup_tenant(tenant_b)


def test_item_acc_126_worker_monitoring_incident_notifications() -> None:
    """ACC-126: Live health checks and durable incident notifications without fictitious activity."""
    tenant_id = _tmp_tenant("acc126")
    try:
        wm = WorkforceManager(tenant_id=tenant_id)
        now = datetime.now(UTC)

        # No heartbeat -> unhealthy + durable incident (no synthetic healthy fallback)
        missing = wm.check_worker_health(worker_id="emp-dev-01", max_stale_seconds=60.0, now=now)
        assert missing["healthy"] is False
        assert missing["reason"] == "missing_heartbeat"
        assert missing["incident"] is not None

        # Fresh heartbeat -> healthy
        hb = wm.record_worker_heartbeat(worker_id="emp-dev-01", status="healthy", observed_at=now)
        assert hb["synthetic"] is False
        healthy = wm.check_worker_health(worker_id="emp-dev-01", max_stale_seconds=60.0, now=now + timedelta(seconds=10))
        assert healthy["healthy"] is True

        # Stale heartbeat -> unhealthy + durable incident persisted in PG
        stale = wm.check_worker_health(worker_id="emp-dev-01", max_stale_seconds=60.0, now=now + timedelta(seconds=120))
        assert stale["healthy"] is False
        assert stale["reason"] == "stale_heartbeat"
        incidents = wm.list_incidents()
        reasons = {i["reason"] for i in incidents}
        assert {"missing_heartbeat", "stale_heartbeat"}.issubset(reasons)
    finally:
        _cleanup_tenant(tenant_id)


def test_item_acc_97_auto_bug_diagnosis_source_only_repair() -> None:
    """ACC-97: Real Docker python:3.12-slim fail -> diagnosis -> source-only repair -> retest PASS."""
    tenant_id = _tmp_tenant("acc97")
    try:
        profile = SandboxSecurityProfile(docker_image=LIVE_DOCKER_IMAGE, timeout_seconds=30.0)
        runner = DockerSandboxRunner(staging_area=CandidateStagingArea(), profile=profile)
        ok, msg = runner.check_docker_available()
        assert ok, f"Real Docker daemon required: {msg}"

        test_code = (
            "import unittest\n"
            "from src.calc import add\n\n"
            "class TestCalc(unittest.TestCase):\n"
            "    def test_add(self):\n"
            "        self.assertEqual(add(2, 3), 5)\n"
        )
        broken_files = [
            StagedFileSpec(path="src/__init__.py", content="", kind="source"),
            StagedFileSpec(path="src/calc.py", content="def add(a: int, b: int) -> int:\n    return a - b\n", kind="source"),
            StagedFileSpec(path="tests/test_calc.py", content=test_code, kind="test"),
        ]
        failed = runner.run_candidate_tests(tenant_id=tenant_id, project_id="proj-acc97", files=broken_files)
        assert failed.passed is False
        assert failed.verdict == QAVerdict.FAIL
        assert failed.failure_category == SandboxFailureCategory.ASSERTION_FAILURE

        coordinator = SourceOnlyRepairCoordinator(runner)

        # Attempting to rewrite tests must be forbidden
        tampered_files = [
            StagedFileSpec(path="src/__init__.py", content="", kind="source"),
            StagedFileSpec(path="src/calc.py", content="def add(a: int, b: int) -> int:\n    return a - b\n", kind="source"),
            StagedFileSpec(
                path="tests/test_calc.py",
                content=test_code.replace("self.assertEqual(add(2, 3), 5)", "self.assertEqual(add(2, 3), -1)"),
                kind="test",
            ),
        ]
        with pytest.raises(TestRewriteForbiddenError):
            coordinator.execute_authorized_repair(
                tenant_id=tenant_id,
                project_id="proj-acc97",
                task_id="task-acc97",
                authorized_by_id="emp-head-qa-veritas",
                failed_receipt=failed,
                original_files=broken_files,
                repaired_files=tampered_files,
            )

        # Source-only repair keeps test byte-for-byte unchanged and passes in real Docker
        repaired_files = [
            StagedFileSpec(path="src/__init__.py", content="", kind="source"),
            StagedFileSpec(path="src/calc.py", content="def add(a: int, b: int) -> int:\n    return a + b\n", kind="source"),
            StagedFileSpec(path="tests/test_calc.py", content=test_code, kind="test"),
        ]
        repair_receipt = coordinator.execute_authorized_repair(
            tenant_id=tenant_id,
            project_id="proj-acc97",
            task_id="task-acc97",
            authorized_by_id="emp-head-qa-veritas",
            failed_receipt=failed,
            original_files=broken_files,
            repaired_files=repaired_files,
        )
        assert repair_receipt.tests_verified_unchanged is True
        assert repair_receipt.succeeded is True
        assert repair_receipt.retest_receipt is not None
        assert repair_receipt.retest_receipt.passed is True
        assert repair_receipt.retest_receipt.verdict == QAVerdict.PASS
    finally:
        _cleanup_tenant(tenant_id)


def test_item_acc_98_versioning_release_rollback_maintenance() -> None:
    """ACC-98: Versioned release approval, deploy, non-destructive rollback, and tracked bug maintenance."""
    tenant_id = _tmp_tenant("acc98")
    try:
        tracker = ReleaseAndBugTracker()
        rel = tracker.propose_release(
            project_id=f"proj-{tenant_id}",
            repo_full_name="rudrasinha05/NewAGO",
            tag="v1.0.0",
            commit_sha="aaa1111",
            rollback_target_sha="0009999",
            notes="Initial release candidate",
        )
        assert rel.state == ReleaseState.PROPOSED
        approved = tracker.approve_release(rel.release_id, approved_by="founder-01")
        assert approved.state == ReleaseState.APPROVED
        deployed = tracker.mark_deployed(rel.release_id)
        assert deployed.state == ReleaseState.DEPLOYED

        bug = tracker.report_bug(
            project_id=f"proj-{tenant_id}",
            title="Regression in billing export",
            severity="high",
            linked_commit_sha="aaa1111",
        )
        assert bug.status == BugStatus.OPEN

        rolled_back = tracker.rollback_release(rel.release_id, reason="High-severity billing regression")
        assert rolled_back.state == ReleaseState.ROLLED_BACK
        assert rolled_back.rollback_target_sha == "0009999"

        fixed = tracker.update_bug_status(
            bug.bug_id,
            status=BugStatus.RESOLVED,
            fixed_by_commit_sha="bbb2222",
            diagnosis_summary="Fixed export rounding",
        )
        assert fixed.status == BugStatus.RESOLVED
        assert fixed.fixed_by_commit_sha == "bbb2222"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_proj_003_team_selection_role_skill_availability() -> None:
    """PROJ-003: Real team selection scored by role, skill match, and workload availability."""
    tenant_id = _tmp_tenant("proj003")
    try:
        wm = WorkforceManager(tenant_id=tenant_id)
        wm.add_employee(
            EmployeeRecord(
                employee_id="emp-dev-busy",
                name="Busy Dev",
                role="Employee",
                assigned_model="cloud-strong",
                workload_score=0.95,
                tenant_id=tenant_id,
                skills=["python", "fastapi"],
                qa_passes=10,
                qa_fails=0,
            )
        )
        decision = wm.auto_assign_task(
            tenant_id=tenant_id,
            task_id="task-api-1",
            task_type="code",
            required_role="Employee",
            required_skills=["python", "fastapi"],
            actor_role="Manager",
        )
        # Idle well-matched emp-dev-01 beats saturated emp-dev-busy
        assert decision.selected_employee_id == "emp-dev-01"
        assert decision.score > 0
        assert len(decision.candidates) >= 2
    finally:
        _cleanup_tenant(tenant_id)


def test_item_proj_013_separate_lifecycle_statuses() -> None:
    """PROJ-013: Five separate lifecycle tracks persisted independently in PostgreSQL."""
    tenant_id = _tmp_tenant("proj013")
    try:
        tracks = ProjectLifecycleTracks(
            development_status="code_complete",
            internal_review_status="final_qa_passed",
            release_status="awaiting_founder_release",
            maintenance_status="monitoring",
            commercial_status="no_verified_income",
            verified_income_amount=0.0,
        )
        pg_store.upsert_record(tenant_id, "projects", "lifecycle", "proj-1", tracks.model_dump(mode="json"))
        raw = pg_store.get_record(tenant_id, "projects", "lifecycle", "proj-1")
        assert raw is not None
        loaded = ProjectLifecycleTracks.model_validate(raw)
        assert loaded.development_status == "code_complete"
        assert loaded.internal_review_status == "final_qa_passed"
        assert loaded.release_status == "awaiting_founder_release"
        assert loaded.maintenance_status == "monitoring"
        assert loaded.commercial_status == "no_verified_income"
        assert loaded.verified_income_amount == 0.0
    finally:
        _cleanup_tenant(tenant_id)


def test_item_bus_003_market_proposals_labelled_hypothesis() -> None:
    """BUS-003: Unvalidated market proposals are strictly labelled 'hypothesis' until evidence validates demand."""
    tenant_id = _tmp_tenant("bus003")
    try:
        repo = EconomicsRepository()
        prop = repo.create_market_proposal(
            tenant_id=tenant_id,
            proposal_id="mp-1",
            title="AI Compliance Copilot",
            summary="Potential SaaS vertical for SMBs",
            created_by="ceo-01",
        )
        assert prop["label"] == "hypothesis"

        # Cannot validate without concrete evidence
        with pytest.raises(BusinessRuleViolation):
            repo.validate_market_proposal(
                tenant_id=tenant_id,
                proposal_id="mp-1",
                validated_by="founder-01",
                evidence_refs=[],
            )
        assert repo.get_market_proposal(tenant_id, "mp-1")["label"] == "hypothesis"

        # With evidence references, promotes to validated_demand
        validated = repo.validate_market_proposal(
            tenant_id=tenant_id,
            proposal_id="mp-1",
            validated_by="founder-01",
            evidence_refs=["loi-signed-2026-12", "paid-pilot-invoice-001"],
        )
        assert validated["label"] == "validated_demand"
        assert len(validated["evidence_refs"]) == 2
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a11_l06_operator_update_rollback_docs() -> None:
    """A11-L06: Verify docs/OPERATOR_GUIDE.md covers start, update, backup, rollback, and object recovery."""
    tenant_id = _tmp_tenant("a11l06")
    try:
        assert OPERATOR_GUIDE.exists(), "docs/OPERATOR_GUIDE.md must exist"
        text = OPERATOR_GUIDE.read_text(encoding="utf-8").lower()
        for required_topic in ("start", "update", "backup", "rollback", "object recovery"):
            assert required_topic in text, f"docs/OPERATOR_GUIDE.md is missing required topic: '{required_topic}'"
    finally:
        _cleanup_tenant(tenant_id)

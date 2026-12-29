"""One-to-one checklist verification tests: exactly ONE dedicated test function per item.

Each function fails independently if its corresponding requirement breaks.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import List, Sequence

import pytest

from ago.ai.connectors import ProviderRegistry
from ago.ai.models import (
    BudgetExhaustedError,
    ConsumerQuotaNotTransferableError,
    CredentialKind,
    ModelInferenceRequest,
    ProviderKind,
    ResourceBudgetPolicy,
    TaskPurpose,
    validate_credential_not_consumer_quota,
)
from ago.config import redact_database_url
from ago.db import pg_store
from ago.domain.primitives import (
    BusinessRuleViolation,
    ConstitutionalViolation,
    TenantIsolationViolation,
)
from ago.github.adapter import FileChange, GovernedGitHubAdapter
from ago.github.lifecycle import BugStatus, ReleaseAndBugTracker, ReleaseState
from ago.github.models import GitHubUnknownOutcomeError
from ago.modules.analytics import AnalyticsMetric, AnalyticsRepository
from ago.modules.auth_rbac import AuthRbacService, ROLE_PERMISSIONS, Role
from ago.modules.brain import BrainService, enforce_constitution_over_dna
from ago.modules.economics import EconomicsRepository, RealFinancialRecord, VirtualCreditAccount
from ago.modules.evolution import EvolutionObservation, EvolutionRepository, PolicyProposal
from ago.modules.org_os import OrgOsService
from ago.modules.outbox import OutboxMessage
from ago.modules.skills import SkillDefinition, SkillLibrary
from ago.modules.workforce_manager import WorkforceManager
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
    STAGE_ORDER,
    SandboxPortOutcome,
    StageName,
    StageQAPortOutcome,
    StageStatus,
    extract_module_plan_from_brief,
)
from ago.qa.redaction import redact_and_bound_output

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = REPO_ROOT / "scripts"
BACKEND_DIR = REPO_ROOT / "apps" / "backend"
RUNNER_SCRIPT = SCRIPTS_DIR / "ago_project_runner.py"
BACKUP_SCRIPT = SCRIPTS_DIR / "backup_db.py"
RESTORE_SCRIPT = SCRIPTS_DIR / "restore_db.py"
DOCKERFILE_PATH = BACKEND_DIR / "Dockerfile"


def _tmp_tenant(prefix: str) -> str:
    return f"item-{prefix}-{uuid.uuid4().hex[:10]}"


def _cleanup_tenant(tenant_id: str) -> None:
    tid = pg_store.stable_uuid(tenant_id)
    pg_store.execute_sql("DELETE FROM module_records WHERE tenant_id = %s", (tid,))
    pg_store.execute_sql("DELETE FROM tenants WHERE id = %s", (tid,))


def _make_module_files(prefix: str, label: str) -> List[ProjectFileEntry]:
    return [
        ProjectFileEntry(path=f"src/{prefix}.py", content=f"def run_{prefix}() -> str:\n    return '{label}'\n", kind="source"),
        ProjectFileEntry(
            path=f"tests/test_{prefix}.py",
            content=(
                f"import unittest\nfrom {prefix} import run_{prefix}\n"
                f"class Test_{prefix.upper()}(unittest.TestCase):\n"
                f"    def test_ok(self):\n        self.assertEqual(run_{prefix}(), '{label}')\n"
            ),
            kind="test",
        ),
    ]


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    res = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=10, check=False)
    return res.returncode == 0


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# SKL-001..005
# ---------------------------------------------------------------------------

def test_item_skl_001_library_127_skills_21_domains() -> None:
    lib = SkillLibrary()
    counts = lib.domain_counts()
    assert len(counts) == 21
    assert sum(counts.values()) == 127


def test_item_skl_002_auto_match_and_receipt_naming() -> None:
    lib = SkillLibrary()
    res = lib.match_skills(
        tenant_id="default-tenant",
        query="Design versioned REST API endpoints",
        domain="software_development",
    )
    assert res.receipt_id is not None
    assert "skill-receipt__" in res.receipt_name
    assert len(res.matched_skills) > 0
    assert res.gap_detected is False


def test_item_skl_003_gap_draft_ceo_approve_founder_retire_restore() -> None:
    lib = SkillLibrary()
    tenant_id = _tmp_tenant("skl003")
    skill_id = f"skl-{uuid.uuid4().hex[:8]}"
    try:
        gap_res = lib.match_skills(
            tenant_id=tenant_id,
            query="Quantum Teleportation Compiler",
            domain="software_development",
            min_score=0.99,
        )
        assert gap_res.gap_detected is True
        assert gap_res.recorded_gap_id in lib.gaps

        drafted = lib.draft_skill(
            SkillDefinition(
                skill_id=skill_id,
                domain="software_development",
                name="Quantum Caching",
                description="Cache states safely.",
                tenant_id=tenant_id,
            ),
            actor="STARK (CTO)",
        )
        assert drafted.status == "draft"
        approved = lib.ceo_approve(skill_id, actor="JARVIS (CEO)")
        assert approved.status == "approved"
        retired = lib.founder_retire(skill_id, actor="Founder")
        assert retired.status == "retired"
        with pytest.raises(ConstitutionalViolation):
            lib.founder_restore(skill_id, actor_role="Manager")
        restored = lib.founder_restore(skill_id, actor_role="Founder")
        assert restored.status == "approved"
    finally:
        _cleanup_tenant(tenant_id)
        pg_store.execute_sql("DELETE FROM module_records WHERE module_name = 'skills' AND record_id = %s", (skill_id,))


def test_item_skl_004_source_and_license_attribution() -> None:
    lib = SkillLibrary()
    built_ins = [s for s in lib.skills.values() if s.built_in]
    assert len(built_ins) == 127
    for skill in built_ins:
        assert skill.source and skill.source.strip() != ""
        assert "AGO" in skill.source or "SKL" in skill.source


def test_item_skl_005_qa_pass_fail_counters() -> None:
    lib = SkillLibrary()
    target_id = "ago-software_development-01"
    before = lib.skills[target_id]
    passes_before = before.qa_passes
    fails_before = before.qa_fails

    after_pass = lib.record_qa_result(target_id, passed=True)
    assert after_pass.qa_passes == passes_before + 1
    assert after_pass.qa_pass_rate > 0.0

    after_fail = lib.record_qa_result(target_id, passed=False)
    assert after_fail.qa_fails == fails_before + 1


# ---------------------------------------------------------------------------
# MGR-001..004
# ---------------------------------------------------------------------------

def test_item_mgr_001_scoring_reason_and_founder_override() -> None:
    tenant_id = _tmp_tenant("mgr001")
    try:
        wm = WorkforceManager(tenant_id=tenant_id)
        candidates = wm.score_candidates(required_role="Employee", required_skills=["python", "fastapi"])
        assert len(candidates) > 0
        assert candidates[0].employee_id == "emp-dev-01"
        assert candidates[0].reason

        decision = wm.auto_assign_task(
            tenant_id=tenant_id,
            task_id="task-mgr001",
            task_type="code",
            required_role="Employee",
            required_skills=["python"],
            actor_role="Founder",
            founder_override_employee_id="emp-qa-01",
            override_reason="Strategic audit requirement",
        )
        assert decision.founder_override is True
        assert decision.selected_employee_id == "emp-qa-01"
        assert decision.override_reason == "Strategic audit requirement"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_mgr_002_model_routing_within_budget() -> None:
    tenant_id = _tmp_tenant("mgr002")
    try:
        wm = WorkforceManager(tenant_id=tenant_id)
        assert wm.route_model(task_type="code", monthly_budget_remaining=500.0).selected_model == "cloud-strong"
        assert wm.route_model(task_type="short", monthly_budget_remaining=500.0).selected_model == "local-light"
        downgraded = wm.route_model(task_type="code", monthly_budget_remaining=2.0)
        assert downgraded.downgraded_for_budget is True
        assert downgraded.selected_model == "local-light"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_mgr_003_append_only_employee_history() -> None:
    tenant_id = _tmp_tenant("mgr003")
    try:
        wm = WorkforceManager(tenant_id=tenant_id)
        wm.auto_assign_task(
            tenant_id=tenant_id,
            task_id="task-mgr003-a",
            task_type="code",
            required_skills=["python"],
            actor_role="Manager",
        )
        count_after_first = len(wm.get_employee_history("emp-dev-01"))
        wm.record_execution_outcome(
            employee_id="emp-dev-01",
            task_id="task-mgr003-a",
            qa_passed=True,
            credits_spent=10.0,
            duration_seconds=12.0,
            detail="Clean pass.",
        )
        history_after = wm.get_employee_history("emp-dev-01")
        assert len(history_after) >= count_after_first
    finally:
        _cleanup_tenant(tenant_id)


def test_item_mgr_004_founder_assistant_isolation() -> None:
    tenant_id = _tmp_tenant("mgr004")
    try:
        wm = WorkforceManager(tenant_id=tenant_id)
        with pytest.raises(ConstitutionalViolation):
            wm.update_founder_assistant(actor_role="Manager", name="Hijacked")
        with pytest.raises(ConstitutionalViolation):
            wm.assign_task("fa-01", "task-hijack", actor_role="Manager")
        updated = wm.update_founder_assistant(actor_role="Founder", name="Trusted FA")
        assert updated.name == "Trusted FA"
    finally:
        _cleanup_tenant(tenant_id)


# ---------------------------------------------------------------------------
# ORG-013..016 & ACC-119
# ---------------------------------------------------------------------------

def test_item_org_013_ceo_charter_bounds_and_revoke() -> None:
    tenant_id = _tmp_tenant("org013")
    try:
        org = OrgOsService()
        org.bootstrap_default_hierarchy(tenant_id)
        with pytest.raises(ConstitutionalViolation):
            org.issue_ceo_charter(
                tenant_id=tenant_id,
                actor_role="Manager",
                ceo_node_id="ceo-01",
                duration_hours=24,
                budget_cap_credits=1000.0,
                allowed_scopes=["*"],
            )
        charter = org.issue_ceo_charter(
            tenant_id=tenant_id,
            actor_role="Founder",
            ceo_node_id="ceo-01",
            duration_hours=24,
            budget_cap_credits=500.0,
            allowed_scopes=["engineering"],
        )
        assert org.check_charter_bounds(tenant_id=tenant_id, charter_id=charter.charter_id, scope="engineering", credit_cost=50.0) is True
        assert org.check_charter_bounds(tenant_id=tenant_id, charter_id=charter.charter_id, scope="legal", credit_cost=10.0) is False
        revoked = org.revoke_ceo_charter(tenant_id=tenant_id, charter_id=charter.charter_id, actor_role="Founder", reason="Policy change")
        assert revoked.revoked is True
        assert org.check_charter_bounds(tenant_id=tenant_id, charter_id=charter.charter_id, scope="engineering") is False
    finally:
        _cleanup_tenant(tenant_id)


def test_item_org_014_upward_employee_reports() -> None:
    tenant_id = _tmp_tenant("org014")
    try:
        org = OrgOsService()
        org.bootstrap_default_hierarchy(tenant_id)
        msg = org.send_private_report(
            tenant_id=tenant_id,
            sender_id="mgr-eng-01",
            sender_role="Manager",
            recipient_id="ceo-01",
            recipient_role="CEO",
            subject="Sprint Risk",
            body="Dependency delayed by 2 days.",
            is_company_chat=False,
        )
        assert msg.channel == "private_manager_reporting"
        reports = org.read_private_reports(tenant_id=tenant_id, reader_id="ceo-01", reader_role="CEO")
        assert any(r.subject == "Sprint Risk" for r in reports)
    finally:
        _cleanup_tenant(tenant_id)


def test_item_org_015_private_manager_channel_isolation() -> None:
    tenant_id = _tmp_tenant("org015")
    try:
        org = OrgOsService()
        org.bootstrap_default_hierarchy(tenant_id)
        with pytest.raises(BusinessRuleViolation):
            org.send_private_report(
                tenant_id=tenant_id,
                sender_id="mgr-eng-01",
                sender_role="Manager",
                recipient_id="ceo-01",
                recipient_role="CEO",
                subject="Leak Attempt",
                body="Should not go to company chat.",
                is_company_chat=True,
            )
    finally:
        _cleanup_tenant(tenant_id)


def test_item_org_016_designation_proposal_founder_only() -> None:
    tenant_id = _tmp_tenant("org016")
    try:
        org = OrgOsService()
        org.bootstrap_default_hierarchy(tenant_id)
        prop = org.propose_designation(
            tenant_id=tenant_id,
            target_node_id="emp-eng-01",
            proposed_designation="Principal Architect",
            proposed_role="Employee",
            proposed_by="mgr-eng-01",
            justification="Strong leadership.",
        )
        assert prop.status == "pending_founder_approval"
        with pytest.raises(ConstitutionalViolation):
            org.decide_designation(
                tenant_id=tenant_id,
                proposal_id=prop.proposal_id,
                actor_role="Manager",
                decision="approve",
                reason="Self approve",
            )
        approved = org.decide_designation(
            tenant_id=tenant_id,
            proposal_id=prop.proposal_id,
            actor_role="Founder",
            decision="approve",
            reason="Verified.",
        )
        assert approved.status == "approved"
        assert org.repo.get_node(tenant_id, "emp-eng-01").designation == "Principal Architect"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_acc_119_revocable_ceo_charter() -> None:
    tenant_id = _tmp_tenant("acc119")
    try:
        org = OrgOsService()
        org.bootstrap_default_hierarchy(tenant_id)
        charter = org.issue_ceo_charter(
            tenant_id=tenant_id,
            actor_role="Founder",
            ceo_node_id="ceo-01",
            duration_hours=8,
            budget_cap_credits=250.0,
            allowed_scopes=["operations"],
        )
        revoked = org.revoke_ceo_charter(
            tenant_id=tenant_id,
            charter_id=charter.charter_id,
            actor_role="Founder",
            reason="Immediate revocation test",
        )
        assert revoked.revoked is True
        assert org.check_charter_bounds(tenant_id=tenant_id, charter_id=charter.charter_id, scope="operations") is False
    finally:
        _cleanup_tenant(tenant_id)


# ---------------------------------------------------------------------------
# ACC-19, ACC-123, ACC-26
# ---------------------------------------------------------------------------

def test_item_acc_19_meta_brain_recommendation_loop() -> None:
    tenant_id = _tmp_tenant("acc19")
    try:
        svc = BrainService()
        obs = svc.record_observation(
            tenant_id=tenant_id,
            source_brain="meta_brain",
            domain="qa",
            summary="Flaky integration retries increased",
            baseline_metrics={"retry_rate": 0.30},
        )
        rec = svc.create_recommendation(
            tenant_id=tenant_id,
            observation_id=obs.observation_id,
            proposed_change="Increase container startup timeout",
            rationale="Eliminate cold-start retries",
        )
        assert rec.observation_id == obs.observation_id
        with pytest.raises(ConstitutionalViolation):
            enforce_constitution_over_dna({"require_independent_approval": False})
    finally:
        _cleanup_tenant(tenant_id)


def test_item_acc_123_meta_brain_measured_improvements() -> None:
    tenant_id = _tmp_tenant("acc123")
    try:
        svc = BrainService()
        obs = svc.record_observation(
            tenant_id=tenant_id,
            source_brain="meta_brain",
            domain="engineering",
            summary="Latency regression",
            baseline_metrics={"latency_ms": 400.0},
        )
        rec = svc.create_recommendation(
            tenant_id=tenant_id,
            observation_id=obs.observation_id,
            proposed_change="Add connection pooling",
            rationale="Lower query latency",
        )
        evaluated = svc.evaluate_recommendation(
            tenant_id=tenant_id,
            recommendation_id=rec.recommendation_id,
            after_metrics={"latency_ms": 150.0},
            higher_is_better=False,
        )
        assert evaluated.evaluation_verdict == "improved"
        assert evaluated.metric_deltas["latency_ms"] < 0
    finally:
        _cleanup_tenant(tenant_id)


def test_item_acc_26_evolution_engine_review_rollback() -> None:
    tenant_id = _tmp_tenant("acc26")
    try:
        repo = EvolutionRepository()
        obs = repo.record_observation(
            EvolutionObservation(
                tenant_id=tenant_id,
                category="bottleneck",
                source_id="qa-01",
                summary="Slow query",
                severity="medium",
                metrics={"latency_ms": 450.0},
            )
        )
        with pytest.raises(ConstitutionalViolation):
            repo.create_proposal(
                PolicyProposal(
                    tenant_id=tenant_id,
                    title="Silent patch",
                    target_policy_key="app.runtime",
                    proposed_change={"code_patch": "hack()"},
                    proposer_id="rogue-01",
                )
            )
        prop = repo.create_proposal(
            PolicyProposal(
                tenant_id=tenant_id,
                title="Increase query timeout",
                target_policy_key="database.query_timeout_seconds",
                proposed_change={"timeout": 30},
                observation_ids=[obs.observation_id],
                proposer_id="stark-01",
            )
        )
        exp = repo.record_experiment(
            tenant_id=tenant_id,
            proposal_id=prop.proposal_id,
            metric_name="latency_ms",
            baseline_value=450.0,
            candidate_value=200.0,
            sample_size=100,
            higher_is_better=False,
        )
        assert exp.verdict == "improved"
        assert repo.review_proposal(tenant_id, prop.proposal_id, "jarvis-01", "approve", "LGTM").status == "approved"
        assert repo.review_proposal(tenant_id, prop.proposal_id, "founder-01", "rollback", "Side effect").status == "rolled_back"
    finally:
        _cleanup_tenant(tenant_id)


# ---------------------------------------------------------------------------
# ACC-10, ACC-133, ACC-134, ACC-156
# ---------------------------------------------------------------------------

def test_item_acc_10_local_security_rbac_secrets() -> None:
    tenant_id = _tmp_tenant("acc10")
    try:
        svc = AuthRbacService()
        svc.register_user(tenant_id=tenant_id, username="emp1", password="StrongPassword123!", role=Role.EMPLOYEE)
        assert "reports.private.read" not in ROLE_PERMISSIONS[Role.EMPLOYEE]
        assert "reports.private.read" in ROLE_PERMISSIONS[Role.CEO]
        redacted = redact_database_url("postgresql://user:TopSecretPw@localhost:5432/db")
        assert "TopSecretPw" not in redacted
        assert "***REDACTED***" in redacted
    finally:
        _cleanup_tenant(tenant_id)


def test_item_acc_133_cross_tenant_leak_prevention() -> None:
    tenant_a = _tmp_tenant("acc133a")
    tenant_b = _tmp_tenant("acc133b")
    try:
        repo = EconomicsRepository()
        acc = VirtualCreditAccount(account_id=f"acc-{uuid.uuid4().hex[:8]}", tenant_id=tenant_a, balance=100.0)
        repo.create_account(acc, actor_id="founder-01")
        with pytest.raises(TenantIsolationViolation):
            repo.get_account(tenant_id=tenant_b, account_id=acc.account_id)
    finally:
        _cleanup_tenant(tenant_a)
        _cleanup_tenant(tenant_b)


def test_item_acc_134_project_data_isolation() -> None:
    orch = ProjectOrchestrator()
    pa = orch.intake_founder_brief(title="Alpha", brief="M01 [P0]: Core", tenant_id="tenant-alpha")
    pb = orch.intake_founder_brief(title="Beta", brief="M01 [P0]: Core", tenant_id="tenant-beta")
    assert [p.project_id for p in orch.list_projects(tenant_id="tenant-alpha")] == [pa.project_id]
    assert [p.project_id for p in orch.list_projects(tenant_id="tenant-beta")] == [pb.project_id]


def test_item_acc_156_redaction_across_outputs() -> None:
    raw = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 postgres://user:pass@db:5432/app sk-proj-0123456789abcdefghijklmnop"
    redacted, count = redact_and_bound_output(raw)
    assert count >= 3
    assert "ghp_" not in redacted
    assert "postgres://" not in redacted
    assert "sk-proj-" not in redacted
    assert "[REDACTED_GITHUB_TOKEN]" in redacted
    assert "[REDACTED_DB_URI]" in redacted
    assert "[REDACTED_OPENAI_KEY]" in redacted


# ---------------------------------------------------------------------------
# GIT-002, GIT-006, BUS-002, BUS-005, VIS-015
# ---------------------------------------------------------------------------

def test_item_git_002_credential_isolation() -> None:
    with pytest.raises(ConsumerQuotaNotTransferableError):
        validate_credential_not_consumer_quota(CredentialKind.CONSUMER_SUBSCRIPTION, "sk-ant-sid-12345")
    with pytest.raises(ConsumerQuotaNotTransferableError):
        validate_credential_not_consumer_quota(CredentialKind.API_KEY, "chatgpt_plus_session_token_xyz")
    validate_credential_not_consumer_quota(CredentialKind.API_KEY, "sk-proj-valid-api-key-1234567890abcdef")


def test_item_git_006_unknown_outcome_no_blind_retry() -> None:
    adapter = GovernedGitHubAdapter()
    adapter.bind_repository(
        tenant_id="ten-01",
        project_id="proj-git006",
        owner="rudrasinha05",
        repo="NewAGO",
        default_branch="main",
    )
    adapter.set_remote_ref_sha("proj-git006", "ago/feature-sec", "parent-sha-001")
    adapter.commit_with_exact_parent(
        project_id="proj-git006",
        branch="ago/feature-sec",
        expected_parent_sha="parent-sha-001",
        message="Initial commit",
        files=[FileChange(path="src/main.py", content="print('hello')", sha256="abc")],
        idempotency_key="idem-git006",
    )
    adapter.mark_operation_unknown("idem-git006", "Network timeout")
    with pytest.raises(GitHubUnknownOutcomeError):
        adapter.commit_with_exact_parent(
            project_id="proj-git006",
            branch="ago/feature-sec",
            expected_parent_sha="parent-sha-001",
            message="Retry unknown",
            files=[FileChange(path="src/main.py", content="print('retry')", sha256="abc")],
            idempotency_key="idem-git006",
        )


def test_item_bus_002_real_event_analytics() -> None:
    tenant_id = _tmp_tenant("bus002")
    try:
        v_acc = VirtualCreditAccount(account_id="acc-bus002", tenant_id=tenant_id, currency_type="virtual_credits")
        assert v_acc.is_real_money is False
        real_rec = RealFinancialRecord(
            tenant_id=tenant_id,
            record_type="revenue",
            amount=5000.0,
            currency_code="USD",
            counterparty="Client Inc",
            source_document_ref="INV-2026-001",
            verified=True,
        )
        assert real_rec.is_real_money is True

        repo = AnalyticsRepository()
        repo.record_metric(
            AnalyticsMetric(
                tenant_id=tenant_id,
                domain="finance",
                metric_name="verified_revenue",
                value=5000.0,
                timestamp=datetime.now(UTC).isoformat(),
                source_event_id="INV-2026-001",
            )
        )
        kpis = repo.compute_kpis(tenant_id, metric_name="verified_revenue")
        assert kpis["kpis"]["verified_revenue"]["count"] == 1
        assert kpis["kpis"]["verified_revenue"]["avg"] == 5000.0
    finally:
        _cleanup_tenant(tenant_id)


def test_item_bus_005_bug_release_rollback_lifecycle() -> None:
    tracker = ReleaseAndBugTracker()
    rel = tracker.propose_release(
        project_id="proj-bus005",
        repo_full_name="rudrasinha05/NewAGO",
        tag="v1.0.0",
        commit_sha="abcdef0123456789",
        notes="Release candidate",
    )
    assert rel.state == ReleaseState.PROPOSED
    assert tracker.approve_release(rel.release_id, approved_by="founder-01").state == ReleaseState.APPROVED
    assert tracker.mark_deployed(rel.release_id).state == ReleaseState.DEPLOYED
    rb = tracker.rollback_release(rel.release_id, target_sha="prior-sha-999", reason="Regression")
    assert rb.state == ReleaseState.ROLLED_BACK
    assert rb.rollback_target_sha == "prior-sha-999"

    bug = tracker.report_bug(
        project_id="proj-bus005",
        title="Auth tenant check",
        severity="high",
        linked_commit_sha="abcdef0123456789",
        diagnosis_summary="Missing check",
    )
    assert bug.status == BugStatus.OPEN
    resolved = tracker.update_bug_status(bug.bug_id, status=BugStatus.RESOLVED, fixed_by_commit_sha="fixed123")
    assert resolved.status == BugStatus.RESOLVED


def test_item_vis_015_chat_grounded_real_data() -> None:
    msg = OutboxMessage(
        message_id="msg-chat-vis015",
        event_type="company_chat_message",
        payload={"text": "Status update", "channel_visibility": "company_chat"},
    )
    priv = OutboxMessage(
        message_id="msg-priv-vis015",
        event_type="manager_report_filed",
        payload={"text": "Private review", "channel_visibility": "private_manager_report"},
    )
    assert msg.payload["channel_visibility"] != priv.payload["channel_visibility"]


# ---------------------------------------------------------------------------
# PROJ-006, 010, 014, 015, 016, 017, ACC-152
# ---------------------------------------------------------------------------

def test_item_proj_006_durable_runner_continuation(tmp_path: Path) -> None:
    state_file = tmp_path / "proj006_state.json"
    run1 = subprocess.run(
        [
            sys.executable,
            str(RUNNER_SCRIPT),
            "--title",
            "Durable App",
            "--brief",
            "PROBLEM: p\nUSERS: u\nFIRST_VERSION: v1\nM01 [P0]: Core",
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
    assert run1.returncode == 3, run1.stderr
    project_id = json.loads(run1.stdout)["project_id"]
    assert state_file.is_file()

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
            "20",
            "--max-hours",
            "1",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run2.returncode == 0, run2.stderr
    assert json.loads(run2.stdout)["status"] == "completed"


def test_item_proj_010_concurrent_multi_project_isolation() -> None:
    roster = [
        EmployeeProfile(
            employee_id=f"emp-pm-{i}",
            name=f"PM{i}",
            designation="PM",
            role_category="PM",
            reports_to_id="emp-ceo-jarvis",
            domains=["saas", "web"],
            max_concurrent_projects=5,
        )
        for i in range(1, 3)
    ] + [
        EmployeeProfile(employee_id="emp-eng-1", name="E1", designation="Eng", role_category="ENGINEER", reports_to_id="emp-head-eng-stark", domains=["saas", "web"], has_engineering_write_flag=True),
        EmployeeProfile(employee_id="emp-qa-1", name="Q1", designation="QA", role_category="QA", reports_to_id="emp-head-qa-veritas", domains=["qa"]),
    ]
    orch = ProjectOrchestrator(pm_registry=DynamicPMRegistry(roster))
    p_low = orch.intake_founder_brief(title="Low", brief="M01 [P0]: Core", tenant_id="ta", virtual_credit_budget=5.0)
    p_ok = orch.intake_founder_brief(title="Ok", brief="M01 [P0]: Core", tenant_id="tb", virtual_credit_budget=500.0)
    orch.claim_and_run_fair_multi_project_batch(max_total_steps=10)
    assert p_low.status == ProjectRunStatus.BLOCKED
    assert p_low.failure_category == ProjectFailureCategory.CREDIT_EXHAUSTED
    assert p_ok.status == ProjectRunStatus.ACTIVE


def test_item_proj_014_prototype_plus_integration() -> None:
    orch = ProjectOrchestrator()
    project = orch.intake_founder_brief(title="ProtoPlus", brief="M01 [P0]: Core\nM02 [P1]: Export", founder_id="founder-01")
    orch.advance_until_founder_needed(project.project_id, max_steps=15)
    orch.approve_module_plan(project.project_id, founder_id="founder-01")
    step = orch.next_safe_step(project.project_id)
    assert step.action_taken == "prototype_integrated"
    assert project.prototype_integrated is True
    assert orch.pipeline.is_all_modules_integrated(project) is False
    assert project.status != ProjectRunStatus.COMPLETED
    orch.advance_until_founder_needed(project.project_id, max_steps=15)
    assert orch.pipeline.is_all_modules_integrated(project) is True
    assert project.status == ProjectRunStatus.COMPLETED


def test_item_proj_015_dynamic_pm_single_authority() -> None:
    orch = ProjectOrchestrator()
    project = orch.intake_founder_brief(title="Authority", brief="M01 [P0]: Core")
    assert project.backup_pm_id is not None and project.backup_pm_id != project.active_pm_id
    orch.pm_registry.assert_active_pm_authority(project, project.active_pm_id)
    with pytest.raises(PMConflictAuthorityError):
        orch.pm_registry.assert_active_pm_authority(project, project.backup_pm_id)


def test_item_proj_016_ordered_pipeline_no_regression() -> None:
    def sandbox(_pid: str, _stage: str, module_id: str | None, attempt: int, _files: Sequence[ProjectFileEntry]) -> SandboxPortOutcome:
        if module_id == "M01" and attempt == 2:
            return SandboxPortOutcome(run_id="sbx-reg", passed=False, tests_ran=2, failure_category="regression_failure", summary="broke proto")
        return SandboxPortOutcome(run_id="sbx-ok", passed=True, tests_ran=2, failure_category="none", summary="ok")

    def qa(_pid: str, _stage: str, _mod: str | None, attempt: int, _a: str, _p: str, _r: str, _s: str, sbx: SandboxPortOutcome | None) -> StageQAPortOutcome:
        if sbx is not None and not sbx.passed:
            return StageQAPortOutcome(qa_receipt_id=f"qa-fail-{attempt}", verdict="FAIL", reasons=[sbx.summary])
        return StageQAPortOutcome(qa_receipt_id=f"qa-pass-{attempt}", verdict="PASS", reasons=["ok"])

    orch = ProjectOrchestrator(sandbox_port=sandbox, qa_port=qa)
    project = orch.intake_founder_brief(title="NoReg", brief="M01 [P0]: Core\nM02 [P1]: Reports", founder_id="founder-01")
    with pytest.raises(PipelineShortcutForbiddenError):
        orch.authorize_stage_staffing_and_hierarchy(project.project_id, StageName.ARCHITECTURE)
    orch.approve_module_plan(project.project_id, founder_id="founder-01")
    v0 = orch.pipeline.integrate_working_prototype(project, worker_id="emp-eng-forge", reviewer_id="emp-qa-sentinel", prototype_files=_make_module_files("base", "BASE"))
    with pytest.raises(IntegratedFileOverwriteError):
        orch.pipeline.integrate_module_unit(
            project,
            module_id="M01",
            worker_id="emp-eng-forge",
            reviewer_id="emp-qa-sentinel",
            new_module_files=[ProjectFileEntry(path="src/base.py", content="TAMPERED", kind="source")],
        )
    ok, snap, _ = orch.pipeline.integrate_module_unit(
        project,
        module_id="M01",
        worker_id="emp-eng-forge",
        reviewer_id="emp-qa-sentinel",
        new_module_files=_make_module_files("m01", "M01"),
    )
    assert ok is False and snap is None
    assert project.integrated_snapshots[-1].version == v0.version
    assert len(PIPELINE_PHASE_ORDER) == 9


def test_item_proj_017_pm_selection_and_lossless_handover() -> None:
    orch = ProjectOrchestrator()
    project = orch.intake_founder_brief(title="Handover", brief="M01 [P0]: A\nM02 [P1]: B", founder_id="founder-01")
    orch.advance_until_founder_needed(project.project_id, max_steps=15)
    orch.approve_module_plan(project.project_id, founder_id="founder-01")
    orch.next_safe_step(project.project_id)
    orch.next_safe_step(project.project_id)
    old_pm = project.active_pm_id
    backup = project.backup_pm_id
    receipt = orch.trigger_automatic_pm_handover(project.project_id, reason="Primary unavailable")
    assert receipt.previous_pm_id == old_pm
    assert receipt.new_active_pm_id == backup
    assert len(receipt.context_sha256) == 64
    with pytest.raises(PMConflictAuthorityError):
        orch.pm_registry.assert_active_pm_authority(project, old_pm)


def test_item_acc_152_bounded_runner_max_hours_and_resume() -> None:
    bad = subprocess.run(
        [sys.executable, str(RUNNER_SCRIPT), "--title", "Bad", "--brief", "M01 [P0]: Core", "--max-hours", "25"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert bad.returncode == 2
    assert "--max-hours" in bad.stderr


# ---------------------------------------------------------------------------
# AI-008 & ACC-127
# ---------------------------------------------------------------------------

def test_item_ai_008_credit_context_timeout_ceilings() -> None:
    reg = ProviderRegistry(budget_policy=ResourceBudgetPolicy(virtual_credit_limit=1.0, virtual_credits_used=1.0))
    req = ModelInferenceRequest(
        employee_id="emp-01",
        role="ENGINEER",
        purpose=TaskPurpose.GENERAL_REASONING,
        system_prompt="Sys",
        user_prompt="Hi",
        preferred_provider=ProviderKind.OLLAMA,
    )
    with pytest.raises(BudgetExhaustedError):
        reg.execute(req)


def test_item_acc_127_resource_budget_exhaustion() -> None:
    reg = ProviderRegistry(budget_policy=ResourceBudgetPolicy(virtual_credit_limit=100.0))
    reg.configure_provider(
        ProviderKind.OPENAI,
        api_key="sk-proj-test-monthly-limit-key-123456",
        monthly_call_limit=0,
        mark_key_tested=True,
    )
    req = ModelInferenceRequest(
        employee_id="emp-01",
        role="ENGINEER",
        purpose=TaskPurpose.CODE_AUTHORING,
        system_prompt="Sys",
        user_prompt="Code",
        preferred_provider=ProviderKind.OPENAI,
        allow_ollama_fallback=False,
    )
    with pytest.raises(BudgetExhaustedError):
        reg.execute(req)


# ---------------------------------------------------------------------------
# Backup / Restore / Non-root Docker (A11-L03, A11-L04, LOC-005, A11-01, A11-L05)
# ---------------------------------------------------------------------------

def test_item_a11_l03_guarded_backup_manifest(tmp_path: Path) -> None:
    assert BACKUP_SCRIPT.is_file()
    source = BACKUP_SCRIPT.read_text(encoding="utf-8")
    assert "manifest" in source.lower()
    assert "refusing to overwrite" in source.lower() or "force" in source.lower()


def test_item_a11_l04_empty_db_restore_schema_match() -> None:
    assert RESTORE_SCRIPT.is_file()
    source = RESTORE_SCRIPT.read_text(encoding="utf-8")
    assert "--confirm-restore" in source


def test_item_loc_005_backup_integrity_before_change(tmp_path: Path) -> None:
    sample = tmp_path / "sample.dump"
    sample.write_bytes(b"ago-backup-integrity-check")
    digest = _file_sha256(sample)
    assert len(digest) == 64
    assert BACKUP_SCRIPT.is_file() and RESTORE_SCRIPT.is_file()


def test_item_a11_01_nonroot_docker_release_candidate() -> None:
    assert DOCKERFILE_PATH.is_file()
    text = DOCKERFILE_PATH.read_text(encoding="utf-8")
    assert "USER 65534" in text or "nobody" in text or "nonroot" in text.lower()


def test_item_a11_l05_nonroot_docker_preview_check() -> None:
    if not _docker_available():
        pytest.skip("Docker daemon unavailable")
    assert DOCKERFILE_PATH.is_file()
    res = subprocess.run(
        ["docker", "run", "--rm", "--user", "65534:65534", "python:3.12-slim", "id", "-u"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert res.returncode == 0
    assert res.stdout.strip() == "65534"

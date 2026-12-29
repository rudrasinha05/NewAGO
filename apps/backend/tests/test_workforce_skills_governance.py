"""Comprehensive tests for Workforce, Skills, and Governance modules (SKL-001..005, MGR-001..004, ORG-012..016, ACC-19, ACC-123, ACC-26)."""

from __future__ import annotations

import pytest
from datetime import datetime, timedelta, UTC

from ago.modules.skills import SkillLibrary, SkillDefinition
from ago.modules.workforce_manager import WorkforceManager, EmployeeRecord
from ago.modules.org_os import OrgOsService, OrgNode, BoardDebateSession, BoardVote, CEOCharter
from ago.modules.brain import BrainService, BrainObservation, BrainRecommendation, enforce_constitution_over_dna
from ago.modules.evolution import EvolutionRepository, EvolutionObservation, PolicyProposal
from ago.domain.primitives import BusinessRuleViolation, ConstitutionalViolation, TenantIsolationViolation


# 1. SKL-001..005: Skills Library & Governance Tests
def test_skl_127_skills_and_domains() -> None:
    lib = SkillLibrary()
    counts = lib.domain_counts()
    assert len(counts) == 21
    total_builtins = sum(counts.values())
    assert total_builtins == 127, f"Expected 127 built-in skills across 21 domains, got {total_builtins}"


def test_skl_matching_and_receipt_naming() -> None:
    lib = SkillLibrary()
    match_res = lib.match_skills(tenant_id="tenant-1", query="Design versioned REST API endpoints", domain="software_development")
    assert match_res.receipt_id is not None
    assert "skill-receipt__" in match_res.receipt_name
    assert len(match_res.matched_skills) > 0
    assert match_res.gap_detected is False


def test_skl_gap_recording_and_lifecycle() -> None:
    lib = SkillLibrary()
    # Unmatched query triggers gap recording
    match_res = lib.match_skills(tenant_id="tenant-1", query="Quantum Teleportation Compiler", domain="software_development", min_score=0.99)
    assert match_res.gap_detected is True
    assert match_res.recorded_gap_id is not None
    assert match_res.recorded_gap_id in lib.gaps

    # STARK draft -> JARVIS approve/deny -> Founder retire/restore
    custom_skill = SkillDefinition(
        skill_id="skl-custom-01",
        domain="software_development",
        name="Quantum Caching",
        description="Cache states in quantum memory.",
        tenant_id="tenant-1",
    )
    drafted = lib.draft_skill(custom_skill, actor="STARK (CTO)")
    assert drafted.status == "draft"

    approved = lib.ceo_approve("skl-custom-01", actor="JARVIS (CEO)")
    assert approved is not None
    assert approved.status == "approved"
    assert approved.reviewed_by == "JARVIS (CEO)"

    # Deny test
    denied_skill = SkillDefinition(
        skill_id="skl-custom-02",
        domain="software_development",
        name="Bad Skill",
        description="Bad.",
        tenant_id="tenant-1",
    )
    lib.draft_skill(denied_skill)
    with pytest.raises(BusinessRuleViolation):
        lib.ceo_deny("skl-custom-02", reason="")  # requires reason
    denied = lib.ceo_deny("skl-custom-02", reason="Insecure logic.")
    assert denied.status == "denied"
    assert denied.deny_reason == "Insecure logic."

    # Retire & Restore (Founder only)
    retired = lib.founder_retire("skl-custom-01", actor="Founder")
    assert retired.status == "retired"

    with pytest.raises(ConstitutionalViolation):
        lib.founder_restore("skl-custom-01", actor_role="Manager")

    restored = lib.founder_restore("skl-custom-01", actor_role="Founder")
    assert restored.status == "approved"


def test_skl_qa_counters() -> None:
    lib = SkillLibrary()
    updated = lib.record_qa_result("ago-software_development-01", passed=True)
    assert updated.qa_passes >= 1
    assert updated.qa_pass_rate > 0.0

    updated_fail = lib.record_qa_result("ago-software_development-01", passed=False)
    assert updated_fail.qa_fails >= 1


# 2. MGR-001..004: Workforce Manager & Founder Assistant Tests
def test_mgr_scoring_and_override() -> None:
    wm = WorkforceManager(tenant_id="tenant-1")
    candidates = wm.score_candidates(required_role="Employee", required_skills=["python", "fastapi"])
    assert len(candidates) > 0
    top = candidates[0]
    assert top.employee_id == "emp-dev-01"

    # Founder override assignment
    decision = wm.auto_assign_task(
        tenant_id="tenant-1",
        task_id="task-100",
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


def test_mgr_model_routing_and_budgets() -> None:
    wm = WorkforceManager(tenant_id="tenant-1")
    # High rigor code task
    routing_code = wm.route_model(task_type="code", monthly_budget_remaining=500.0)
    assert routing_code.selected_model == "cloud-strong"

    # Short / light task
    routing_short = wm.route_model(task_type="short", monthly_budget_remaining=500.0)
    assert routing_short.selected_model == "local-light"

    # Budget limit downgrade
    routing_budget = wm.route_model(task_type="code", monthly_budget_remaining=2.0)
    assert routing_budget.downgraded_for_budget is True
    assert routing_budget.selected_model == "local-light"


def test_mgr_employee_history_and_outcomes() -> None:
    wm = WorkforceManager(tenant_id="tenant-1")
    wm.auto_assign_task(
        tenant_id="tenant-1",
        task_id="task-200",
        task_type="code",
        required_skills=["python"],
        actor_role="Manager",
    )
    history_before = wm.get_employee_history("emp-dev-01")
    assert len(history_before) >= 1

    outcome = wm.record_execution_outcome(
        employee_id="emp-dev-01",
        task_id="task-200",
        qa_passed=True,
        credits_spent=10.0,
        duration_seconds=15.5,
        detail="Successful execution.",
    )
    assert outcome.qa_passed is True
    assert outcome.credits_spent == 10.0


def test_mgr_founder_assistant_isolation() -> None:
    wm = WorkforceManager(tenant_id="tenant-1")
    # Manager blocked from updating Founder Assistant
    with pytest.raises(ConstitutionalViolation):
        wm.update_founder_assistant(actor_role="Manager", name="Hacked Assistant")

    # Manager blocked from assigning task to Founder Assistant
    with pytest.raises(ConstitutionalViolation):
        wm.assign_task("fa-01", "task-999", actor_role="Manager")

    # Founder allowed
    fa_updated = wm.update_founder_assistant(actor_role="Founder", name="Trusted Assistant")
    assert fa_updated.name == "Trusted Assistant"


# 3. ORG-012..016 & ACC-119: Org OS & Governance Tests
def test_org_bootstrap_and_designation_proposal() -> None:
    org = OrgOsService()
    nodes = org.bootstrap_default_hierarchy("tenant-1")
    assert len(nodes) >= 6

    # ORG-016 designation proposal (never auto-applied)
    prop = org.propose_designation(
        tenant_id="tenant-1",
        target_node_id="emp-eng-01",
        proposed_designation="Principal Software Architect",
        proposed_role="Employee",
        proposed_by="mgr-eng-01",
        justification="Demonstrated architectural leadership.",
    )
    assert prop.status == "pending_founder_approval"

    # Non-founder denied decision
    with pytest.raises(ConstitutionalViolation):
        org.decide_designation(
            tenant_id="tenant-1",
            proposal_id=prop.proposal_id,
            actor_role="Manager",
            decision="approve",
            reason="Trying to self-approve",
        )

    # Founder approves
    approved_prop = org.decide_designation(
        tenant_id="tenant-1",
        proposal_id=prop.proposal_id,
        actor_role="Founder",
        decision="approve",
        reason="Approved by executive review.",
    )
    assert approved_prop.status == "approved"
    node_updated = org.repo.get_node("tenant-1", "emp-eng-01")
    assert node_updated.designation == "Principal Software Architect"


def test_org_ceo_charter_and_private_channel() -> None:
    org = OrgOsService()
    org.bootstrap_default_hierarchy("tenant-1")

    # ORG-013: CEO Charter (Founder only)
    with pytest.raises(ConstitutionalViolation):
        org.issue_ceo_charter(
            tenant_id="tenant-1",
            actor_role="Manager",
            ceo_node_id="ceo-01",
            duration_hours=24,
            budget_cap_credits=1000.0,
            allowed_scopes=["*"],
        )

    charter = org.issue_ceo_charter(
        tenant_id="tenant-1",
        actor_role="Founder",
        ceo_node_id="ceo-01",
        duration_hours=24,
        budget_cap_credits=1000.0,
        allowed_scopes=["engineering", "operations"],
    )
    assert charter.charter_id is not None
    assert org.check_charter_bounds(tenant_id="tenant-1", charter_id=charter.charter_id, scope="engineering", credit_cost=50.0) is True

    # Revoke charter
    revoked = org.revoke_ceo_charter(tenant_id="tenant-1", charter_id=charter.charter_id, actor_role="Founder", reason="Policy realignment.")
    assert revoked.revoked is True
    assert org.check_charter_bounds(tenant_id="tenant-1", charter_id=charter.charter_id, scope="engineering") is False

    # ORG-014..015: Private Manager Channel (separated from company chat)
    with pytest.raises(BusinessRuleViolation):
        org.send_private_report(
            tenant_id="tenant-1",
            sender_id="mgr-eng-01",
            sender_role="Manager",
            recipient_id="ceo-01",
            recipient_role="CEO",
            subject="Escalation",
            body="Team risk.",
            is_company_chat=True,  # Forbidden over company chat
        )

    priv_msg = org.send_private_report(
        tenant_id="tenant-1",
        sender_id="mgr-eng-01",
        sender_role="Manager",
        recipient_id="ceo-01",
        recipient_role="CEO",
        subject="Blocker Report",
        body="Upstream dependency delayed.",
        is_company_chat=False,
    )
    assert priv_msg.channel == "private_manager_reporting"


# 4. ACC-19 / ACC-123 / ACC-26: Meta Brain & Evolution Engine Tests
def test_brain_meta_observation_and_constitution_precedence() -> None:
    brain_svc = BrainService()
    # Constitution > DNA check (violating protected policy or immutable law)
    with pytest.raises(ConstitutionalViolation):
        enforce_constitution_over_dna({"require_independent_approval": False})

    with pytest.raises(ConstitutionalViolation):
        enforce_constitution_over_dna({}, law_ids_targeted=["LAW-001"])


def test_evolution_engine_safe_experimentation() -> None:
    evo_repo = EvolutionRepository()
    obs = EvolutionObservation(
        tenant_id="tenant-1",
        category="bottleneck",
        source_id="qa-01",
        summary="High latency in API query route",
        severity="medium",
        metrics={"latency_ms": 450.0},
    )
    evo_repo.record_observation(obs)

    # Policy proposal (parameter only, no silent code writes)
    prop = PolicyProposal(
        tenant_id="tenant-1",
        title="Increase query timeout limit",
        target_policy_key="database.query_timeout_seconds",
        proposed_change={"timeout": 30},
        observation_ids=[obs.observation_id],
        proposer_id="stark-01",
    )
    saved_prop = evo_repo.create_proposal(prop)
    assert saved_prop.status == "draft"

    # Refusal of silent code writes
    bad_prop = PolicyProposal(
        tenant_id="tenant-1",
        title="Unauthorized code patch",
        target_policy_key="app.runtime",
        proposed_change={"code_patch": "print('hacking')"},
        proposer_id="rogue-01",
    )
    with pytest.raises(ConstitutionalViolation):
        evo_repo.create_proposal(bad_prop)

    # Experiment run (baseline vs candidate)
    exp = evo_repo.record_experiment(
        tenant_id="tenant-1",
        proposal_id=saved_prop.proposal_id,
        metric_name="latency_ms",
        baseline_value=450.0,
        candidate_value=200.0,
        sample_size=100,
        higher_is_better=False,  # lower latency is better
    )
    assert exp.verdict == "improved"

    # Reviewer approval & rollback test
    approved = evo_repo.review_proposal("tenant-1", saved_prop.proposal_id, reviewer_id="jarvis-01", decision="approve", note="Approved after validation.")
    assert approved.status == "approved"

    rolled_back = evo_repo.review_proposal("tenant-1", saved_prop.proposal_id, reviewer_id="founder-01", decision="rollback", note="Rolled back due to side effect.")
    assert rolled_back.status == "rolled_back"

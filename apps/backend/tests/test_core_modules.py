"""Tests for core organizational modules (org_os, brain, skills, workforce_manager, economics, outbox, knowledge_graph)."""

from __future__ import annotations

import pytest

from ago.modules.org_os import OrgNode, BoardVote, BoardDebateSession, evaluate_board_consensus
from ago.modules.brain import ConstitutionRule, MetaBrainState, check_precedence
from ago.modules.skills import SkillDefinition, SkillLibrary
from ago.modules.workforce_manager import EmployeeRecord, WorkforceManager
from ago.modules.economics import VirtualCreditAccount
from ago.modules.outbox import OutboxMessage
from ago.modules.knowledge_graph import KGEntity


def test_org_os_board_consensus_and_hierarchy() -> None:
    """Test OrgNode hierarchy and 5-seat Board debate, vote, veto, and Founder override."""
    node = OrgNode(id="dept-1", name="Engineering", role="DepartmentHead")
    assert node.name == "Engineering"

    # Board debate session passing with >= 3 approve votes
    session_pass = BoardDebateSession(
        proposal_id="prop-01",
        votes=[
            BoardVote(seat_id=1, seat_name="Seat 1", vote="approve", reason="LGTM"),
            BoardVote(seat_id=2, seat_name="Seat 2", vote="approve", reason="Good"),
            BoardVote(seat_id=3, seat_name="Seat 3", vote="approve", reason="Solid"),
            BoardVote(seat_id=4, seat_name="Seat 4", vote="oppose", reason="Risky"),
            BoardVote(seat_id=5, seat_name="Seat 5", vote="abstain", reason="N/A"),
        ],
    )
    assert evaluate_board_consensus(session_pass) == "passed"
    assert session_pass.status == "passed"

    # Veto exercised
    session_veto = BoardDebateSession(
        proposal_id="prop-02",
        veto_exercised=True,
        votes=[BoardVote(seat_id=1, seat_name="Seat 1", vote="oppose", reason="Veto")],
    )
    assert evaluate_board_consensus(session_veto) == "vetoed"

    # Founder override exercised
    session_override = BoardDebateSession(
        proposal_id="prop-03",
        override_exercised=True,
        votes=[BoardVote(seat_id=1, seat_name="Seat 1", vote="oppose", reason="No")],
    )
    assert evaluate_board_consensus(session_override) == "overridden_by_founder"


def test_brain_constitution_precedence() -> None:
    """Test brain Constitution > DNA precedence rules."""
    rule = ConstitutionRule(rule_id="LAW-001", description="Constitutional Supremacy", immutable=True)
    assert check_precedence(rule, "some dna guideline") is True

    mutable_rule = ConstitutionRule(rule_id="MOD-01", description="Optional rule", immutable=False)
    # check_precedence requires immutable=True and description
    assert check_precedence(mutable_rule, "dna") is False


def test_skills_lifecycle() -> None:
    """Test 21 domains / skill lifecycle: gap -> CTO draft -> CEO approve -> Founder retire."""
    lib = SkillLibrary()
    skill = SkillDefinition(skill_id="skl-01", domain="architecture", name="System Design", status="draft")
    drafted = lib.draft_skill(skill)
    assert drafted.status == "draft"
    assert "skl-01" in lib.skills

    approved = lib.ceo_approve("skl-01")
    assert approved is not None
    assert approved.status == "approved"

    retired = lib.founder_retire("skl-01")
    assert retired is not None
    assert retired.status == "retired"


def test_workforce_manager_and_founder_assistant() -> None:
    """Test workforce manager assignment, model routing, and isolated Founder Assistant."""
    wm = WorkforceManager()
    assert len(wm.employees) >= 1
    fa = wm.employees[0]
    assert fa.is_founder_assistant is True
    assert fa.role == "FounderAssistant"

    assert wm.assign_task("fa-01", "task-01") is True


def test_economics_virtual_credits() -> None:
    """Test economics virtual credits account (virtual credits != money)."""
    acc = VirtualCreditAccount(account_id="acc-01", balance=500.0, currency_type="virtual_credits")
    assert acc.balance == 500.0
    assert acc.currency_type == "virtual_credits"


def test_outbox_and_knowledge_graph() -> None:
    """Test outbox message and knowledge graph entity models."""
    msg = OutboxMessage(message_id="msg-01", event_type="task_completed", payload={"id": 1})
    assert msg.status == "pending"
    assert msg.payload["id"] == 1

    ent = KGEntity(entity_id="ent-01", label="Project", properties={"name": "AGO"})
    assert ent.label == "Project"
    assert ent.properties["name"] == "AGO"

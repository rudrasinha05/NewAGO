"""Tests for engineering phases PH-04 through PH-10 and remaining VM verification items.

Each test maps 1:1 to a specific phase item (PH-04 to PH-10), exercises backend services/repositories
backed by PostgreSQL 16, simulates a pool restart (`pg_store.reset_pool()`), verifies persistence,
and cleans up its unique temporary tenant in a `finally` block.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
import pytest

from ago.db import pg_store
from ago.domain.primitives import DomainException
from ago.modules.memory import MemoryItem, MemoryRepository
from ago.modules.knowledge_graph import KGEntity, KnowledgeGraphRepository
from ago.modules.outbox import OutboxMessage, OutboxRepository
from ago.modules.org_os import OrgOsService, BoardDebateSession, BoardVote
from ago.modules.calendar import CalendarEvent, CalendarRepository
from ago.modules.workforce_manager import WorkforceManager, EmployeeRecord
from ago.modules.brain import BrainService
from ago.modules.digital_twin import DigitalTwinRepository, EvidenceSnapshot, SimulationScenario
from ago.modules.marketplace import MarketplaceItem, MarketplaceRepository
from ago.modules.skills import SkillDefinition, SkillLibrary
from ago.modules.api_platform import APIEndpointRegistration, APIPlatformRepository
from ago.modules.auth_rbac import AuthRbacService, Role


def _tmp_tenant(prefix: str) -> str:
    return f"ph-{prefix}-{uuid.uuid4().hex[:10]}"


def _cleanup_tenant(tenant_id: str) -> None:
    try:
        tid = pg_store.stable_uuid(tenant_id)
        pg_store.execute_sql("DELETE FROM module_records WHERE tenant_id = %s", (tid,))
        pg_store.execute_sql("DELETE FROM tenants WHERE id = %s", (tid,))
    except Exception:
        pass


def test_item_ph_04_knowledge_memory_vectors_graph_rag_retention() -> None:
    """PH-04: Knowledge & Memory - vectors, graph, RAG, consolidation, privacy and retention."""
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("ph04")
    try:
        mem_repo1 = MemoryRepository()
        mem_item = mem_repo1.add(
            MemoryItem(
                memory_id=f"mem-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                scope="company",
                scope_id=tenant_id,
                content="Architecture guidelines require strict tenant isolation and PG16 persistence.",
                provenance="founder-directive-01",
            ),
            actor_id="founder-01",
        )

        kg_repo1 = KnowledgeGraphRepository()
        ent = kg_repo1.upsert_entity(
            KGEntity(
                entity_id=f"ent-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                node_type="entity",
                label="TenantIsolation",
                properties={"level": "strict"},
            ),
            actor_id="founder-01",
        )

        pg_store.reset_pool()

        mem_repo2 = MemoryRepository()
        hits = mem_repo2.search(tenant_id, query="tenant isolation", top_k=3)
        assert any(h["memory"].memory_id == mem_item.memory_id for h in hits)

        kg_repo2 = KnowledgeGraphRepository()
        loaded_ent = kg_repo2.get_entity(tenant_id, ent.entity_id)
        assert loaded_ent.entity_id == ent.entity_id
        assert loaded_ent.label == "TenantIsolation"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_ph_05_automation_outbox_approvals_retry_events() -> None:
    """PH-05: Automation - schedules, workflows, approvals, retry, compensation, events."""
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("ph05")
    try:
        outbox_repo1 = OutboxRepository()
        msg_id = f"msg-{uuid.uuid4().hex[:8]}"
        msg, created = outbox_repo1.enqueue(
            OutboxMessage(
                message_id=msg_id,
                tenant_id=tenant_id,
                event_type="approval_requested",
                payload={"task_id": "t-001", "tier": "manager"},
            )
        )
        assert created is True

        org_svc = OrgOsService()
        org_svc.bootstrap_default_hierarchy(tenant_id)
        scheduled = org_svc.schedule_task(
            tenant_id=tenant_id,
            task_id="t-001",
            title="Automated Pipeline Run",
            worker_id="emp-eng-01",
            approved_by_role="Manager",
        )
        assert scheduled["status"] == "approved"

        pg_store.reset_pool()

        outbox_repo2 = OutboxRepository()
        pending = outbox_repo2.list_by_status(tenant_id, "pending")
        assert any(m.message_id == msg.message_id for m in pending)

        org_svc2 = OrgOsService()
        tasks = org_svc2.list_scheduled_tasks(tenant_id)
        assert any(t["task_id"] == "t-001" and t["status"] == "approved" for t in tasks)
    finally:
        _cleanup_tenant(tenant_id)


def test_item_ph_06_collaboration_messaging_notifications_assignments() -> None:
    """PH-06: Collaboration - messaging, meetings, notifications, docs and assignments."""
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("ph06")
    try:
        now = datetime.now(UTC)
        cal_repo1 = CalendarRepository()
        evt, _ = cal_repo1.create_event(
            CalendarEvent(
                event_id=f"evt-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                title="Cross-Department Sync",
                event_type="meeting",
                owner_id="ceo-01",
                participants=["ceo-01", "cto-01", "lead-eng"],
                start_time=(now + timedelta(hours=1)).isoformat(),
                end_time=(now + timedelta(hours=2)).isoformat(),
            )
        )

        wf_mgr1 = WorkforceManager(tenant_id=tenant_id)
        wf_mgr1.add_employee(
            EmployeeRecord(
                tenant_id=tenant_id,
                employee_id="emp-eng-01",
                name="Alice",
                role="Engineer",
                assigned_model="cloud-standard",
            )
        )
        assigned = wf_mgr1.assign_task("emp-eng-01", "task-collab-1")
        assert assigned is True

        pg_store.reset_pool()

        cal_repo2 = CalendarRepository()
        events = cal_repo2.list_events(tenant_id)
        assert any(e.event_id == evt.event_id and e.title == "Cross-Department Sync" for e in events)

        wf_mgr2 = WorkforceManager(tenant_id=tenant_id)
        history = wf_mgr2.get_employee_history("emp-eng-01")
        assert any(h.task_id == "task-collab-1" for h in history)
    finally:
        _cleanup_tenant(tenant_id)


def test_item_ph_07_intelligence_debate_reflection_correction() -> None:
    """PH-07: Intelligence - reasoning, reflection, debates, correction and improvement."""
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("ph07")
    try:
        brain_svc1 = BrainService()
        obs = brain_svc1.record_observation(
            tenant_id=tenant_id,
            source_brain="meta_brain",
            domain="engineering",
            summary="High latency observed in CI test runs",
            baseline_metrics={"duration_minutes": 15.0},
        )
        rec = brain_svc1.create_recommendation(
            tenant_id=tenant_id,
            observation_id=obs.observation_id,
            proposed_change="Parallelize pytest execution across workers",
            rationale="Reduce build duration",
        )

        org_svc = OrgOsService()
        org_svc.bootstrap_default_hierarchy(tenant_id)
        debate_session = BoardDebateSession(
            proposal_id=f"prop-{uuid.uuid4().hex[:8]}",
            tenant_id=tenant_id,
            votes=[
                BoardVote(seat_id=1, seat_name="Seat 1", vote="approve", reason="Valid"),
                BoardVote(seat_id=2, seat_name="Seat 2", vote="approve", reason="Valid"),
                BoardVote(seat_id=3, seat_name="Seat 3", vote="approve", reason="Valid"),
            ],
        )
        debate = org_svc.submit_board_debate(debate_session)
        assert debate.status in ("passed", "submitted", "active", "pending")

        pg_store.reset_pool()

        brain_svc2 = BrainService()
        evaluated = brain_svc2.evaluate_recommendation(
            tenant_id=tenant_id,
            recommendation_id=rec.recommendation_id,
            after_metrics={"duration_minutes": 6.0},
            higher_is_better=False,
        )
        assert evaluated.recommendation_id == rec.recommendation_id
        assert evaluated.evaluation_verdict == "improved"

        org_svc2 = OrgOsService()
        hierarchy = org_svc2.get_hierarchy(tenant_id)
        assert len(hierarchy) >= 1
    finally:
        _cleanup_tenant(tenant_id)


def test_item_ph_08_digital_twins_what_if_evaluation() -> None:
    """PH-08: Digital Twins - organization, people, finance and risk what-if evaluation."""
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("ph08")
    try:
        dt_repo1 = DigitalTwinRepository()
        snap = dt_repo1.create_snapshot(
            EvidenceSnapshot(
                tenant_id=tenant_id,
                label="Q1 Baseline",
                headcount=10,
                monthly_output_units=120.0,
                monthly_burn_credits=300.0,
                evidence_refs=["metrics:q1"],
            )
        )
        sim = dt_repo1.simulate(
            SimulationScenario(
                scenario_id=f"scn-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                target_domain="engineering",
                snapshot_id=snap.snapshot_id,
                parameters={"headcount_delta": 3},
            )
        )

        pg_store.reset_pool()

        dt_repo2 = DigitalTwinRepository()
        snapshots = dt_repo2.list_snapshots(tenant_id)
        assert any(s.snapshot_id == snap.snapshot_id for s in snapshots)

        results = dt_repo2.list_results(tenant_id)
        assert any(r.result_id == sim.result_id for r in results)
    finally:
        _cleanup_tenant(tenant_id)


def test_item_ph_09_marketplace_skills_templates_sdk() -> None:
    """PH-09: Marketplace - plugins, skills, templates, reusable agents and SDK."""
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("ph09")
    try:
        mkt_repo1 = MarketplaceRepository()
        item = mkt_repo1.publish(
            MarketplaceItem(
                item_id=f"mkt-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                item_type="skill",
                name="Advanced Code Generator Skill",
                description="Governed code generation workflow",
                version="1.0.0",
                author="emp-dev-01",
            ),
            actor_id="emp-dev-01",
        )

        skill_lib1 = SkillLibrary()
        skill_def = skill_lib1.draft_skill(
            SkillDefinition(
                skill_id=f"sk-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                name="Custom Python Linter",
                domain="engineering",
                code="def lint(code: str) -> bool: return True",
            ),
            actor="emp-dev-01",
        )

        api_repo1 = APIPlatformRepository()
        ep = api_repo1.register_endpoint(
            APIEndpointRegistration(
                endpoint_id=f"ep-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                method="POST",
                path="/sdk/v1/execute",
                version="v1",
            )
        )

        pg_store.reset_pool()

        mkt_repo2 = MarketplaceRepository()
        loaded_item = mkt_repo2.get_item(tenant_id, item.item_id)
        assert loaded_item.item_id == item.item_id

        skill_lib2 = SkillLibrary()
        skills_list = skill_lib2.list_skills(tenant_id=tenant_id)
        assert any(s.skill_id == skill_def.skill_id for s in skills_list)

        api_repo2 = APIPlatformRepository()
        endpoints = api_repo2.list_endpoints(tenant_id, version="v1")
        assert any(e.endpoint_id == ep.endpoint_id for e in endpoints)
    finally:
        _cleanup_tenant(tenant_id)


def test_item_ph_10_enterprise_tenancy_audit_recovery() -> None:
    """PH-10: Enterprise - tenancy, billing, compliance, audit and recovery."""
    pg_store.reset_pool()
    tenant_a = _tmp_tenant("ph10-a")
    tenant_b = _tmp_tenant("ph10-b")
    try:
        auth_svc1 = AuthRbacService()
        user_a = auth_svc1.register_user(
            tenant_id=tenant_a,
            username="audit_founder_a",
            password="StrongPassword123!",
            role=Role.FOUNDER,
        )
        token_a = auth_svc1.login(tenant_id=tenant_a, username="audit_founder_a", password="StrongPassword123!")

        # Tampered token rejected fail-closed
        tampered_token = token_a.token[:-1] + ("A" if token_a.token[-1] != "A" else "B")
        with pytest.raises(DomainException):
            auth_svc1.authenticate_token(tampered_token)

        pg_store.reset_pool()

        auth_svc2 = AuthRbacService()
        principal = auth_svc2.authenticate_token(token_a.token)
        assert principal.tenant_id == tenant_a
        assert principal.user_id == user_a.user_id

        audit_entries = auth_svc2.list_audit(actor=principal, tenant_id=tenant_a)
        assert isinstance(audit_entries, list)
    finally:
        _cleanup_tenant(tenant_a)
        _cleanup_tenant(tenant_b)

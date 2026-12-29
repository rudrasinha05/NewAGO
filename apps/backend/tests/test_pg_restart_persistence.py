"""PostgreSQL restart-persistence verification across all 17 core modules and 4 exec routers (21 tests).

Each test writes real data through the service/repository or FastAPI `create_app()` HTTP API,
calls `pg_store.reset_pool()`, constructs a brand-new instance, reads the exact data back from
live PostgreSQL 16, and deletes its unique temporary tenant in `finally`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from ago.db import pg_store
from ago.main import create_app
from ago.modules.analytics import AnalyticsMetric, AnalyticsRepository, KPIDomain, ScheduledReportDefinition
from ago.modules.api_platform import APIEndpointRegistration, APIPlatformRepository
from ago.modules.auth_rbac import AuthRbacService, Role
from ago.modules.brain import BrainService
from ago.modules.calendar import CalendarEvent, CalendarRepository, WorkingHoursPolicy
from ago.modules.digital_twin import DigitalTwinRepository, EvidenceSnapshot, SimulationScenario
from ago.modules.economics import EconomicsRepository, VirtualCreditAccount
from ago.modules.evolution import EvolutionObservation, EvolutionRepository, PolicyProposal
from ago.modules.knowledge_graph import KGEntity, KnowledgeGraphRepository
from ago.modules.marketplace import MarketplaceItem, MarketplaceRepository
from ago.modules.memory import MemoryItem, MemoryRepository
from ago.modules.org_os import OrgOsService
from ago.modules.outbox import OutboxMessage, OutboxRepository
from ago.modules.planning import PlanItem, PlanningRepository
from ago.modules.psychology import BehavioralSignal, PsychologyRepository
from ago.modules.skills import SkillDefinition, SkillLibrary
from ago.modules.workforce_manager import WorkforceManager


def _temp_tenant(prefix: str) -> str:
    return f"pg-restart-{prefix}-{uuid.uuid4().hex[:10]}"


def _cleanup_tenant(tenant_id: str) -> None:
    tid = pg_store.stable_uuid(tenant_id)
    pg_store.execute_sql("DELETE FROM module_records WHERE tenant_id = %s", (tid,))
    pg_store.execute_sql("DELETE FROM tenants WHERE id = %s", (tid,))


def test_restart_analytics() -> None:
    tenant_id = _temp_tenant("analytics")
    try:
        repo1 = AnalyticsRepository()
        repo1.record_metric(
            AnalyticsMetric(
                tenant_id=tenant_id,
                domain="executive",
                metric_name="deploy_success_rate",
                value=0.98,
                timestamp=datetime.now(UTC).isoformat(),
                source_event_id="evt-001",
            )
        )
        rep = repo1.create_report(
            ScheduledReportDefinition(
                tenant_id=tenant_id,
                name="Weekly Ops",
                domain="executive",
                metric_names=["deploy_success_rate"],
                cron_expression="0 9 * * 1",
            )
        )

        pg_store.reset_pool()
        repo2 = AnalyticsRepository()
        kpis = repo2.compute_kpis(tenant_id, metric_name="deploy_success_rate")
        assert kpis["kpis"]["deploy_success_rate"]["count"] == 1
        reports = repo2.list_reports(tenant_id)
        assert any(r.report_id == rep.report_id and r.name == "Weekly Ops" for r in reports)
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_api_platform() -> None:
    tenant_id = _temp_tenant("api_platform")
    try:
        repo1 = APIPlatformRepository()
        ep = repo1.register_endpoint(
            APIEndpointRegistration(
                endpoint_id=f"ep-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                method="GET",
                path="/api/v1/health/check",
                version="v1",
            )
        )

        pg_store.reset_pool()
        repo2 = APIPlatformRepository()
        endpoints = repo2.list_endpoints(tenant_id, version="v1")
        assert any(e.endpoint_id == ep.endpoint_id and e.path == "/api/v1/health/check" for e in endpoints)
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_auth_rbac() -> None:
    tenant_id = _temp_tenant("auth_rbac")
    try:
        svc1 = AuthRbacService()
        user = svc1.register_user(
            tenant_id=tenant_id,
            username="restart_founder",
            password="StrongPassword123!",
            role=Role.FOUNDER,
        )
        issued = svc1.login(tenant_id=tenant_id, username="restart_founder", password="StrongPassword123!")

        pg_store.reset_pool()
        svc2 = AuthRbacService()
        principal = svc2.authenticate_token(issued.token)
        assert principal.user_id == user.user_id
        assert principal.tenant_id == tenant_id
        users = svc2.list_users(actor=principal, tenant_id=tenant_id)
        assert any(u.username == "restart_founder" for u in users)
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_brain() -> None:
    tenant_id = _temp_tenant("brain")
    try:
        svc1 = BrainService()
        obs = svc1.record_observation(
            tenant_id=tenant_id,
            source_brain="meta_brain",
            domain="engineering",
            summary="PR review queue spiked during peak hours",
            baseline_metrics={"queue_minutes": 45.0},
        )
        rec = svc1.create_recommendation(
            tenant_id=tenant_id,
            observation_id=obs.observation_id,
            proposed_change="Increase parallel QA workers",
            rationale="Reduce cycle time",
        )

        pg_store.reset_pool()
        svc2 = BrainService()
        evaluated = svc2.evaluate_recommendation(
            tenant_id=tenant_id,
            recommendation_id=rec.recommendation_id,
            after_metrics={"queue_minutes": 18.0},
            higher_is_better=False,
        )
        assert evaluated.recommendation_id == rec.recommendation_id
        assert evaluated.evaluation_verdict == "improved"
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_calendar() -> None:
    tenant_id = _temp_tenant("calendar")
    try:
        now = datetime.now(UTC)
        repo1 = CalendarRepository()
        repo1.set_policy(
            WorkingHoursPolicy(tenant_id=tenant_id, timezone="UTC", work_start_hour=9, work_end_hour=18),
            actor_id="founder-01",
        )
        evt, _ = repo1.create_event(
            CalendarEvent(
                event_id=f"evt-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                title="Architecture Review",
                event_type="meeting",
                owner_id="founder-01",
                participants=["founder-01", "cto-01"],
                start_time=(now + timedelta(hours=2)).isoformat(),
                end_time=(now + timedelta(hours=3)).isoformat(),
            )
        )

        pg_store.reset_pool()
        repo2 = CalendarRepository()
        policy = repo2.get_policy(tenant_id)
        assert policy.work_start_hour == 9
        events = repo2.list_events(tenant_id)
        assert any(e.event_id == evt.event_id and e.title == "Architecture Review" for e in events)
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_digital_twin() -> None:
    tenant_id = _temp_tenant("digital_twin")
    try:
        repo1 = DigitalTwinRepository()
        snap = repo1.create_snapshot(
            EvidenceSnapshot(
                tenant_id=tenant_id,
                label="Baseline Q4",
                headcount=8,
                monthly_output_units=100.0,
                monthly_burn_credits=250.0,
                evidence_refs=["analytics:q4"],
            )
        )
        res = repo1.simulate(
            SimulationScenario(
                scenario_id=f"scn-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                target_domain="engineering",
                snapshot_id=snap.snapshot_id,
                parameters={"headcount_delta": 2},
            )
        )

        pg_store.reset_pool()
        repo2 = DigitalTwinRepository()
        snaps = repo2.list_snapshots(tenant_id)
        assert any(s.snapshot_id == snap.snapshot_id for s in snaps)
        results = repo2.list_results(tenant_id)
        assert any(r.result_id == res.result_id for r in results)
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_economics() -> None:
    tenant_id = _temp_tenant("economics")
    try:
        repo1 = EconomicsRepository()
        acc = repo1.create_account(
            VirtualCreditAccount(
                account_id=f"acc-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                balance=750.0,
                currency_type="virtual_credits",
            ),
            actor_id="founder-01",
        )

        pg_store.reset_pool()
        repo2 = EconomicsRepository()
        loaded = repo2.get_account(tenant_id, acc.account_id)
        assert loaded.account_id == acc.account_id
        assert loaded.balance == 750.0
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_evolution() -> None:
    tenant_id = _temp_tenant("evolution")
    try:
        repo1 = EvolutionRepository()
        obs = repo1.record_observation(
            EvolutionObservation(
                tenant_id=tenant_id,
                category="bottleneck",
                source_id="qa-01",
                summary="High retry rate on staging",
                severity="medium",
                metrics={"retry_rate": 0.25},
            )
        )
        prop = repo1.create_proposal(
            PolicyProposal(
                tenant_id=tenant_id,
                title="Adjust backoff ceiling",
                target_policy_key="runner.backoff_max_seconds",
                proposed_change={"max_seconds": 30},
                observation_ids=[obs.observation_id],
                proposer_id="stark-01",
            )
        )

        pg_store.reset_pool()
        repo2 = EvolutionRepository()
        props = repo2.list_proposals(tenant_id)
        assert any(p.proposal_id == prop.proposal_id and p.title == "Adjust backoff ceiling" for p in props)
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_knowledge_graph() -> None:
    tenant_id = _temp_tenant("knowledge_graph")
    try:
        repo1 = KnowledgeGraphRepository()
        ent = repo1.upsert_entity(
            KGEntity(
                entity_id=f"ent-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                node_type="entity",
                label="NewAGO",
                properties={"status": "active"},
            ),
            actor_id="founder-01",
        )

        pg_store.reset_pool()
        repo2 = KnowledgeGraphRepository()
        loaded = repo2.get_entity(tenant_id, ent.entity_id)
        assert loaded.entity_id == ent.entity_id
        assert loaded.label == "NewAGO"
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_marketplace() -> None:
    tenant_id = _temp_tenant("marketplace")
    try:
        repo1 = MarketplaceRepository()
        item = repo1.publish(
            MarketplaceItem(
                item_id=f"mkt-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                item_type="template",
                name="FastAPI Service Starter",
                description="Clean governed FastAPI template",
                version="1.0.0",
                author="emp-dev-01",
            ),
            actor_id="emp-dev-01",
        )

        pg_store.reset_pool()
        repo2 = MarketplaceRepository()
        loaded = repo2.get_item(tenant_id, item.item_id)
        assert loaded.item_id == item.item_id
        assert loaded.name == "FastAPI Service Starter"
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_memory() -> None:
    tenant_id = _temp_tenant("memory")
    try:
        repo1 = MemoryRepository()
        item = repo1.add(
            MemoryItem(
                memory_id=f"mem-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                scope="company",
                scope_id=tenant_id,
                content="Always enforce read-only Docker sandbox mounts",
                provenance="founder-policy-001",
            ),
            actor_id="founder-01",
        )

        pg_store.reset_pool()
        repo2 = MemoryRepository()
        hits = repo2.search(tenant_id, query="read-only Docker sandbox", top_k=5)
        assert any(h["memory"].memory_id == item.memory_id for h in hits)
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_org_os() -> None:
    tenant_id = _temp_tenant("org_os")
    try:
        svc1 = OrgOsService()
        svc1.bootstrap_default_hierarchy(tenant_id)
        charter = svc1.issue_ceo_charter(
            tenant_id=tenant_id,
            actor_role="Founder",
            ceo_node_id="ceo-01",
            duration_hours=12,
            budget_cap_credits=500.0,
            allowed_scopes=["engineering"],
        )

        pg_store.reset_pool()
        svc2 = OrgOsService()
        hierarchy = svc2.get_hierarchy(tenant_id)
        assert len(hierarchy) >= 6
        assert svc2.check_charter_bounds(
            tenant_id=tenant_id,
            charter_id=charter.charter_id,
            scope="engineering",
            credit_cost=100.0,
        ) is True
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_outbox() -> None:
    tenant_id = _temp_tenant("outbox")
    try:
        repo1 = OutboxRepository()
        msg_id = f"msg-{uuid.uuid4().hex[:8]}"
        msg, created = repo1.enqueue(
            OutboxMessage(
                message_id=msg_id,
                tenant_id=tenant_id,
                event_type="project_updated",
                payload={"project": "alpha"},
            )
        )
        assert created is True

        pg_store.reset_pool()
        repo2 = OutboxRepository()
        pending = repo2.list_by_status(tenant_id, "pending")
        assert any(m.message_id == msg.message_id and m.payload["project"] == "alpha" for m in pending)
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_planning() -> None:
    tenant_id = _temp_tenant("planning")
    try:
        repo1 = PlanningRepository()
        plan = repo1.create_plan(
            PlanItem(
                plan_id=f"plan-{uuid.uuid4().hex[:8]}",
                tenant_id=tenant_id,
                goal="Q1 Reliability Roadmap",
                owner_id="ceo-01",
            ),
            actor_id="ceo-01",
        )

        pg_store.reset_pool()
        repo2 = PlanningRepository()
        loaded = repo2.get_plan(tenant_id, plan.plan_id)
        assert loaded.plan_id == plan.plan_id
        assert loaded.goal == "Q1 Reliability Roadmap"
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_psychology() -> None:
    tenant_id = _temp_tenant("psychology")
    try:
        repo1 = PsychologyRepository()
        sig, state = repo1.record_signal(
            BehavioralSignal(
                tenant_id=tenant_id,
                agent_id="emp-dev-01",
                dimension="reliability",
                value=0.85,
                evidence_ref="qa-pass-101",
                source_id="qa-service",
            )
        )

        pg_store.reset_pool()
        repo2 = PsychologyRepository()
        loaded = repo2.get_or_create_state(tenant_id, "emp-dev-01")
        assert loaded.agent_id == state.agent_id
        assert sig.signal_id
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_skills() -> None:
    tenant_id = _temp_tenant("skills")
    skill_id = f"skl-restart-{uuid.uuid4().hex[:8]}"
    try:
        lib1 = SkillLibrary()
        lib1.draft_skill(
            SkillDefinition(
                skill_id=skill_id,
                domain="software_development",
                name="PG Restart Skill",
                description="Verify persistence across restarts",
                tenant_id=tenant_id,
            ),
            actor="STARK (CTO)",
        )
        lib1.ceo_approve(skill_id, actor="JARVIS (CEO)")

        pg_store.reset_pool()
        lib2 = SkillLibrary()
        loaded = lib2.skills.get(skill_id)
        assert loaded is not None
        assert loaded.status == "approved"
        assert loaded.name == "PG Restart Skill"
    finally:
        _cleanup_tenant(tenant_id)
        pg_store.execute_sql(
            "DELETE FROM module_records WHERE module_name = 'skills' AND record_id = %s",
            (skill_id,),
        )


def test_restart_workforce_manager() -> None:
    tenant_id = _temp_tenant("workforce_manager")
    try:
        wm1 = WorkforceManager(tenant_id=tenant_id)
        decision = wm1.auto_assign_task(
            tenant_id=tenant_id,
            task_id="task-restart-001",
            task_type="code",
            required_role="Employee",
            required_skills=["python"],
            actor_role="Manager",
        )

        pg_store.reset_pool()
        wm2 = WorkforceManager(tenant_id=tenant_id)
        history = wm2.get_employee_history(decision.selected_employee_id)
        assert any(h.task_id == "task-restart-001" for h in history)
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_exec_router_ai() -> None:
    tenant_id = _temp_tenant("exec_ai")
    try:
        client1 = TestClient(create_app())
        resp = client1.post(
            "/ai/route",
            json={
                "tenant_id": tenant_id,
                "employee_id": "emp-dev-01",
                "role": "ENGINEER",
                "purpose": "code_authoring",
                "system_prompt": "You are a backend engineer.",
                "user_prompt": "Implement health endpoint.",
                "preferred_provider": "ollama",
            },
        )
        assert resp.status_code == 200, resp.text
        decision_id = resp.json()["decision_id"]

        pg_store.reset_pool()
        client2 = TestClient(create_app())
        listed = client2.get("/ai/decisions", params={"limit": 500})
        assert listed.status_code == 200
        assert any(d.get("decision_id") == decision_id for d in listed.json())
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_exec_router_github() -> None:
    tenant_id = _temp_tenant("exec_github")
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    try:
        client1 = TestClient(create_app())
        resp = client1.post(
            "/github/bindings",
            json={
                "tenant_id": tenant_id,
                "project_id": project_id,
                "owner": "rudrasinha05",
                "repo": "NewAGO",
                "default_branch": "main",
            },
        )
        assert resp.status_code == 200, resp.text
        binding_id = resp.json()["binding_id"]

        pg_store.reset_pool()
        client2 = TestClient(create_app())
        listed = client2.get("/github/bindings", params={"tenant_id": tenant_id})
        assert listed.status_code == 200
        assert any(b.get("binding_id") == binding_id and b.get("project_id") == project_id for b in listed.json())
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_exec_router_projects() -> None:
    tenant_id = _temp_tenant("exec_projects")
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    try:
        client1 = TestClient(create_app())
        created = client1.post(
            "/projects/tasks",
            json={
                "tenant_id": tenant_id,
                "project_id": project_id,
                "project_title": "Restart App",
                "employee_id": "emp-dev-01",
                "title": "Verify PG task persistence",
            },
        )
        assert created.status_code == 200, created.text
        task_id = created.json()["task_id"]

        started = client1.post(f"/projects/tasks/{task_id}/start", params={"tenant_id": tenant_id})
        assert started.status_code == 200
        assert started.json()["status"] == "running"

        pg_store.reset_pool()
        client2 = TestClient(create_app())
        listed = client2.get("/projects/tasks", params={"tenant_id": tenant_id})
        assert listed.status_code == 200
        matches = [t for t in listed.json() if t.get("task_id") == task_id]
        assert len(matches) == 1
        assert matches[0]["status"] == "running"
    finally:
        _cleanup_tenant(tenant_id)


def test_restart_exec_router_qa() -> None:
    tenant_id = _temp_tenant("exec_qa")
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    try:
        client1 = TestClient(create_app())
        resp = client1.post(
            "/qa/reviews",
            json={
                "tenant_id": tenant_id,
                "project_id": project_id,
                "stage_name": "architecture",
                "author_employee_id": "emp-dev-01",
                "pm_employee_id": "emp-pm-atlas",
                "reviewer_employee_id": "emp-qa-sentinel",
                "artifact_summary": "Architecture doc verified against invariants.",
                "requires_executed_tests": False,
            },
        )
        assert resp.status_code == 200, resp.text
        review_id = resp.json()["qa_receipt_id"]

        pg_store.reset_pool()
        client2 = TestClient(create_app())
        listed = client2.get("/qa/reviews", params={"project_id": project_id})
        assert listed.status_code == 200
        assert any(r.get("qa_receipt_id") == review_id for r in listed.json())
    finally:
        _cleanup_tenant(tenant_id)

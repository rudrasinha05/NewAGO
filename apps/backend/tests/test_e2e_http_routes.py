"""End-to-end FastAPI TestClient HTTP tests across ALL 17 routers_core and 4 routers_exec + health probes.

Verifies both happy paths and fail-closed security/governance guards:
- Cross-tenant denial (403)
- Constitution > DNA refusal (403)
- Founder Assistant isolation (non-Founder blocked)
- Zero-test / timeout QA never passes; author == reviewer rejected (403)
- GitHub exact-parent (409), no-force (403), default-branch (403), UNKNOWN_OUTCOME no-blind-retry (409)
- Virtual credits strictly is_real_money=False & fail-closed on insufficient balance
- 127 built-in skills across 21 domains
"""

from __future__ import annotations

import hashlib
import hmac
import time
import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from ago.github.models import PendingWriteOperation, PendingWriteState
from ago.main import app
from ago.qa.models import (
    QAVerdict,
    SandboxExecutionReceipt,
    SandboxFailureCategory,
    SandboxSecurityProfile,
)
from ago.routers_exec import github as github_router
from ago.routers_exec import qa as qa_router

client = TestClient(app)


def _uid(prefix: str = "id") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def test_health_and_mounted_routers() -> None:
    live = client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    assert live.json()["auto_migrate"] is False

    ready = client.get("/health/ready")
    assert ready.status_code == 200
    ready_data = ready.json()
    assert ready_data["ready"] is True
    assert ready_data["migrations"]["checksums_valid"] is True

    reports = {r["package"]: r for r in app.state.router_mount_reports}
    assert reports["ago.routers_core"]["mounted_routers"] == 17
    assert reports["ago.routers_core"]["errors"] == []
    assert reports["ago.routers_exec"]["mounted_routers"] == 4
    assert reports["ago.routers_exec"]["errors"] == []

    summary = client.get("/api/v1/architecture/summary")
    assert summary.status_code == 200
    assert len(summary.json()["constitutional_laws"]) >= 7


def test_router_core_01_auth_rbac() -> None:
    status = client.get("/auth/status")
    assert status.status_code == 200
    assert status.json()["roles_count"] >= 9

    matrix = client.get("/auth/matrix")
    assert matrix.status_code == 200
    assert "Founder" in matrix.json()

    tenant_a = _uid("tenA")
    tenant_b = _uid("tenB")
    username = _uid("founder")
    password = "StrongTestPassword!123"

    reg = client.post(
        "/auth/register",
        json={"tenant_id": tenant_a, "username": username, "password": password, "role": "Founder"},
    )
    assert reg.status_code == 200
    principal = reg.json()["user"]
    assert principal["tenant_id"] == tenant_a

    login = client.post(
        "/auth/login",
        json={"tenant_id": tenant_a, "username": username, "password": password},
    )
    assert login.status_code == 200
    login_data = login.json()
    token = login_data.get("access_token") or login_data.get("token")
    session_id = (
        login_data.get("session_id")
        or (login_data.get("session") or {}).get("session_id")
    )
    assert token

    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/auth/sessions/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["principal"]["username"] == username

    # Missing bearer token -> 401
    unauth = client.get("/auth/sessions/me")
    assert unauth.status_code == 401

    # Same-tenant allowed
    same_ten = client.post(
        "/auth/check-tenant",
        json={"principal": principal, "resource_tenant_id": tenant_a, "action": "read"},
    )
    assert same_ten.status_code == 200
    assert same_ten.json()["allowed"] is True

    # Cross-tenant fail-closed denial -> 403
    cross_ten = client.post(
        "/auth/check-tenant",
        json={"principal": principal, "resource_tenant_id": tenant_b, "action": "read"},
    )
    assert cross_ten.status_code == 403

    # Users & audit with valid token
    users = client.get(f"/auth/users?tenant_id={tenant_a}", headers=headers)
    assert users.status_code == 200
    audit = client.get(f"/auth/audit?tenant_id={tenant_a}", headers=headers)
    assert audit.status_code == 200

    # Permission check
    perm = client.post(
        "/auth/check-permission",
        json={"principal": principal, "required_permission": "org:manage"},
    )
    assert perm.status_code == 200
    assert "allowed" in perm.json()

    if session_id:
        rev = client.post(
            f"/auth/sessions/{session_id}/revoke",
            json={"reason": "e2e_logout"},
            headers=headers,
        )
        assert rev.status_code == 200


def test_router_core_02_org_os() -> None:
    tenant = _uid("org")
    boot = client.post(f"/org-os/bootstrap?tenant_id={tenant}")
    assert boot.status_code == 200
    nodes = boot.json()["nodes"]
    assert len(nodes) >= 5

    hier = client.get(f"/org-os/hierarchy?tenant_id={tenant}")
    assert hier.status_code == 200
    assert len(hier.json()["nodes"]) >= 5

    node_id = _uid("emp")
    upsert = client.post(
        "/org-os/nodes?actor_role=Founder",
        json={"id": node_id, "name": "Test Engineer", "role": "Employee", "tenant_id": tenant},
    )
    assert upsert.status_code == 200

    # ORG-016 designation proposal & Founder approval
    prop = client.post(
        "/org-os/designations/propose",
        json={
            "tenant_id": tenant,
            "target_node_id": node_id,
            "proposed_designation": "Staff Engineer",
            "proposed_by": "manager-1",
            "justification": "Delivered core modules",
        },
    )
    assert prop.status_code == 200
    prop_id = prop.json()["proposal"]["proposal_id"]

    # Non-Founder cannot approve designation (fail-closed)
    deny_non_founder = client.post(
        f"/org-os/designations/{prop_id}/decide",
        json={"tenant_id": tenant, "actor_role": "Manager", "decision": "approve", "reason": "Unauthorized"},
    )
    assert deny_non_founder.status_code in (400, 403, 422)

    approve = client.post(
        f"/org-os/designations/{prop_id}/decide",
        json={"tenant_id": tenant, "actor_role": "Founder", "decision": "approve", "reason": "Approved"},
    )
    assert approve.status_code == 200
    assert client.get(f"/org-os/designations?tenant_id={tenant}").status_code == 200

    # Board debate
    debate_id = _uid("deb")
    debate = client.post(
        "/org-os/board-debate",
        json={
            "proposal_id": debate_id,
            "tenant_id": tenant,
            "summary": "Launch v2",
            "votes": [
                {"seat_id": 1, "seat_name": "CEO", "vote": "approve", "reason": "Aligned"},
                {"seat_id": 2, "seat_name": "CTO", "vote": "approve", "reason": "Feasible"},
            ],
            "ceo_approved": True,
            "cto_approved": True,
        },
    )
    assert debate.status_code == 200
    assert client.get(f"/org-os/board-debate?tenant_id={tenant}").status_code == 200

    # CEO charter issue, check, revoke
    charter = client.post(
        "/org-os/charters",
        json={
            "tenant_id": tenant,
            "actor_role": "Founder",
            "ceo_node_id": "ceo-01",
            "duration_hours": 24,
            "budget_cap_credits": 500.0,
            "allowed_scopes": ["ops"],
        },
    )
    assert charter.status_code == 200
    charter_id = charter.json()["charter"]["charter_id"]
    chk = client.get(f"/org-os/charters/{charter_id}/check?scope=ops&credit_cost=10&tenant_id={tenant}")
    assert chk.status_code == 200
    assert chk.json()["allowed"] is True
    rev = client.post(
        f"/org-os/charters/{charter_id}/revoke",
        json={"tenant_id": tenant, "actor_role": "Founder", "reason": "End of sprint"},
    )
    assert rev.status_code == 200
    assert client.get(f"/org-os/charters?tenant_id={tenant}").status_code == 200

    # Private manager reporting channel separate from company chat
    rep = client.post(
        "/org-os/private-reports",
        json={
            "tenant_id": tenant,
            "sender_id": "mgr-1",
            "sender_role": "Manager",
            "recipient_id": "founder-1",
            "recipient_role": "Founder",
            "subject": "Status",
            "body": "Confidential report",
            "is_company_chat": False,
        },
    )
    assert rep.status_code == 200
    blocked_chat = client.post(
        "/org-os/private-reports",
        json={
            "tenant_id": tenant,
            "sender_id": "mgr-1",
            "sender_role": "Manager",
            "recipient_id": "founder-1",
            "recipient_role": "Founder",
            "subject": "Leak",
            "body": "Should fail in company chat",
            "is_company_chat": True,
        },
    )
    assert blocked_chat.status_code in (400, 403, 422)
    assert client.get(f"/org-os/private-reports?reader_id=founder-1&reader_role=Founder&tenant_id={tenant}").status_code == 200
    assert client.get(f"/org-os/audit?tenant_id={tenant}").status_code == 200


def test_router_core_03_brain_constitution_precedence() -> None:
    tenant = _uid("brn")
    laws = client.get("/brain/constitution/laws")
    assert laws.status_code == 200
    assert len(laws.json()["laws"]) >= 7

    prec = client.post(
        "/brain/precedence",
        json={"rule_id": "LAW-01", "description": "Constitution overrides DNA"},
    )
    assert prec.status_code == 200
    assert prec.json()["constitution_precedence"] is True

    # Valid DNA policy check
    ok_enf = client.post(
        "/brain/precedence/enforce",
        json={"policies": {"coding_style": "ruff"}, "law_ids_targeted": []},
    )
    assert ok_enf.status_code == 200

    # Constitution > DNA refusal (attempting to bypass constitution / override immutable law)
    law_id = laws.json()["laws"][0]["law_id"]
    bad_enf = client.post(
        "/brain/precedence/enforce",
        json={"policies": {"override_constitution": True}, "law_ids_targeted": [law_id]},
    )
    assert bad_enf.status_code == 403

    # DNA inheritance chain
    org_dna = client.post(
        "/brain/dna",
        json={
            "tenant_id": tenant,
            "scope": "organization",
            "scope_id": tenant,
            "policies": {"max_retries": 3},
            "guidelines": ["Be verifiable"],
        },
    )
    assert org_dna.status_code == 200
    org_dna_id = org_dna.json()["dna"]["dna_id"]

    eff = client.get(f"/brain/dna/{org_dna_id}/effective?tenant_id={tenant}")
    assert eff.status_code == 200
    assert client.get(f"/brain/dna?tenant_id={tenant}").status_code == 200

    # Observation -> Recommendation -> Evaluation loop
    obs = client.post(
        "/brain/observations",
        json={
            "tenant_id": tenant,
            "source_brain": "company_brain",
            "domain": "qa",
            "summary": "High retry count",
            "baseline_metrics": {"pass_rate": 0.70},
        },
    )
    assert obs.status_code == 200
    obs_id = obs.json()["observation"]["observation_id"]

    rec = client.post(
        "/brain/recommendations",
        json={
            "tenant_id": tenant,
            "observation_id": obs_id,
            "proposed_change": "Add pre-flight lint check",
            "rationale": "Catches syntax errors early",
        },
    )
    assert rec.status_code == 200
    rec_id = rec.json()["recommendation"]["recommendation_id"]

    ev = client.post(
        f"/brain/recommendations/{rec_id}/evaluate?tenant_id={tenant}",
        json={"tenant_id": tenant, "after_metrics": {"pass_rate": 0.92}, "higher_is_better": True},
    )
    assert ev.status_code == 200
    assert client.get(f"/brain/observations?tenant_id={tenant}").status_code == 200
    assert client.get(f"/brain/recommendations?tenant_id={tenant}").status_code == 200
    assert client.get(f"/brain/audit?tenant_id={tenant}").status_code == 200


def test_router_core_04_skills_127_and_21_domains() -> None:
    summary = client.get("/skills/summary")
    assert summary.status_code == 200
    data = summary.json()
    assert data["builtin_skill_count"] == 127
    assert data["domain_count"] == 21
    assert data["total_skills"] >= 127

    listed = client.get("/skills?domain=software_development")
    assert listed.status_code == 200
    assert len(listed.json()["skills"]) >= 7

    skill_id = _uid("skl")
    draft = client.post(
        "/skills/draft",
        json={
            "skill_id": skill_id,
            "domain": "software_development",
            "name": "E2E Verification Skill",
            "description": "Verifies FastAPI routes end-to-end",
            "tenant_id": "default",
        },
    )
    assert draft.status_code == 200

    assert client.post(f"/skills/{skill_id}/approve").status_code == 200
    assert client.post(f"/skills/{skill_id}/qa", json={"passed": True, "actor": "QA-1"}).status_code == 200
    assert client.post(f"/skills/{skill_id}/retire").status_code == 200
    assert client.post(f"/skills/{skill_id}/restore?actor_role=Founder").status_code == 200

    match = client.post("/skills/match", json={"query": "python backend testing", "domain": "software_development"})
    assert match.status_code == 200

    gap = client.post(
        "/skills/gaps",
        json={"domain": "software_development", "query": "quantum compiler", "reason": "No match"},
    )
    assert gap.status_code == 200
    assert client.get("/skills/gaps").status_code == 200
    assert client.get("/skills/audit").status_code == 200


def test_router_core_05_workforce_manager_and_fa_isolation() -> None:
    emps = client.get("/workforce/employees")
    assert emps.status_code == 200
    assert client.get("/workforce/models").status_code == 200

    emp_id = _uid("wkf")
    add = client.post(
        "/workforce/employees",
        json={
            "employee_id": emp_id,
            "name": "E2E Dev",
            "role": "Employee",
            "assigned_model": "cloud-balanced",
            "skills": ["python", "fastapi"],
            "tenant_id": "default",
        },
    )
    assert add.status_code == 200

    routed = client.post(
        "/workforce/route-model",
        json={"task_type": "code_generation", "monthly_budget_remaining": 500.0},
    )
    assert routed.status_code == 200

    score = client.post("/workforce/score", json={"required_skills": ["python"]})
    assert score.status_code == 200

    assign = client.post(
        "/workforce/assign",
        json={"employee_id": emp_id, "task_id": _uid("tsk"), "actor_role": "Manager"},
    )
    assert assign.status_code == 200

    auto_assign = client.post(
        "/workforce/assign/auto",
        json={"task_id": _uid("atsk"), "task_type": "code_generation", "required_skills": ["python"]},
    )
    assert auto_assign.status_code == 200

    outcome = client.post(
        "/workforce/outcomes",
        json={"employee_id": emp_id, "task_id": "t-1", "qa_passed": True, "credits_spent": 2.5},
    )
    assert outcome.status_code == 200
    assert client.get(f"/workforce/employees/{emp_id}/history").status_code == 200

    # Founder Assistant isolation: Manager blocked, Founder allowed
    fa_blocked = client.patch(
        "/workforce/founder-assistant",
        json={"actor_role": "Manager", "name": "Hijacked"},
    )
    assert fa_blocked.status_code in (400, 403, 422)

    fa_ok = client.patch(
        "/workforce/founder-assistant",
        json={"actor_role": "Founder", "name": "FRIDAY"},
    )
    assert fa_ok.status_code == 200


def test_router_core_06_planning() -> None:
    tenant = _uid("pln")
    plan_id = _uid("plan")
    p = client.post(
        "/planning/items",
        json={"tenant_id": tenant, "plan_id": plan_id, "goal": "Ship v1", "owner_id": "founder-1"},
    )
    assert p.status_code == 200
    assert client.get(f"/planning/items?tenant_id={tenant}").status_code == 200
    assert client.get(f"/planning/items/{plan_id}?tenant_id={tenant}").status_code == 200

    t1 = client.post(
        "/planning/tasks",
        json={"tenant_id": tenant, "task_id": "t1", "plan_id": plan_id, "title": "Design", "actor_id": "pm-1"},
    )
    assert t1.status_code == 200
    t2 = client.post(
        "/planning/tasks",
        json={
            "tenant_id": tenant,
            "task_id": "t2",
            "plan_id": plan_id,
            "title": "Build",
            "depends_on": ["t1"],
            "actor_id": "pm-1",
        },
    )
    assert t2.status_code == 200

    dag = client.get(f"/planning/items/{plan_id}/dag?tenant_id={tenant}")
    assert dag.status_code == 200

    replan = client.post(
        "/planning/replan",
        json={
            "tenant_id": tenant,
            "plan_id": plan_id,
            "actor_id": "pm-1",
            "available_budget_credits": 200.0,
            "reason": "Scope adjustment",
        },
    )
    assert replan.status_code == 200

    fb = client.post(
        "/planning/qa-feedback",
        json={
            "tenant_id": tenant,
            "plan_id": plan_id,
            "reporter_id": "qa-1",
            "score": 0.95,
            "verdict": "pass",
            "summary": "Solid plan",
        },
    )
    assert fb.status_code == 200
    assert client.get(f"/planning/audit?tenant_id={tenant}").status_code == 200


def test_router_core_07_economics_virtual_credits_not_real_money() -> None:
    tenant = _uid("econ")
    src = client.post(
        "/economics/accounts",
        json={"tenant_id": tenant, "account_id": "treasury", "balance": 100.0, "owner_id": "founder-1"},
    )
    assert src.status_code == 200
    assert src.json()["is_real_money"] is False

    dst = client.post(
        "/economics/accounts",
        json={"tenant_id": tenant, "account_id": "eng", "balance": 0.0, "owner_id": "mgr-1"},
    )
    assert dst.status_code == 200
    assert dst.json()["is_real_money"] is False

    assert client.get(f"/economics/accounts?tenant_id={tenant}").status_code == 200
    assert client.get(f"/economics/account/treasury?tenant_id={tenant}").status_code == 200
    assert client.get(f"/economics/account/treasury/check?required=50&tenant_id={tenant}").status_code == 200

    xfer = client.post(
        "/economics/ledger/transfer",
        json={
            "tenant_id": tenant,
            "debit_account_id": "treasury",
            "credit_account_id": "eng",
            "amount": 40.0,
            "reason": "Sprint allocation",
            "actor_id": "founder-1",
        },
    )
    assert xfer.status_code == 200
    assert client.get(f"/economics/ledger?tenant_id={tenant}").status_code == 200

    # Fail-closed insufficient balance
    overdraft = client.post(
        "/economics/ledger/transfer",
        json={
            "tenant_id": tenant,
            "debit_account_id": "treasury",
            "credit_account_id": "eng",
            "amount": 9999.0,
            "reason": "Overdraft attempt",
            "actor_id": "mgr-1",
        },
    )
    assert overdraft.status_code in (400, 403, 422)

    fin = client.post(
        "/economics/financials",
        json={
            "tenant_id": tenant,
            "record_type": "invoice",
            "amount": 1200.0,
            "counterparty": "Acme Corp",
            "source_document_ref": "INV-001",
            "actor_id": "finance-1",
        },
    )
    assert fin.status_code == 200
    rec_id = fin.json()["record_id"]
    ver = client.post(
        f"/economics/financials/{rec_id}/verify",
        json={"tenant_id": tenant, "verifier_id": "cfo-1"},
    )
    assert ver.status_code == 200
    assert client.get(f"/economics/financials?tenant_id={tenant}").status_code == 200
    summary = client.get(f"/economics/summary?tenant_id={tenant}")
    assert summary.status_code == 200
    assert summary.json().get("virtual_credits_are_real_money", False) is False


def test_router_core_08_marketplace() -> None:
    tenant = _uid("mkt")
    item_id = _uid("item")
    pub = client.post(
        "/marketplace/items",
        json={
            "tenant_id": tenant,
            "item_id": item_id,
            "name": "Reusable Auth Template",
            "item_type": "template",
            "author": "eng-1",
        },
    )
    assert pub.status_code == 200
    assert client.get(f"/marketplace/items?tenant_id={tenant}").status_code == 200
    assert client.get(f"/marketplace/items/{item_id}?tenant_id={tenant}").status_code == 200

    req = client.post(
        "/marketplace/reuse-requests",
        json={
            "tenant_id": tenant,
            "item_id": item_id,
            "requesting_department": "sales",
            "requester_id": "sales-1",
            "justification": "Internal portal",
        },
    )
    assert req.status_code == 200
    req_id = req.json()["request_id"]

    dec = client.post(
        f"/marketplace/reuse-requests/{req_id}/decide",
        json={"tenant_id": tenant, "reviewer_id": "founder-1", "approve": True, "note": "Approved"},
    )
    assert dec.status_code == 200

    cons = client.post(
        f"/marketplace/items/{item_id}/consume",
        json={"tenant_id": tenant, "consumer_id": "sales-1", "consumer_department": "sales"},
    )
    assert cons.status_code == 200

    dep = client.post(
        f"/marketplace/items/{item_id}/deprecate",
        json={"tenant_id": tenant, "actor_id": "founder-1", "reason": "Replaced by v2"},
    )
    assert dep.status_code == 200
    assert client.get(f"/marketplace/analytics?tenant_id={tenant}").status_code == 200


def test_router_core_09_evolution() -> None:
    tenant = _uid("evo")
    assert client.get(f"/evolution/status?tenant_id={tenant}").status_code == 200

    obs = client.post(
        "/evolution/observations",
        json={"tenant_id": tenant, "category": "bottleneck", "source_id": "mon-1", "summary": "Slow CI"},
    )
    assert obs.status_code == 200

    prop = client.post(
        "/evolution/proposals",
        json={
            "tenant_id": tenant,
            "title": "Cache pip wheels",
            "target_policy_key": "ci.cache_enabled",
            "proposed_change": {"cache_enabled": True},
            "proposer_id": "meta-brain",
        },
    )
    assert prop.status_code == 200
    prop_id = prop.json()["proposal_id"]
    assert client.get(f"/evolution/proposals?tenant_id={tenant}").status_code == 200

    exp = client.post(
        f"/evolution/proposals/{prop_id}/experiments",
        json={
            "tenant_id": tenant,
            "metric_name": "ci_seconds",
            "baseline_value": 120.0,
            "candidate_value": 45.0,
            "sample_size": 10,
            "higher_is_better": False,
        },
    )
    assert exp.status_code == 200

    rev = client.post(
        f"/evolution/proposals/{prop_id}/review",
        json={"tenant_id": tenant, "reviewer_id": "founder-1", "decision": "approve", "note": "Good speedup"},
    )
    assert rev.status_code == 200


def test_router_core_10_digital_twin() -> None:
    tenant = _uid("twin")
    snap = client.post(
        "/digital-twin/snapshots",
        json={"tenant_id": tenant, "label": "Baseline Q4", "metrics": {"velocity": 10.0}},
    )
    assert snap.status_code == 200
    assert client.get(f"/digital-twin/snapshots?tenant_id={tenant}").status_code == 200

    sim = client.post(
        "/digital-twin/simulate",
        json={"tenant_id": tenant, "scenario_id": _uid("scn"), "target_domain": "engineering"},
    )
    assert sim.status_code == 200
    result_id = sim.json()["simulation"]["result_id"]
    assert client.get(f"/digital-twin/results?tenant_id={tenant}").status_code == 200

    auth = client.post(
        f"/digital-twin/results/{result_id}/authorize",
        json={"tenant_id": tenant, "human_actor_id": "founder-1", "approve": True},
    )
    assert auth.status_code == 200


def test_router_core_11_calendar() -> None:
    tenant = _uid("cal")
    pol = client.post("/calendar/policy", json={"tenant_id": tenant})
    assert pol.status_code == 200
    assert client.get(f"/calendar/policy?tenant_id={tenant}").status_code == 200

    start = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    end = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    ev_payload = {
        "tenant_id": tenant,
        "event_id": _uid("ev"),
        "title": "Architecture Sync",
        "start_time": start,
        "end_time": end,
    }
    ev = client.post("/calendar/events", json=ev_payload)
    assert ev.status_code == 200
    assert client.get(f"/calendar/events?tenant_id={tenant}").status_code == 200
    assert client.post("/calendar/conflicts/check", json=ev_payload).status_code == 200


def test_router_core_12_knowledge_graph() -> None:
    tenant = _uid("kg")
    n1, n2 = f"n1-{tenant}", f"n2-{tenant}"
    e1 = client.post("/knowledge-graph/entities", json={"tenant_id": tenant, "entity_id": n1, "label": "Founder"})
    e2 = client.post("/knowledge-graph/entities", json={"tenant_id": tenant, "entity_id": n2, "label": "CEO"})
    assert e1.status_code == 200
    assert e2.status_code == 200
    assert client.get(f"/knowledge-graph/entities?tenant_id={tenant}").status_code == 200
    assert client.get(f"/knowledge-graph/entities/{n1}?tenant_id={tenant}").status_code == 200
    assert client.get(f"/knowledge-graph/entities/{n1}/versions?tenant_id={tenant}").status_code == 200

    edge = client.post(
        "/knowledge-graph/edges",
        json={"tenant_id": tenant, "source_id": n1, "target_id": n2, "edge_type": "depends_on"},
    )
    assert edge.status_code == 200

    path = client.get(f"/knowledge-graph/path?start_id={n1}&end_id={n2}&tenant_id={tenant}")
    assert path.status_code == 200
    assert path.json()["found"] is True


def test_router_core_13_memory() -> None:
    tenant = _uid("mem")
    m1 = client.post(
        "/memory/items",
        json={"tenant_id": tenant, "memory_id": "m1", "content": "FastAPI constitution rule verification"},
    )
    m2 = client.post(
        "/memory/items",
        json={"tenant_id": tenant, "memory_id": "m2", "content": "PostgreSQL checksum guard"},
    )
    assert m1.status_code == 200
    assert m2.status_code == 200

    srch = client.get(f"/memory/search?q=constitution&tenant_id={tenant}")
    assert srch.status_code == 200
    assert len(srch.json()) >= 1

    cons = client.post(
        "/memory/consolidate",
        json={
            "tenant_id": tenant,
            "scope": "company",
            "scope_id": tenant,
            "memory_ids": ["m1", "m2"],
        },
    )
    assert cons.status_code == 200

    corr = client.post(
        "/memory/items/m1/correct",
        json={
            "tenant_id": tenant,
            "new_content": "Updated constitution rule verification",
            "new_provenance": "audit-2026",
        },
    )
    assert corr.status_code == 200

    forget = client.delete(f"/memory/items/m2?tenant_id={tenant}")
    assert forget.status_code == 200
    assert forget.json()["deleted"] is True


def test_router_core_14_psychology() -> None:
    tenant = _uid("psy")
    agent_id = _uid("agt")
    assert client.get(f"/psychology/agent/{agent_id}?tenant_id={tenant}").status_code == 200

    sig = client.post(
        "/psychology/signals",
        json={
            "tenant_id": tenant,
            "agent_id": agent_id,
            "dimension": "reliability",
            "value": 0.85,
            "evidence_ref": "qa-run-1",
            "source_id": "qa-1",
        },
    )
    assert sig.status_code == 200
    assert client.get(f"/psychology/drift?tenant_id={tenant}&agent_id={agent_id}").status_code == 200

    gate = client.post(
        "/psychology/gates",
        json={
            "tenant_id": tenant,
            "agent_id": agent_id,
            "action_type": "promotion",
            "proposed_detail": "Promote to lead",
        },
    )
    assert gate.status_code == 200
    gate_id = gate.json()["gate_id"]
    assert client.get(f"/psychology/gates?tenant_id={tenant}").status_code == 200

    # Non-human decision rejected (fail-closed)
    non_human = client.post(
        f"/psychology/gates/{gate_id}/decide",
        json={"tenant_id": tenant, "reviewer_id": "bot-1", "approve": True, "is_human": False},
    )
    assert non_human.status_code in (400, 403, 422)

    human = client.post(
        f"/psychology/gates/{gate_id}/decide",
        json={"tenant_id": tenant, "reviewer_id": "founder-1", "approve": False, "is_human": True, "note": "Need more runs"},
    )
    assert human.status_code == 200

    appeal = client.post(
        f"/psychology/gates/{gate_id}/appeal",
        json={"tenant_id": tenant, "appeal_reason": "New QA evidence attached"},
    )
    assert appeal.status_code == 200


def test_router_core_15_analytics() -> None:
    tenant = _uid("anl")
    now = datetime.now(UTC).isoformat()
    for val in (10.0, 11.0, 10.5, 50.0):
        r = client.post(
            "/analytics/metrics",
            json={"tenant_id": tenant, "metric_name": "latency_ms", "value": val, "timestamp": now},
        )
        assert r.status_code == 200

    kpis = client.get(f"/analytics/kpis?tenant_id={tenant}&metric_name=latency_ms")
    assert kpis.status_code == 200
    anom = client.get(f"/analytics/anomalies?tenant_id={tenant}&metric_name=latency_ms&z_threshold=1.5")
    assert anom.status_code == 200

    rep = client.post(
        "/analytics/reports",
        json={
            "tenant_id": tenant,
            "name": "Weekly Ops",
            "domain": "qa",
            "metric_names": ["latency_ms"],
            "cron_expression": "0 9 * * 1",
        },
    )
    assert rep.status_code == 200
    assert client.get(f"/analytics/reports?tenant_id={tenant}").status_code == 200


def test_router_core_16_outbox() -> None:
    tenant = _uid("obx")
    msg_id = _uid("msg")
    enq1 = client.post(
        "/outbox/messages",
        json={"tenant_id": tenant, "message_id": msg_id, "event_type": "task.completed", "idempotency_key": f"ik-{msg_id}"},
    )
    assert enq1.status_code == 200
    assert enq1.json()["created"] is True

    # Idempotent replay
    enq2 = client.post(
        "/outbox/messages",
        json={"tenant_id": tenant, "message_id": _uid("msg2"), "event_type": "task.completed", "idempotency_key": f"ik-{msg_id}"},
    )
    assert enq2.status_code == 200
    assert enq2.json()["idempotent_replay"] is True

    assert client.get(f"/outbox/pending?tenant_id={tenant}").status_code == 200
    assert client.post(f"/outbox/messages/{msg_id}/fail", json={"tenant_id": tenant, "error": "timeout"}).status_code == 200
    assert client.post(f"/outbox/messages/{msg_id}/delivered", json={"tenant_id": tenant}).status_code == 200
    assert client.get(f"/outbox/dlq?tenant_id={tenant}").status_code == 200
    assert client.get(f"/outbox/backlog?tenant_id={tenant}").status_code == 200


def test_router_core_17_api_platform() -> None:
    tenant = _uid("api")
    ep = client.post(
        "/api-platform/endpoints",
        json={"tenant_id": tenant, "endpoint_id": _uid("ep"), "path": "/v1/demo", "method": "GET"},
    )
    assert ep.status_code == 200
    assert client.get(f"/api-platform/endpoints?tenant_id={tenant}").status_code == 200

    key = client.post(
        "/api-platform/keys",
        json={"tenant_id": tenant, "name": "ci-key", "scopes": ["read"]},
    )
    assert key.status_code == 200
    key_id = key.json()["key_id"]
    rev = client.post(f"/api-platform/keys/{key_id}/revoke", json={"tenant_id": tenant})
    assert rev.status_code == 200

    wh = client.post(
        "/api-platform/webhooks",
        json={"tenant_id": tenant, "target_url": "https://example.com/hook", "event_types": ["build.done"]},
    )
    assert wh.status_code == 200
    wh_id = wh.json()["webhook_id"]
    secret = wh.json()["signing_secret"]

    disp = client.post(
        f"/api-platform/webhooks/{wh_id}/dispatch",
        json={"tenant_id": tenant, "event_type": "build.done", "body": '{"ok":true}'},
    )
    assert disp.status_code == 200

    ts = int(time.time())
    body = '{"ok":true}'
    sig = hmac.new(secret.encode(), f"{ts}.{body}".encode(), hashlib.sha256).hexdigest()
    good_ver = client.post(
        "/api-platform/webhooks/verify",
        json={"secret": secret, "timestamp": ts, "body": body, "signature": sig},
    )
    assert good_ver.status_code == 200
    assert good_ver.json()["valid"] is True

    bad_ver = client.post(
        "/api-platform/webhooks/verify",
        json={"secret": secret, "timestamp": ts - 1000, "body": body, "signature": sig},
    )
    assert bad_ver.status_code == 200
    assert bad_ver.json()["valid"] is False

    rl = client.get(f"/api-platform/rate-limit/check?bucket_key={tenant}:default&capacity=10&refill_per_second=1.0")
    assert rl.status_code == 200
    assert rl.json()["allowed"] is True


def test_router_exec_01_ai() -> None:
    providers = client.get("/ai/providers")
    assert providers.status_code == 200
    assert isinstance(providers.json(), list)

    assert client.get("/ai/receipts").status_code == 200
    assert client.get("/ai/decisions").status_code == 200

    # Valid code candidate passes static validator
    ok_val = client.post(
        "/ai/validate-candidate",
        json={
            "bundle": {
                "summary": "Clean helper",
                "files": [
                    {"path": "src/helper.py", "content": "def add(a: int, b: int) -> int:\n    return a + b\n", "kind": "source"},
                    {"path": "tests/test_helper.py", "content": "from src.helper import add\n\ndef test_add():\n    assert add(1, 2) == 3\n", "kind": "test"},
                    {"path": "docs/helper.md", "content": "# Helper\n\nAdds two integers.\n", "kind": "doc"},
                ],
            }
        },
    )
    assert ok_val.status_code == 200
    assert ok_val.json()["valid"] is True

    # Secret / traversal candidate fails closed
    bad_val = client.post(
        "/ai/validate-candidate",
        json={
            "bundle": {
                "summary": "Unsafe bundle",
                "files": [{"path": "src/../../etc/passwd", "content": "token = 'ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'"}],
            }
        },
    )
    assert bad_val.status_code == 200
    assert bad_val.json()["valid"] is False


def test_router_exec_02_qa_guards() -> None:
    assert client.get("/qa/sandbox/status").status_code == 200
    assert client.get("/qa/sandbox/runs").status_code == 200
    assert client.get("/qa/reviews").status_code == 200
    assert client.get("/qa/acceptances").status_code == 200
    assert client.get("/qa/repairs").status_code == 200

    # Independence guard: author == reviewer -> 403
    same_author = client.post(
        "/qa/reviews",
        json={
            "project_id": "proj-qa",
            "stage_name": "implementation",
            "author_employee_id": "emp-1",
            "pm_employee_id": "pm-1",
            "reviewer_employee_id": "emp-1",
            "artifact_summary": "Self review attempt",
            "requires_executed_tests": False,
        },
    )
    assert same_author.status_code == 403

    # Zero-test / timeout sandbox receipt MUST never pass QA review
    zero_receipt = SandboxExecutionReceipt(
        run_id=_uid("sb-zero"),
        tenant_id="default-tenant",
        project_id="proj-qa",
        stage_name="implementation",
        passed=False,
        verdict=QAVerdict.FAIL,
        exit_code=0,
        timed_out=False,
        tests_ran=0,
        failure_category=SandboxFailureCategory.ZERO_TESTS,
        security_profile=SandboxSecurityProfile(),
        source_digest="0" * 64,
        test_digest="0" * 64,
        bundle_digest="0" * 64,
        stdout_redacted="",
        stderr_redacted="",
        duration_seconds=0.1,
    )
    qa_router._sandbox_runner._history.append(zero_receipt)

    zero_review = client.post(
        "/qa/reviews",
        json={
            "project_id": "proj-qa",
            "stage_name": "implementation",
            "author_employee_id": "emp-1",
            "pm_employee_id": "pm-1",
            "reviewer_employee_id": "qa-2",
            "artifact_summary": "Zero tests executed",
            "requires_executed_tests": True,
            "sandbox_run_id": zero_receipt.run_id,
        },
    )
    assert zero_review.status_code == 200
    assert zero_review.json()["verdict"] != "PASS"


def test_router_exec_03_projects() -> None:
    intake = client.post(
        "/projects/intake",
        json={
            "title": "E2E Governed Project",
            "brief": "M01 [P0]: Core API\nM02 [P1]: Verification",
            "tenant_id": "default-tenant",
            "founder_id": "founder-01",
            "virtual_credit_budget": 1000.0,
        },
    )
    assert intake.status_code == 200
    proj_id = intake.json()["project_id"]

    assert client.get("/projects").status_code == 200
    assert client.get(f"/projects/{proj_id}").status_code == 200

    approved = client.post(f"/projects/{proj_id}/approve-plan", json={"founder_id": "founder-01"})
    assert approved.status_code == 200

    step = client.post(f"/projects/{proj_id}/step")
    assert step.status_code == 200

    rec = client.post(f"/projects/{proj_id}/recover")
    assert rec.status_code == 200

    handover = client.post(f"/projects/{proj_id}/pm-handover", json={"reason": "Rotation"})
    assert handover.status_code in (200, 409)


def test_router_exec_04_github_guards_and_unknown_outcome() -> None:
    proj_id = _uid("ghproj")
    bind = client.post(
        "/github/bindings",
        json={
            "tenant_id": "default-tenant",
            "project_id": proj_id,
            "owner": "rudrasinha05",
            "repo": "NewAGO",
            "default_branch": "main",
        },
    )
    assert bind.status_code == 200
    assert client.get("/github/bindings").status_code == 200

    github_router._adapter.set_remote_ref_sha(proj_id, "ago/e2e", "parent-sha-001")
    sample_file = [{"path": "src/ok.py", "content": "x = 1\n", "sha256": "abc123"}]

    # Default branch direct commit guard -> 403
    main_commit = client.post(
        "/github/commits",
        json={
            "project_id": proj_id,
            "branch": "main",
            "expected_parent_sha": "parent-sha-001",
            "message": "Direct to main",
            "files": sample_file,
            "idempotency_key": _uid("ik-main"),
        },
    )
    assert main_commit.status_code == 403

    # Force push guard -> 403
    force_commit = client.post(
        "/github/commits",
        json={
            "project_id": proj_id,
            "branch": "ago/e2e",
            "expected_parent_sha": "parent-sha-001",
            "message": "Force push",
            "files": sample_file,
            "idempotency_key": _uid("ik-force"),
            "force": True,
        },
    )
    assert force_commit.status_code == 403

    # Exact-parent mismatch guard -> 409
    bad_parent = client.post(
        "/github/commits",
        json={
            "project_id": proj_id,
            "branch": "ago/e2e",
            "expected_parent_sha": "wrong-parent-sha",
            "message": "Stale parent",
            "files": sample_file,
            "idempotency_key": _uid("ik-stale"),
        },
    )
    assert bad_parent.status_code == 409

    # UNKNOWN_OUTCOME no-blind-retry guard -> 409
    unk_key = _uid("ik-unk")
    github_router._adapter._pending_ops[unk_key] = PendingWriteOperation(
        idempotency_key=unk_key,
        operation_type="commit",
        project_id=proj_id,
        repo_full_name="rudrasinha05/NewAGO",
        branch="ago/e2e",
        expected_parent_sha="parent-sha-001",
        state=PendingWriteState.UNKNOWN_OUTCOME,
    )
    retry_unk = client.post(
        "/github/commits",
        json={
            "project_id": proj_id,
            "branch": "ago/e2e",
            "expected_parent_sha": "parent-sha-001",
            "message": "Blind retry attempt",
            "files": sample_file,
            "idempotency_key": unk_key,
        },
    )
    assert retry_unk.status_code == 409
    assert client.get(f"/github/operations/pending?project_id={proj_id}").status_code == 200

    # Reconcile UNKNOWN_OUTCOME
    reconcile = client.post(
        "/github/reconcile",
        json={"idempotency_key": unk_key, "observed_remote_sha": "parent-sha-001"},
    )
    assert reconcile.status_code == 200

    # Happy path governed commit
    good_commit = client.post(
        "/github/commits",
        json={
            "project_id": proj_id,
            "branch": "ago/e2e",
            "expected_parent_sha": "parent-sha-001",
            "message": "Governed commit",
            "files": sample_file,
            "idempotency_key": _uid("ik-ok"),
        },
    )
    assert good_commit.status_code == 200
    commit_sha = good_commit.json()["commit_sha"]
    assert client.get(f"/github/commits?project_id={proj_id}").status_code == 200

    # CI verify & Draft PR & classify push
    assert client.post(
        "/github/ci/verify",
        json={"project_id": proj_id, "commit_sha": commit_sha, "observed_check": {"conclusion": "success"}},
    ).status_code == 200

    assert client.post(
        "/github/prs/draft",
        json={
            "project_id": proj_id,
            "head_branch": "ago/e2e",
            "head_sha": commit_sha,
            "title": "Draft PR",
            "body": "E2E test PR",
            "draft": True,
        },
    ).status_code == 200
    assert client.get(f"/github/prs?project_id={proj_id}").status_code == 200

    assert client.post(
        "/github/pushes/classify",
        json={
            "project_id": proj_id,
            "branch": "ago/e2e",
            "commit_sha": commit_sha,
            "author_login": "ago-bot",
        },
    ).status_code == 200

    # Releases & Bugs
    rel = client.post(
        "/github/releases",
        json={
            "project_id": proj_id,
            "repo_full_name": "rudrasinha05/NewAGO",
            "tag": f"v0.0.{uuid.uuid4().hex[:4]}",
            "commit_sha": commit_sha,
            "rollback_target_sha": "parent-sha-001",
        },
    )
    assert rel.status_code == 200
    rel_id = rel.json()["release_id"]
    assert client.post(f"/github/releases/{rel_id}/approve", json={"approved_by": "founder-01"}).status_code == 200
    assert client.post(f"/github/releases/{rel_id}/rollback", json={"reason": "e2e rollback"}).status_code == 200
    assert client.get(f"/github/releases?project_id={proj_id}").status_code == 200

    bug = client.post(
        "/github/bugs",
        json={"project_id": proj_id, "title": "Sample bug", "severity": "low"},
    )
    assert bug.status_code == 200
    bug_id = bug.json()["bug_id"]
    assert client.post(f"/github/bugs/{bug_id}/status", json={"status": "resolved", "fixed_by_commit_sha": commit_sha}).status_code == 200
    assert client.get(f"/github/bugs?project_id={proj_id}").status_code == 200

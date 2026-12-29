"""Dedicated 1:1 VM verification tests for A10.01, A10.02, A10.03, A10.08,
A11.02, A11.03, ACC-15, ACC-17, ACC-18, and ACC-36.

Each test verifies a single checklist item against live PostgreSQL 16,
real repository manifests/configs, or `docs/reports/ARCHITECTURE_PARITY_REPORT.md`,
and cleans up any temporary PostgreSQL tenant in `finally`.
"""

from __future__ import annotations

import json
import re
import subprocess
import uuid
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from ago.config import AgoSettings, ConfigSecurityError
from ago.db import pg_store
from ago.domain.primitives import ConstitutionalViolation, DomainException
from ago.main import create_app
from ago.modules.auth_rbac import (
    AuthRbacService,
    Role,
    hash_password,
    verify_password,
    verify_permission,
)
from ago.modules.org_os import OrgOsService
from ago.qa.reviewer import IndependentAIQAReviewer, QAIndependenceViolationError

REPO_ROOT = Path(__file__).resolve().parents[3]
PARITY_REPORT = REPO_ROOT / "docs" / "reports" / "ARCHITECTURE_PARITY_REPORT.md"
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
COMPOSE_FILE = REPO_ROOT / "docker-compose.yml"


def _temp_tenant(prefix: str) -> str:
    return f"a10a11-{prefix}-{uuid.uuid4().hex[:10]}"


def _cleanup_tenant(tenant_id: str) -> None:
    tid = pg_store.stable_uuid(tenant_id)
    pg_store.execute_sql("DELETE FROM module_records WHERE tenant_id = %s", (tid,))
    pg_store.execute_sql("DELETE FROM tenants WHERE id = %s", (tid,))


def _extract_table_rows(markdown: str, heading_prefix: str) -> list[list[str]]:
    """Return data rows (list of stripped cells) from the markdown table under heading_prefix."""
    lines = markdown.splitlines()
    in_section = False
    rows: list[list[str]] = []
    for line in lines:
        if line.startswith("## "):
            if in_section:
                break
            if line.startswith(heading_prefix):
                in_section = True
            continue
        if in_section and line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not cells or all(set(c) <= {"-", ":", " "} for c in cells):
                continue
            rows.append(cells)
    return rows[1:] if len(rows) > 1 else []


def test_item_a10_01_auth_rbac_cross_tenant_pg() -> None:
    tenant_a = _temp_tenant("auth-a")
    tenant_b = _temp_tenant("auth-b")
    try:
        # scrypt hashing & constant-time verification
        pw_hash = hash_password("StrongPass#2026")
        assert pw_hash.startswith("scrypt$")
        assert verify_password("StrongPass#2026", pw_hash) is True
        assert verify_password("WrongPass#2026", pw_hash) is False

        app = create_app()
        client = TestClient(app)

        # Register & login in tenant A via HTTP
        reg = client.post(
            "/auth/register",
            json={
                "tenant_id": tenant_a,
                "username": "emp_alpha",
                "password": "StrongPass#2026",
                "role": Role.EMPLOYEE,
            },
        )
        assert reg.status_code == 200, reg.text

        login = client.post(
            "/auth/login",
            json={
                "tenant_id": tenant_a,
                "username": "emp_alpha",
                "password": "StrongPass#2026",
            },
        )
        assert login.status_code == 200, login.text
        token = login.json()["token"]
        principal_payload = login.json()["principal"]
        assert token.count(".") >= 1

        # Tampered HMAC token rejected fail-closed
        tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
        svc = AuthRbacService()
        with pytest.raises(DomainException):
            svc.authenticate_token(tampered)

        # RBAC deny: Employee does not hold founder/approve/audit permissions
        principal_obj = svc.authenticate_token(token)
        assert verify_permission(principal_obj, "skills.approve") is False
        assert verify_permission(principal_obj, "audit.read") is False
        assert verify_permission(principal_obj, "org.read") is True

        # Cross-tenant HTTP request rejected with 403
        cross = client.post(
            "/auth/check-tenant",
            json={
                "principal": principal_payload,
                "resource_tenant_id": tenant_b,
                "action": "read_records",
            },
        )
        assert cross.status_code == 403, cross.text

        # Restart simulation: fresh pool & service reads exact session/user from live PG
        pg_store.reset_pool()
        svc_after = AuthRbacService()
        reloaded = svc_after.authenticate_token(token)
        assert reloaded.user_id == principal_obj.user_id
        assert reloaded.tenant_id == tenant_a
        assert reloaded.role == Role.EMPLOYEE
    finally:
        _cleanup_tenant(tenant_a)
        _cleanup_tenant(tenant_b)


def test_item_a10_02_independent_approval_role_separation() -> None:
    tenant_id = _temp_tenant("role-sep")
    try:
        # Author == Reviewer must be refused by server-side QA gate
        reviewer = IndependentAIQAReviewer()
        with pytest.raises(QAIndependenceViolationError):
            reviewer.review_stage(
                tenant_id=tenant_id,
                project_id="proj-sep-01",
                stage_name="module_qa",
                author_employee_id="eng-01",
                pm_employee_id="pm-01",
                reviewer_employee_id="eng-01",
                artifact_summary="self-reviewed change",
            )

        # PM == Reviewer must also be refused
        with pytest.raises(QAIndependenceViolationError):
            reviewer.review_stage(
                tenant_id=tenant_id,
                project_id="proj-sep-01",
                stage_name="module_qa",
                author_employee_id="eng-01",
                pm_employee_id="pm-01",
                reviewer_employee_id="pm-01",
                artifact_summary="pm self-reviewed change",
            )

        # Non-Founder blocked from Founder-only designation approval
        org = OrgOsService()
        with pytest.raises(ConstitutionalViolation):
            org.decide_designation(
                tenant_id=tenant_id,
                proposal_id="prop-missing",
                actor_role=Role.CEO,
                decision="approve",
                reason="Attempting unauthorized non-Founder approval",
            )

        # Non-Founder blocked from creating another Founder account
        auth = AuthRbacService()
        ceo = auth.register_user(
            tenant_id=tenant_id,
            username="ceo_sep",
            password="StrongPass#2026",
            role=Role.CEO,
        )
        with pytest.raises(DomainException):
            auth.register_user(
                tenant_id=tenant_id,
                username="rogue_founder",
                password="StrongPass#2026",
                role=Role.FOUNDER,
                actor=ceo,
            )
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a10_03_tamper_aware_audit_and_session_revocation() -> None:
    tenant_id = _temp_tenant("revoke-audit")
    try:
        svc1 = AuthRbacService()
        founder = svc1.register_user(
            tenant_id=tenant_id,
            username="audit_founder",
            password="StrongPass#2026",
            role=Role.FOUNDER,
        )
        issued = svc1.login(
            tenant_id=tenant_id,
            username="audit_founder",
            password="StrongPass#2026",
        )
        assert svc1.authenticate_token(issued.token).user_id == founder.user_id

        revoked = svc1.revoke_session(
            session_id=issued.session_id,
            actor=founder,
            reason="security_verification",
        )
        assert revoked.revoked is True

        # Simulate process restart: new pool & service instance must reject revoked session
        pg_store.reset_pool()
        svc2 = AuthRbacService()
        with pytest.raises(DomainException) as exc_info:
            svc2.authenticate_token(issued.token)
        assert "revoked" in str(exc_info.value).lower()

        # Audit entries persisted and preserved across restart
        audit_entries = svc2.list_audit(actor=founder, tenant_id=tenant_id)
        actions = [entry.action for entry in audit_entries]
        assert "register_user" in actions
        assert "login" in actions
        assert "revoke_session" in actions
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a10_08_production_fail_closed_config_checks() -> None:
    # Placeholder secret refused in production
    with pytest.raises(ConfigSecurityError):
        AgoSettings(
            env="production",
            session_secret="CHANGE_ME_REPLACE_WITH_64_HEX_CHARS_BEFORE_ANY_REAL_SESSION",
        ).validate_fail_closed()

    # Short secret refused in production
    with pytest.raises(ConfigSecurityError):
        AgoSettings(env="production", session_secret="too-short").validate_fail_closed()

    strong_secret = "a9f4c2e8b1d70635a9f4c2e8b1d70635a9f4c2e8b1d70635a9f4c2e8b1d70635"

    # auto_migrate=True refused
    with pytest.raises(ConfigSecurityError):
        AgoSettings(
            env="production",
            session_secret=strong_secret,
            auto_migrate=True,
        ).validate_fail_closed()

    # allow_seed_data=True on non-disposable DB refused
    with pytest.raises(ConfigSecurityError):
        AgoSettings(
            env="production",
            session_secret=strong_secret,
            database_url="postgresql://ago_app:pw@127.0.0.1:5432/ago",
            allow_seed_data=True,
        ).validate_fail_closed()

    # Non-loopback bind without explicit allow flag refused in production
    with pytest.raises(ConfigSecurityError):
        AgoSettings(
            env="production",
            session_secret=strong_secret,
            bind_host="0.0.0.0",
            allow_non_loopback_bind=False,
        ).validate_fail_closed()

    # Valid production loopback config passes cleanly
    warnings = AgoSettings(
        env="production",
        session_secret=strong_secret,
        bind_host="127.0.0.1",
        auto_migrate=False,
        allow_seed_data=False,
    ).validate_fail_closed()
    assert warnings == []


def test_item_a11_02_localhost_compose_preview_postgres() -> None:
    proc = subprocess.run(
        ["docker", "compose", "--profile", "preview", "config", "--format", "json"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    cfg = json.loads(proc.stdout)
    services = cfg["services"]
    assert "postgres" in services
    assert "backend" in services
    assert "web" in services

    # Every published port must bind strictly to loopback 127.0.0.1
    for svc_name, svc in services.items():
        for port in svc.get("ports", []):
            assert port.get("host_ip") == "127.0.0.1", (
                f"Service '{svc_name}' exposes non-loopback port: {port}"
            )

    # Postgres healthcheck present
    pg_hc = services["postgres"].get("healthcheck", {})
    assert pg_hc.get("test"), "postgres service must define a healthcheck"

    # Both application Dockerfiles run as non-root USER
    backend_df = (REPO_ROOT / "apps" / "backend" / "Dockerfile").read_text(encoding="utf-8")
    web_df = (REPO_ROOT / "apps" / "web" / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^USER\s+(?!root\b|0\b)\S+", backend_df, re.MULTILINE)
    assert re.search(r"^USER\s+(?!root\b|0\b)\S+", web_df, re.MULTILINE)


def test_item_a11_03_ci_workflow_covers_migrations_app_browser() -> None:
    workflow = yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    assert "backend-checks" in jobs
    assert "frontend-build" in jobs
    assert "playwright-smoke" in jobs

    backend_job = jobs["backend-checks"]
    assert "postgres" in backend_job.get("services", {}), "CI backend job must run Postgres service"
    backend_cmds = "\n".join(str(s.get("run", "")) for s in backend_job["steps"])
    assert "check_backend_architecture.py" in backend_cmds
    assert "ago.db.migrations" in backend_cmds
    assert "ruff" in backend_cmds
    assert "pytest" in backend_cmds

    frontend_cmds = "\n".join(str(s.get("run", "")) for s in jobs["frontend-build"]["steps"])
    assert "typecheck" in frontend_cmds
    assert "build" in frontend_cmds

    pw_cmds = "\n".join(str(s.get("run", "")) for s in jobs["playwright-smoke"]["steps"])
    assert "playwright test" in pw_cmds


def test_item_acc_15_roadmap_parity() -> None:
    text = PARITY_REPORT.read_text(encoding="utf-8")
    rows = _extract_table_rows(text, "## 1. Engineering Phase Parity")
    phases_found = {r[0] for r in rows}
    expected_phases = {f"Phase {i:02d}" for i in range(13)}
    assert expected_phases.issubset(phases_found), f"Missing phases: {expected_phases - phases_found}"

    for row in rows:
        cited_paths = re.findall(r"`([^`]+)`", row[2])
        assert cited_paths, f"No file paths cited for {row[0]}"
        for rel in cited_paths:
            assert (REPO_ROOT / rel).exists(), f"{row[0]} cites missing path: {rel}"


def test_item_acc_17_non_goal_reconciliation() -> None:
    text = PARITY_REPORT.read_text(encoding="utf-8")
    marker = "## 2. Phase −1 Non-Goals & Deferred Work"
    assert marker in text
    section = text.split(marker, 1)[1].split("\n## ", 1)[0].lower()
    assert "deferred" in section
    for keyword in ("kubernetes", "cloud", "paid", "auto_migrate", "seed"):
        assert keyword in section, f"Non-goal reconciliation missing '{keyword}'"


def test_item_acc_18_technology_reference_parity() -> None:
    report_text = PARITY_REPORT.read_text(encoding="utf-8")
    backend_toml = (REPO_ROOT / "apps" / "backend" / "pyproject.toml").read_text(encoding="utf-8").lower()
    web_pkg = json.loads((REPO_ROOT / "apps" / "web" / "package.json").read_text(encoding="utf-8"))
    web_deps = {**web_pkg.get("dependencies", {}), **web_pkg.get("devDependencies", {})}
    compose_text = COMPOSE_FILE.read_text(encoding="utf-8").lower()

    assert "fastapi" in backend_toml and "FastAPI" in report_text
    assert "next" in web_deps and "Next.js" in report_text
    assert "postgres:16" in compose_text and "PostgreSQL" in report_text
    assert (REPO_ROOT / "apps" / "backend" / "Dockerfile").exists() and "Docker" in report_text
    assert "three" in web_deps and "Three.js" in report_text
    assert "@playwright/test" in web_deps and "Playwright" in report_text


def test_item_acc_36_34_section_parity() -> None:
    text = PARITY_REPORT.read_text(encoding="utf-8")
    rows = _extract_table_rows(text, "## 4. Architecture Sections S01–S34 Parity")
    sections_found = {r[0] for r in rows}
    expected_sections = {f"S{i:02d}" for i in range(1, 35)}
    assert expected_sections == sections_found, (
        f"Missing={expected_sections - sections_found}, Extra={sections_found - expected_sections}"
    )

    for row in rows:
        cited_paths = re.findall(r"`([^`]+)`", row[2])
        assert cited_paths, f"No file paths cited for {row[0]}"
        for rel in cited_paths:
            assert (REPO_ROOT / rel).exists(), f"{row[0]} cites missing path: {rel}"

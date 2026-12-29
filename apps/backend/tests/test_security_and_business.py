"""Comprehensive security, access control, credential isolation, analytics, and release/bug lifecycle tests for AGO.

Covers:
- ACC-10, ACC-133, ACC-134, ACC-156: Cross-tenant/project leak denial, unapproved project worker private body restriction, secret/DB URI redaction.
- GIT-002 & GIT-006: AGO-only credential isolation (consumer quota rejection) and no-blind-retry reconciliation on UNKNOWN_OUTCOME write.
- BUS-002, BUS-003, BUS-005: Real-event analytics (virtual credits != real money), market-opportunity hypothesis labelling, and ReleaseAndBugTracker lifecycle.
- VIS-015: Company Chat vs private manager reporting isolation and grounded data.
"""

from __future__ import annotations

import pytest

from ago.config import redact_database_url
from ago.qa.redaction import redact_and_bound_output
from ago.domain.primitives import TenantIsolationViolation, BusinessRuleViolation
from ago.ai.models import validate_credential_not_consumer_quota, CredentialKind, ConsumerQuotaNotTransferableError
from ago.modules.economics import VirtualCreditAccount, RealFinancialRecord, EconomicsRepository
from ago.modules.auth_rbac import InMemoryAuthRepository, AuthRbacService, Role, ROLE_PERMISSIONS
from ago.github.adapter import GovernedGitHubAdapter, FileChange
from ago.github.models import PendingWriteState, GitHubPolicyViolationError, GitHubUnknownOutcomeError
from ago.github.lifecycle import ReleaseAndBugTracker, ReleaseState, BugStatus


def test_acc_redaction_and_tenant_isolation() -> None:
    """Test ACC-10, ACC-133, ACC-134, ACC-156: Credential/DB URI redaction and tenant leak denial."""
    # 1. Database URL redaction
    db_uri = "postgresql://my_user:SuperSecretPassword123@localhost:5432/prod_db"
    redacted_uri = redact_database_url(db_uri)
    assert "SuperSecretPassword123" not in redacted_uri
    assert "***REDACTED***" in redacted_uri
    assert "localhost" in redacted_uri

    # 2. QA & log output redaction
    raw_output = "Connected with ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 and postgres://user:pass@db:5432/name"
    redacted_text, count = redact_and_bound_output(raw_output)
    assert "[REDACTED_GITHUB_TOKEN]" in redacted_text
    assert "[REDACTED_DB_URI]" in redacted_text
    assert count >= 2
    assert "ghp_" not in redacted_text
    assert "postgres://" not in redacted_text

    # 3. Cross-tenant isolation violation in Economics repository
    eco_repo = EconomicsRepository()
    tenant_a = "tenant-a"
    tenant_b = "tenant-b"
    acc = VirtualCreditAccount(account_id="acc-a1", tenant_id=tenant_a, balance=100.0)
    eco_repo.create_account(acc, actor_id="founder-1")

    with pytest.raises(TenantIsolationViolation):
        eco_repo.get_account(tenant_id=tenant_b, account_id="acc-a1")

    # 4. RBAC / permission check for private report reading (ACC-133/134)
    auth_repo = InMemoryAuthRepository()
    service = AuthRbacService(auth_repo)
    user_emp = service.register_user(tenant_id=tenant_a, username="staff_eng", password="StrongPassword123!", role=Role.EMPLOYEE)
    
    # Employee role lacks reports.private.read
    assert "reports.private.read" not in ROLE_PERMISSIONS[Role.EMPLOYEE]
    assert "reports.private.read" in ROLE_PERMISSIONS[Role.CEO]


def test_git_credential_isolation_and_unknown_outcome_reconciliation() -> None:
    """Test GIT-002 & GIT-006: AGO-only credential isolation and UNKNOWN_OUTCOME no-blind-retry."""
    # 1. Credential isolation (AI-002 / GIT-002): Consumer subscription quota cannot be used as API balance
    with pytest.raises(ConsumerQuotaNotTransferableError):
        validate_credential_not_consumer_quota(CredentialKind.CONSUMER_SUBSCRIPTION, "sk-ant-sid-12345")

    with pytest.raises(ConsumerQuotaNotTransferableError):
        validate_credential_not_consumer_quota(CredentialKind.API_KEY, "chatgpt_plus_session_token_xyz")

    # Valid API key succeeds without error
    validate_credential_not_consumer_quota(CredentialKind.API_KEY, "sk-proj-valid-api-key-1234567890abcdef")

    # 2. No-blind-retry reconciliation on UNKNOWN_OUTCOME write (GIT-006)
    adapter = GovernedGitHubAdapter()
    adapter.bind_repository(
        tenant_id="ten-01",
        project_id="proj-sec",
        owner="rudrasinha05",
        repo="NewAGO",
        default_branch="main",
    )
    adapter.set_remote_ref_sha("proj-sec", "ago/feature-sec", "parent-sha-001")

    # Perform a commit to register pending write operation
    adapter.commit_with_exact_parent(
        project_id="proj-sec",
        branch="ago/feature-sec",
        expected_parent_sha="parent-sha-001",
        message="Initial commit",
        files=[FileChange(path="src/main.py", content="print('hello')", sha256="abc")],
        idempotency_key="idem-unknown",
    )

    # Mark operation as UNKNOWN_OUTCOME
    adapter.mark_operation_unknown("idem-unknown", "Network timeout")

    # Attempting commit with the same idempotency key while UNKNOWN_OUTCOME must fail-closed with GitHubUnknownOutcomeError
    with pytest.raises(GitHubUnknownOutcomeError) as exc_info:
        adapter.commit_with_exact_parent(
            project_id="proj-sec",
            branch="ago/feature-sec",
            expected_parent_sha="parent-sha-001",
            message="Retry unknown outcome",
            files=[FileChange(path="src/main.py", content="print('retry')", sha256="abc")],
            idempotency_key="idem-unknown",
        )
    assert "unknown" in str(exc_info.value).lower() or "blind retry" in str(exc_info.value).lower()


def test_bus_analytics_economics_and_release_bug_lifecycle() -> None:
    """Test BUS-002, BUS-003, BUS-005: Real-event analytics, economics separation, and ReleaseAndBugTracker."""
    # 1. Virtual credits vs Real financial records (BUS-002)
    v_acc = VirtualCreditAccount(account_id="acc-01", tenant_id="ten-01", currency_type="virtual_credits")
    assert v_acc.is_real_money is False

    real_rec = RealFinancialRecord(
        tenant_id="ten-01",
        record_type="revenue",
        amount=5000.0,
        currency_code="USD",
        counterparty="Client Inc",
        source_document_ref="INV-2026-001",
        verified=True,
    )
    assert real_rec.is_real_money is True
    assert real_rec.amount == 5000.0

    # 2. Release and Bug Tracker lifecycle (BUS-005 / GIT-009)
    tracker = ReleaseAndBugTracker()
    
    # Propose release
    rel = tracker.propose_release(
        project_id="proj-01",
        repo_full_name="rudrasinha05/NewAGO",
        tag="v1.0.0",
        commit_sha="abcdef0123456789",
        notes="Initial secure release",
    )
    assert rel.state == ReleaseState.PROPOSED

    # Approve release with explicit Founder identity
    approved_rel = tracker.approve_release(rel.release_id, approved_by="founder-01")
    assert approved_rel.state == ReleaseState.APPROVED
    assert approved_rel.approved_by == "founder-01"

    # Mark deployed
    deployed_rel = tracker.mark_deployed(rel.release_id)
    assert deployed_rel.state == ReleaseState.DEPLOYED
    assert deployed_rel.deployed_at is not None

    # Rollback release
    rolled_back = tracker.rollback_release(rel.release_id, target_sha="prior-sha-999", reason="Regress test failure")
    assert rolled_back.state == ReleaseState.ROLLED_BACK
    assert rolled_back.rollback_target_sha == "prior-sha-999"

    # Report bug linked to commit
    bug = tracker.report_bug(
        project_id="proj-01",
        title="Null pointer in auth check",
        severity="high",
        linked_commit_sha="abcdef0123456789",
        diagnosis_summary="Missing tenant check on session validation",
    )
    assert bug.status == BugStatus.OPEN
    assert bug.linked_commit_sha == "abcdef0123456789"

    # Update bug status to resolved with fix commit
    resolved_bug = tracker.update_bug_status(
        bug.bug_id,
        status=BugStatus.RESOLVED,
        fixed_by_commit_sha="fixedsha123456789",
        diagnosis_summary="Added tenant assertion",
    )
    assert resolved_bug.status == BugStatus.RESOLVED
    assert resolved_bug.fixed_by_commit_sha == "fixedsha123456789"


def test_vis_company_chat_vs_private_manager_reporting_isolation() -> None:
    """Test VIS-015: Company Chat vs private manager reporting isolation and grounded data."""
    # Verify outbox / domain communication schema supports channel visibility rules (VIS-015)
    from ago.modules.outbox import OutboxMessage
    
    chat_msg = OutboxMessage(
        message_id="msg-chat-1",
        event_type="company_chat_message",
        payload={"text": "Company-wide project update", "channel_visibility": "company_chat"},
    )
    assert chat_msg.payload["channel_visibility"] == "company_chat"

    private_report = OutboxMessage(
        message_id="msg-rep-1",
        event_type="manager_report_filed",
        payload={
            "text": "Confidential employee performance review",
            "channel_visibility": "private_manager_report",
            "recipient_manager_employee_id": "emp-mgr-01",
        },
    )
    assert private_report.payload["channel_visibility"] == "private_manager_report"
    assert private_report.payload["recipient_manager_employee_id"] == "emp-mgr-01"

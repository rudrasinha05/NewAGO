"""Typed domain models and exceptions for AGO's governed GitHub adapter (GIT-001..009, ACC-92, ACC-98, ACC-147..148)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Optional, Protocol

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp."""
    return datetime.now(UTC).isoformat()


def sha256_text(text: str) -> str:
    """Compute a lowercase hex SHA-256 digest for UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class GitHubError(Exception):
    """Base exception for governed GitHub adapter failures."""

    def __init__(self, message: str, *, code: str = "github_error") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class GitHubBindingError(GitHubError):
    """Raised when a repository binding is missing, invalid, or mismatched."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="github_binding_error")


class GitHubPolicyViolationError(GitHubError):
    """Raised when an operation violates AGO GitHub governance rules (e.g. force push, default branch commit)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="github_policy_violation")


class GitHubConflictError(GitHubError):
    """Raised when the remote branch tip does not match the exact expected parent SHA."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="github_conflict")


class GitHubUnknownOutcomeError(GitHubError):
    """Raised when a prior write has an unknown remote outcome and must be reconciled before retrying (GIT-004, ACC-98)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="github_unknown_outcome")


class CommitOrigin(str, Enum):
    """Distinguishes AGO-authored commits from human pushes and external automation (GIT-008)."""

    AGO_GENERATED = "ago_generated"
    HUMAN_PUSH = "human_push"
    EXTERNAL_CI = "external_ci"


class CIStatus(str, Enum):
    """Honest CI verification states bound to an exact commit SHA (GIT-005, GIT-007)."""

    PENDING = "pending"
    SUCCESS = "success"
    FAILURE = "failure"
    ERROR = "error"
    NOT_VERIFIED = "not_verified"
    STALE_SHA = "stale_sha"


class PRState(str, Enum):
    """Pull request lifecycle state."""

    DRAFT = "draft"
    OPEN = "open"
    MERGED = "merged"
    CLOSED = "closed"


class PendingWriteState(str, Enum):
    """State machine for idempotent, no-blind-retry GitHub write operations (GIT-004, ACC-98)."""

    PENDING = "pending"
    APPLIED = "applied"
    UNKNOWN_OUTCOME = "unknown_outcome"
    RECONCILED_APPLIED = "reconciled_applied"
    RECONCILED_ABSENT = "reconciled_absent"


class ReleaseState(str, Enum):
    """Release tracking lifecycle state (GIT-009, ACC-147)."""

    PROPOSED = "proposed"
    APPROVED = "approved"
    DEPLOYED = "deployed"
    ROLLED_BACK = "rolled_back"


class BugStatus(str, Enum):
    """Bug tracking lifecycle state linked to commits and PRs (GIT-009, ACC-148)."""

    OPEN = "open"
    TRIAGED = "triaged"
    IN_REPAIR = "in_repair"
    RESOLVED = "resolved"
    CLOSED = "closed"
    REOPENED = "reopened"


class RepoBinding(BaseModel):
    """Scoped repository binding for a tenant/project (GIT-001)."""

    binding_id: str
    tenant_id: str
    project_id: str
    owner: str
    repo: str
    default_branch: str = "main"
    allowed_branch_prefixes: tuple[str, ...] = ("ago/", "feat/", "fix/")
    require_draft_pr: bool = True
    forbid_force_push: bool = True
    bound_by: str = "founder-01"
    bound_at: str = Field(default_factory=utc_now_iso)

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"


class FileChange(BaseModel):
    """Single file payload staged for an exact-parent commit."""

    path: str
    content: str
    sha256: str = ""

    def model_post_init(self, __context: Any) -> None:
        if not self.sha256:
            object.__setattr__(self, "sha256", sha256_text(self.content))


class CommitReceipt(BaseModel):
    """Immutable receipt for a governed non-force commit (GIT-002, GIT-003, ACC-92)."""

    commit_sha: str
    parent_sha: str
    repo_full_name: str
    project_id: str
    branch: str
    message: str
    origin: CommitOrigin = CommitOrigin.AGO_GENERATED
    author_login: str = "ago-bot"
    files_committed: tuple[str, ...] = ()
    idempotency_key: str
    non_force: bool = True
    verified_parent_match: bool = True
    created_at: str = Field(default_factory=utc_now_iso)


class CIPipelineReceipt(BaseModel):
    """Exact-SHA CI verification receipt; never claims pass on mismatched or missing SHA (GIT-005, GIT-007)."""

    run_id: Optional[str] = None
    repo_full_name: str
    project_id: str
    expected_sha: str
    observed_sha: Optional[str] = None
    status: CIStatus = CIStatus.NOT_VERIFIED
    sha_matched: bool = False
    honestly_unverified: bool = True
    checks_passed: int = 0
    checks_failed: int = 0
    url: Optional[str] = None
    checked_at: str = Field(default_factory=utc_now_iso)
    detail: str = ""


class DraftPRReceipt(BaseModel):
    """Receipt for a governed Draft PR created by AGO (GIT-006)."""

    pr_number: int
    repo_full_name: str
    project_id: str
    head_branch: str
    base_branch: str
    head_sha: str
    title: str
    body: str
    draft: bool = True
    state: PRState = PRState.DRAFT
    ci_status: CIStatus = CIStatus.NOT_VERIFIED
    ci_sha_matched: bool = False
    url: str = ""
    created_by: str = "ago-bot"
    created_at: str = Field(default_factory=utc_now_iso)


class ExternalPushClassification(BaseModel):
    """Classification distinguishing AGO-origin commits from human pushes (GIT-008)."""

    repo_full_name: str
    branch: str
    commit_sha: str
    author_login: str
    origin: CommitOrigin
    is_ago_origin: bool
    is_human_push: bool
    supersedes_ago_sha: Optional[str] = None
    detected_at: str = Field(default_factory=utc_now_iso)
    reason: str = ""


class PendingWriteOperation(BaseModel):
    """Tracked write operation preventing blind retries after ambiguous failures (GIT-004, ACC-98)."""

    idempotency_key: str
    operation_type: str
    project_id: str
    repo_full_name: str
    branch: str
    expected_parent_sha: str
    target_commit_sha: Optional[str] = None
    remote_ref_sha: Optional[str] = None
    state: PendingWriteState = PendingWriteState.PENDING
    error: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)
    reconciled_at: Optional[str] = None


class ReleaseRecord(BaseModel):
    """Tracked release record with explicit approval and non-destructive rollback metadata (GIT-009, ACC-147)."""

    release_id: str
    project_id: str
    repo_full_name: str
    tag: str
    commit_sha: str
    pr_number: Optional[int] = None
    state: ReleaseState = ReleaseState.PROPOSED
    rollback_target_sha: Optional[str] = None
    approved_by: Optional[str] = None
    deployed_at: Optional[str] = None
    rolled_back_at: Optional[str] = None
    rollback_reason: Optional[str] = None
    notes: str = ""
    created_at: str = Field(default_factory=utc_now_iso)


class BugRecord(BaseModel):
    """Tracked bug linked to commits, PRs, and repair commits (GIT-009, ACC-148)."""

    bug_id: str
    project_id: str
    title: str
    severity: str = "medium"
    status: BugStatus = BugStatus.OPEN
    linked_commit_sha: Optional[str] = None
    linked_pr_number: Optional[int] = None
    diagnosis_summary: str = ""
    fixed_by_commit_sha: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)
    resolved_at: Optional[str] = None


class GitHubTransportCallable(Protocol):
    """Injectable transport port so tests and offline mode run without live GitHub calls."""

    def __call__(
        self,
        method: str,
        path: str,
        payload: Optional[dict[str, Any]] = None,
    ) -> tuple[int, dict[str, Any]]: ...

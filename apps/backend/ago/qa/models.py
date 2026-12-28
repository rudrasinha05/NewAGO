"""Domain models, receipts, gate separations, and failure categories for AGO QA & Sandbox (QA-001..009, ACC-97)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_str(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class QAGateKind(str, Enum):
    """Explicit separation of executed-code tests, AI-stage QA, final product QA, and Founder release (QA-007)."""

    EXECUTED_CODE_TEST = "executed_code_test"
    AI_STAGE_QA_REVIEW = "ai_stage_qa_review"
    FINAL_INDEPENDENT_PRODUCT_QA = "final_independent_product_qa"
    FOUNDER_RELEASE_APPROVAL = "founder_release_approval"


class QAVerdict(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"


class SandboxFailureCategory(str, Enum):
    """Exact failure classifications for isolated candidate execution (QA-003, QA-004)."""

    NONE = "none"
    DOCKER_UNAVAILABLE = "docker_unavailable"
    STAGING_ERROR = "staging_error"
    ZERO_TESTS = "zero_tests"
    TIMEOUT = "timeout"
    INTERRUPTED = "interrupted"
    SYNTAX_ERROR = "syntax_error"
    IMPORT_ERROR = "import_error"
    ASSERTION_FAILURE = "assertion_failure"
    NETWORK_OR_FS_BLOCKED = "network_or_fs_blocked"
    RUNTIME_ERROR = "runtime_error"


class TestRewriteForbiddenError(PermissionError):
    """Raised when a repair attempt alters, deletes, or adds test files (QA-005, ACC-97)."""


class QAIndependenceViolationError(PermissionError):
    """Raised when an author, PM, or unauthorized actor attempts self-QA or release self-approval (BDR-013, QA-007)."""


class StagedFileSpec(BaseModel):
    """File staged into the isolated sandbox workspace (QA-001)."""

    path: str
    content: str
    kind: Literal["source", "test", "doc"] = "source"


class SandboxSecurityProfile(BaseModel):
    """Hardened non-root, no-network, read-only Docker container profile (QA-002)."""

    docker_image: str = "python:3.11-slim"
    non_root_uid: int = Field(default=65534, ge=1000)
    non_root_gid: int = Field(default=65534, ge=1000)
    network_mode: Literal["none"] = "none"
    read_only_rootfs: Literal[True] = True
    memory_limit: str = "256m"
    cpu_limit: str = "1"
    pids_limit: int = Field(default=64, ge=8, le=512)
    tmpfs_size: str = "64m"
    timeout_seconds: float = Field(default=30.0, gt=1.0, le=300.0)


class StagedCandidateManifest(BaseModel):
    """Immutable manifest for separately staged candidate code (QA-001, QA-004)."""

    staging_id: str = Field(default_factory=lambda: str(uuid4()))
    staging_dir: str
    file_digests: Dict[str, str] = Field(default_factory=dict)
    source_file_digests: Dict[str, str] = Field(default_factory=dict)
    test_file_digests: Dict[str, str] = Field(default_factory=dict)
    source_digest: str
    test_digest: str
    bundle_digest: str
    staged_at: str = Field(default_factory=utc_now_iso)


class SandboxExecutionReceipt(BaseModel):
    """Durable evidence receipt from an isolated Docker candidate test run (QA-002..004)."""

    run_id: str = Field(default_factory=lambda: str(uuid4()))
    gate_kind: Literal[QAGateKind.EXECUTED_CODE_TEST] = QAGateKind.EXECUTED_CODE_TEST
    tenant_id: str = "default-tenant"
    project_id: str
    stage_name: str = "implementation"
    module_id: Optional[str] = None
    attempt_number: int = Field(default=1, ge=1)
    passed: bool
    verdict: QAVerdict
    failure_category: SandboxFailureCategory
    tests_ran: int = Field(default=0, ge=0)
    tests_passed: int = Field(default=0, ge=0)
    tests_failed: int = Field(default=0, ge=0)
    tests_errored: int = Field(default=0, ge=0)
    exit_code: Optional[int] = None
    timed_out: bool = False
    duration_ms: float = Field(default=0.0, ge=0.0)
    docker_command: List[str] = Field(default_factory=list)
    security_profile: SandboxSecurityProfile
    source_digest: str
    test_digest: str
    bundle_digest: str
    redacted_stdout: str = ""
    redacted_stderr: str = ""
    redactions_applied: int = 0
    executed_at: str = Field(default_factory=utc_now_iso)


class BugDiagnosis(BaseModel):
    """Structured root-cause diagnosis produced from failed isolated test evidence (ACC-97)."""

    diagnosis_id: str = Field(default_factory=lambda: str(uuid4()))
    failed_run_id: str
    failure_category: SandboxFailureCategory
    suspected_files: List[str] = Field(default_factory=list)
    error_headline: str
    repair_instructions: str
    locked_test_digests: Dict[str, str] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


class RepairAttemptReceipt(BaseModel):
    """Immutable record linking original failed test receipt to fresh source-only repair retest (QA-005, QA-006, ACC-97)."""

    repair_id: str = Field(default_factory=lambda: str(uuid4()))
    project_id: str
    task_id: str
    authorized_by_id: str
    original_failed_run_id: str
    new_attempt_number: int = Field(ge=2)
    diagnosis: BugDiagnosis
    tests_verified_unchanged: bool
    original_source_digest: str
    repaired_source_digest: str
    locked_test_digest: str
    retest_receipt: Optional[SandboxExecutionReceipt] = None
    succeeded: bool = False
    rejection_reason: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)


class AIStageQAReceipt(BaseModel):
    """Independent AI QA reviewer verdict separated from code execution & Founder release (QA-007, BDR-013)."""

    qa_receipt_id: str = Field(default_factory=lambda: str(uuid4()))
    gate_kind: Literal[QAGateKind.AI_STAGE_QA_REVIEW] = QAGateKind.AI_STAGE_QA_REVIEW
    tenant_id: str = "default-tenant"
    project_id: str
    stage_name: str
    module_id: Optional[str] = None
    attempt_number: int = Field(default=1, ge=1)
    author_employee_id: str
    pm_employee_id: str
    reviewer_employee_id: str
    sandbox_run_id: Optional[str] = None
    source_digest: Optional[str] = None
    test_digest: Optional[str] = None
    verdict: QAVerdict
    reasons: List[str] = Field(default_factory=list)
    model_provider: str = "ollama"
    model_name: str = "qwen2.5-coder:3b"
    model_receipt_id: Optional[str] = None
    skill_ids_used: List[str] = Field(default_factory=list)
    reviewed_at: str = Field(default_factory=utc_now_iso)


class AcceptanceDimensionCheck(BaseModel):
    """Single dimension check for full final product acceptance (QA-008)."""

    dimension: Literal[
        "functionality",
        "privacy",
        "security",
        "accessibility",
        "dependencies",
        "regression",
    ]
    passed: bool
    evidence: str


class ProductAcceptanceReceipt(BaseModel):
    """Final 6-dimension independent product QA receipt (QA-008, QA-009, ACC-159)."""

    acceptance_id: str = Field(default_factory=lambda: str(uuid4()))
    gate_kind: Literal[QAGateKind.FINAL_INDEPENDENT_PRODUCT_QA] = QAGateKind.FINAL_INDEPENDENT_PRODUCT_QA
    tenant_id: str = "default-tenant"
    project_id: str
    reviewer_id: str
    bundle_digest: str
    regression_run_id: str
    dimensions: List[AcceptanceDimensionCheck] = Field(default_factory=list)
    overall_verdict: QAVerdict
    founder_release_approved: bool = False
    evaluated_at: str = Field(default_factory=utc_now_iso)

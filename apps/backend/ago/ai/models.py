"""Domain models, receipts, metering budgets, and governance guardrails for AGO AI (AI-001..012)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Sequence
from uuid import uuid4

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


def sha256_text(text: str) -> str:
    """Compute a deterministic SHA-256 hex digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def mask_secret(secret: Optional[str]) -> Optional[str]:
    """Redact an API key or secret so raw credentials never enter logs or receipts (ACC-10, ACC-156)."""
    if not secret:
        return None
    cleaned = secret.strip()
    if len(cleaned) <= 8:
        return "****"
    return f"{cleaned[:4]}...{cleaned[-4:]}"


class ProviderKind(str, Enum):
    """Supported governed LLM provider kinds (AI-001)."""

    OLLAMA = "ollama"
    OPENAI = "openai"
    GEMINI = "gemini"
    CLAUDE = "claude"
    GROQ = "groq"


class CredentialKind(str, Enum):
    """Credential provenance classification (AI-002)."""

    LOCAL_RUNTIME = "local_runtime"
    API_KEY = "api_key"
    CONSUMER_SUBSCRIPTION = "consumer_subscription"


class TaskPurpose(str, Enum):
    """Work category routed by the Workforce Manager model router (MGR-002, AI-003)."""

    CODE_AUTHORING = "code_authoring"
    CODE_REPAIR = "code_repair"
    QA_REVIEW = "qa_review"
    BOARD_DEBATE = "board_debate"
    ARCHITECTURE_PLAN = "architecture_plan"
    PM_SCOPE = "pm_scope"
    FOUNDER_ASSISTANT = "founder_assistant"
    GENERAL_REASONING = "general_reasoning"


class GovernedRole(str, Enum):
    """Seven governed sequential company roles plus independent QA (AI-003, ACC-139)."""

    CEO = "CEO"
    CTO = "CTO"
    CFO = "CFO"
    CISO = "CISO"
    CQO = "CQO"
    PM = "PM"
    ENGINEER = "ENGINEER"
    QA_REVIEWER = "QA_REVIEWER"


class AIFailureClassification(str, Enum):
    """Typed failure classifications for governed model execution (AI-007, PROJ-008)."""

    NONE = "none"
    CONSUMER_QUOTA_REJECTED = "consumer_quota_rejected"
    MONTHLY_LIMIT_EXCEEDED = "monthly_limit_exceeded"
    BUDGET_EXHAUSTED = "budget_exhausted"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    TIMEOUT = "timeout"
    UNVERIFIED_OUTPUT = "unverified_output"
    ENGINEERING_CANDIDATE_INVALID = "engineering_candidate_invalid"
    POLICY_VIOLATION = "policy_violation"
    UNAUTHORIZED_TOOL = "unauthorized_tool"


class GovernanceViolationError(PermissionError):
    """Raised when a model request violates AI-002, AI-010, or AI-012 guardrails."""


class ConsumerQuotaNotTransferableError(GovernanceViolationError):
    """Raised when consumer ChatGPT/Claude subscription quota is offered as an API balance (AI-002)."""


class SelfModificationForbiddenError(GovernanceViolationError):
    """Raised when any model output or prompt attempts architecture rewrite or privilege escalation (AI-012)."""


class UnauthorizedModelToolError(GovernanceViolationError):
    """Raised when a model attempts to execute a tool outside company/project/employee authority (AI-010)."""


class BudgetExhaustedError(RuntimeError):
    """Raised when virtual credits, monthly calls, or token ceilings are exhausted (AI-008, ACC-127)."""


class UnverifiedModelOutputError(RuntimeError):
    """Raised when model output lacks real connector provenance or appears fabricated (AI-004, BDR-007)."""


FORBIDDEN_SELF_MODIFICATION_TARGETS: tuple[str, ...] = (
    "docs/AGO_MASTER_CHECKLIST.md",
    "architecture_policy.json",
    "check_backend_architecture.py",
    "apps/backend/ago/domain",
    "apps/backend/ago/db",
    "constitution_dna",
    "rbac_permissions",
)

CONSUMER_TOKEN_MARKERS: tuple[str, ...] = (
    "chatgpt_plus",
    "claude_pro",
    "consumer_session",
    "__Secure-next-auth",
    "sessionKey=sk-ant-sid",
)


def validate_credential_not_consumer_quota(
    credential_kind: CredentialKind | str,
    raw_secret: Optional[str] = None,
) -> None:
    """Enforce AI-002: consumer ChatGPT/Claude web quota is never accepted as transferable provider balance."""
    kind_val = credential_kind.value if isinstance(credential_kind, CredentialKind) else str(credential_kind)
    if kind_val == CredentialKind.CONSUMER_SUBSCRIPTION.value:
        raise ConsumerQuotaNotTransferableError(
            "AI-002 violation: Consumer ChatGPT/Claude subscription quota is not a transferable provider API balance."
        )
    if raw_secret:
        lowered = raw_secret.lower()
        for marker in CONSUMER_TOKEN_MARKERS:
            if marker.lower() in lowered:
                raise ConsumerQuotaNotTransferableError(
                    f"AI-002 violation: Credential matches consumer session marker '{marker}' rather than an API key."
                )


def enforce_no_self_modification(
    paths: Sequence[str] = (),
    requested_privileges: Sequence[str] = (),
) -> None:
    """Enforce AI-012: prevent uncontrolled self-improvement, architecture rewrites, or privilege expansion."""
    for raw_path in paths:
        normalized = raw_path.replace("\\", "/").strip("/")
        for forbidden in FORBIDDEN_SELF_MODIFICATION_TARGETS:
            if normalized == forbidden or normalized.startswith(f"{forbidden}/"):
                raise SelfModificationForbiddenError(
                    f"AI-012 violation: Model is forbidden from rewriting governed target '{raw_path}'."
                )
    forbidden_privs = {"founder_override", "grant_admin", "bypass_qa", "bypass_board", "alter_constitution"}
    overlap = forbidden_privs.intersection({p.strip().lower() for p in requested_privileges})
    if overlap:
        raise SelfModificationForbiddenError(
            f"AI-012 violation: Autonomous privilege expansion rejected for {sorted(overlap)}."
        )


class ToolExecutionScope(BaseModel):
    """Employee and project scoped tool permission policy (AI-010, ACC-125)."""

    tenant_id: str
    project_id: str
    employee_id: str
    role: str
    allowed_tools: List[str] = Field(default_factory=list)
    company_policy_allowlist: List[str] = Field(
        default_factory=lambda: [
            "read_project_brief",
            "read_module_spec",
            "stage_candidate_code",
            "run_sandbox_tests",
            "record_qa_verdict",
            "inspect_github_sha",
        ]
    )


def authorize_model_tool_call(tool_name: str, scope: ToolExecutionScope) -> Dict[str, Any]:
    """Verify tool invocation is authorized by BOTH company policy AND project/employee scope (AI-010)."""
    cleaned = tool_name.strip()
    if cleaned not in scope.company_policy_allowlist:
        raise UnauthorizedModelToolError(
            f"AI-010 violation: Tool '{cleaned}' is not permitted by company policy."
        )
    if cleaned not in scope.allowed_tools:
        raise UnauthorizedModelToolError(
            f"AI-010 violation: Employee '{scope.employee_id}' ({scope.role}) lacks authority for tool '{cleaned}' "
            f"in project '{scope.project_id}'."
        )
    return {
        "authorized": True,
        "tool_name": cleaned,
        "tenant_id": scope.tenant_id,
        "project_id": scope.project_id,
        "employee_id": scope.employee_id,
        "checked_at": utc_now_iso(),
    }


class ResourceBudgetPolicy(BaseModel):
    """Ceilings for virtual credits, tokens, context window, and wall-clock timeouts (AI-008, ACC-127, BUS-001)."""

    max_context_tokens: int = Field(default=16384, ge=256, le=200000)
    max_output_tokens: int = Field(default=4096, ge=64, le=32768)
    timeout_seconds: float = Field(default=60.0, gt=0.5, le=600.0)
    virtual_credit_limit: float = Field(default=5000.0, ge=0.0)
    virtual_credits_used: float = Field(default=0.0, ge=0.0)
    cpu_limit_cores: float = Field(default=2.0, gt=0.0)
    memory_limit_mb: int = Field(default=2048, ge=128)
    currency_disclaimer: Literal["VIRTUAL_AI_CREDITS_NOT_REAL_MONEY"] = "VIRTUAL_AI_CREDITS_NOT_REAL_MONEY"

    @property
    def remaining_virtual_credits(self) -> float:
        return max(0.0, self.virtual_credit_limit - self.virtual_credits_used)


class ProviderConfig(BaseModel):
    """Configuration and monthly metering state for a single LLM provider (AI-001, LOC-009)."""

    provider: ProviderKind
    enabled: bool = False
    default_model: str
    coding_model: Optional[str] = None
    qa_model: Optional[str] = None
    endpoint_url: str
    credential_kind: CredentialKind = CredentialKind.API_KEY
    api_key_masked: Optional[str] = None
    has_tested_key: bool = False
    supports_json_schema: bool = True
    is_local: bool = False
    monthly_call_limit: int = Field(default=500, ge=0)
    calls_used_this_month: int = Field(default=0, ge=0)
    billing_month: str = Field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m"))
    virtual_credit_rate_per_1k_tokens: float = Field(default=1.0, ge=0.0)
    virtual_credits_spent: float = Field(default=0.0, ge=0.0)
    proved_code_pass_count: int = Field(default=0, ge=0)
    proved_qa_pass_count: int = Field(default=0, ge=0)
    currency_label: Literal["virtual_credits_not_money"] = "virtual_credits_not_money"


class ModelInferenceRequest(BaseModel):
    """Governed inference request bound to tenant, project, task, employee, and skills (AI-004, SKL-002)."""

    request_id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str = "default-tenant"
    project_id: Optional[str] = None
    task_id: Optional[str] = None
    employee_id: str
    role: str
    purpose: TaskPurpose = TaskPurpose.GENERAL_REASONING
    system_prompt: str
    user_prompt: str
    skill_ids: List[str] = Field(default_factory=list)
    skill_guidance: List[str] = Field(default_factory=list)
    preferred_provider: Optional[ProviderKind] = None
    preferred_model: Optional[str] = None
    json_schema: Optional[Dict[str, Any]] = None
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=2048, ge=64, le=32768)
    timeout_seconds: float = Field(default=45.0, gt=0.5, le=600.0)
    allow_ollama_fallback: bool = True


class ModelRoutingDecision(BaseModel):
    """Audit record of why the Workforce Manager chose a provider & model (MGR-002)."""

    decision_id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str
    project_id: Optional[str] = None
    task_id: Optional[str] = None
    employee_id: str
    purpose: TaskPurpose
    chosen_provider: ProviderKind
    chosen_model: str
    fallback_applied: bool = False
    fallback_reason: Optional[str] = None
    reason: str
    decided_at: str = Field(default_factory=utc_now_iso)


class ModelInferenceReceipt(BaseModel):
    """Immutable, source-bound model inference receipt (AI-004, AI-009, AI-011, SKL-002)."""

    receipt_id: str = Field(default_factory=lambda: str(uuid4()))
    request_id: str
    tenant_id: str
    project_id: Optional[str] = None
    task_id: Optional[str] = None
    employee_id: str
    role: str
    purpose: TaskPurpose
    provider: ProviderKind
    model: str
    is_local_inference: bool
    device_host: str
    skill_ids_used: List[str] = Field(default_factory=list)
    schema_constrained: bool = False
    prompt_sha256: str
    output_sha256: str
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    latency_ms: float = Field(ge=0.0)
    virtual_credits_charged: float = Field(ge=0.0)
    is_real_money: Literal[False] = False
    fallback_from: Optional[ProviderKind] = None
    routing_decision_id: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)


class ModelInferenceResponse(BaseModel):
    """Verified model output paired with its cryptographic provenance receipt."""

    content: str
    receipt: ModelInferenceReceipt
    routing_decision: ModelRoutingDecision


class HandoffReceipt(BaseModel):
    """Source-bound handoff receipt between two governed employee roles (AI-003, AI-011, ACC-58)."""

    handoff_id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str
    project_id: str
    from_employee_id: str
    from_role: str
    to_employee_id: str
    to_role: str
    inference_receipt_id: str
    artifact_sha256: str
    skill_ids_used: List[str] = Field(default_factory=list)
    summary: str
    created_at: str = Field(default_factory=utc_now_iso)


class CandidateFile(BaseModel):
    """Single file within an AI-authored software candidate bundle (AI-005)."""

    path: str
    content: str
    kind: Literal["source", "test", "doc"] = "source"


class CodeCandidateBundle(BaseModel):
    """Structured code + tests + docs candidate emitted by an AI engineering worker (AI-005)."""

    summary: str
    entry_module: str = "src"
    test_command: str = "python3 -m unittest discover -s tests -v"
    files: List[CandidateFile] = Field(default_factory=list)


class ValidationIssue(BaseModel):
    """Specific static check failure discovered before staging candidate code (AI-006)."""

    code: str
    path: Optional[str] = None
    message: str


class StaticValidationReport(BaseModel):
    """Outcome of static path, size, syntax, secret, API-shape, and digest checks (AI-006)."""

    valid: bool
    issues: List[ValidationIssue] = Field(default_factory=list)
    source_file_count: int = 0
    test_file_count: int = 0
    doc_file_count: int = 0
    discovered_test_functions: int = 0
    total_bytes: int = 0
    file_digests: Dict[str, str] = Field(default_factory=dict)
    source_digest: str = ""
    test_digest: str = ""
    bundle_digest: str = ""
    checked_at: str = Field(default_factory=utc_now_iso)


class AuthoringAttemptRecord(BaseModel):
    """Record of one code-authoring attempt inside bounded self-correction (AI-005..007)."""

    attempt_index: int
    is_self_correction: bool
    raw_output_sha256: str
    fence_unwrapped: bool
    parsed_json_ok: bool
    parse_error: Optional[str] = None
    validation_report: Optional[StaticValidationReport] = None
    inference_receipt: ModelInferenceReceipt


class CodeAuthoringOutcome(BaseModel):
    """Final result of schema-constrained code authoring + bounded self-correction (AI-005..007)."""

    succeeded: bool
    failure_classification: AIFailureClassification = AIFailureClassification.NONE
    candidate: Optional[CodeCandidateBundle] = None
    validation_report: Optional[StaticValidationReport] = None
    attempts: List[AuthoringAttemptRecord] = Field(default_factory=list)
    self_corrections_used: int = 0

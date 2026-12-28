"""Execution router wiring multi-provider AI orchestration and static code validation (AI-001..012)."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ago.ai import (
    CodeCandidateBundle,
    CredentialKind,
    GovernanceViolationError,
    ModelInferenceRequest,
    ProviderKind,
    ProviderRegistry,
    TaskPurpose,
    validate_code_candidate,
)

router = APIRouter(prefix="/ai", tags=["ai"])

_registry = ProviderRegistry()


def get_provider_registry() -> ProviderRegistry:
    """Return the process-scoped ProviderRegistry singleton."""
    return _registry


class ConfigureProviderRequest(BaseModel):
    provider: ProviderKind
    api_key: Optional[str] = None
    credential_kind: CredentialKind = CredentialKind.API_KEY
    enabled: Optional[bool] = None
    default_model: Optional[str] = None
    coding_model: Optional[str] = None
    qa_model: Optional[str] = None
    endpoint_url: Optional[str] = None
    monthly_call_limit: Optional[int] = None
    supports_json_schema: Optional[bool] = None
    mark_key_tested: bool = False


class FounderAssistantModelRequest(BaseModel):
    provider: ProviderKind
    model: str


class ValidateCandidateRequest(BaseModel):
    bundle: CodeCandidateBundle
    allowed_prefixes: list[str] = Field(default_factory=lambda: ["src/", "app/", "tests/", "docs/", "README.md"])
    forbid_touching_paths: list[str] = Field(default_factory=list)


class TestProviderRequest(BaseModel):
    tenant_id: str = "default-tenant"
    founder_id: str = "founder-01"


@router.get("/providers")
def list_providers() -> list[dict[str, Any]]:
    """List configured AI providers with masked secret metadata."""
    return [cfg.model_dump(mode="json") for cfg in _registry.list_providers()]


@router.post("/providers/configure")
def configure_provider(req: ConfigureProviderRequest) -> dict[str, Any]:
    """Configure an AI provider while enforcing non-consumer-quota credential rules."""
    try:
        cfg = _registry.configure_provider(
            req.provider,
            api_key=req.api_key,
            credential_kind=req.credential_kind,
            enabled=req.enabled,
            default_model=req.default_model,
            coding_model=req.coding_model,
            qa_model=req.qa_model,
            endpoint_url=req.endpoint_url,
            monthly_call_limit=req.monthly_call_limit,
            supports_json_schema=req.supports_json_schema,
            mark_key_tested=req.mark_key_tested,
        )
    except GovernanceViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return cfg.model_dump(mode="json")


@router.post("/providers/{provider}/test")
def test_provider_connection(provider: ProviderKind, req: TestProviderRequest | None = None) -> dict[str, Any]:
    """Run a bounded connection test against the selected AI provider."""
    payload = req or TestProviderRequest()
    try:
        receipt = _registry.test_provider_connection(
            provider,
            tenant_id=payload.tenant_id,
            founder_id=payload.founder_id,
        )
    except GovernanceViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return receipt.model_dump(mode="json")


@router.post("/route")
def route_request(request: ModelInferenceRequest) -> dict[str, Any]:
    """Preview Workforce Manager model routing decision without executing inference."""
    try:
        decision = _registry.route_request(request)
    except GovernanceViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return decision.model_dump(mode="json")


@router.get("/receipts")
def list_receipts(limit: int = 100) -> list[dict[str, Any]]:
    """List recorded AI model inference receipts."""
    return [r.model_dump(mode="json") for r in _registry.list_receipts(limit=limit)]


@router.get("/decisions")
def list_decisions(limit: int = 100) -> list[dict[str, Any]]:
    """List recorded Workforce Manager routing decisions."""
    return [d.model_dump(mode="json") for d in _registry.list_decisions(limit=limit)]


@router.post("/founder-assistant/model")
def configure_founder_assistant_model(req: FounderAssistantModelRequest) -> dict[str, str]:
    """Configure the dedicated model used by the Founder Assistant."""
    try:
        return _registry.configure_founder_assistant_model(req.provider, req.model)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/validate-candidate")
def validate_candidate(req: ValidateCandidateRequest) -> dict[str, Any]:
    """Run static security, secret-scan, and AST validation on a code candidate bundle."""
    report = validate_code_candidate(
        req.bundle,
        allowed_prefixes=req.allowed_prefixes,
        forbid_touching_paths=req.forbid_touching_paths,
    )
    return report.model_dump(mode="json")


__all__ = ["get_provider_registry", "router", "TaskPurpose"]

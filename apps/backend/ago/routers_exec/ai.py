"""Execution router wiring multi-provider AI orchestration and static code validation (AI-001..012)."""

from __future__ import annotations

import uuid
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
from ago.db import pg_store

router = APIRouter(prefix="/ai", tags=["ai"])

_MODULE = "ai"
_DEFAULT_TENANT = "default-tenant"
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
    """List configured AI providers with masked secret metadata from PostgreSQL."""
    persisted = {str(r.get("provider")): r for r in pg_store.list_records(_DEFAULT_TENANT, _MODULE, "provider")}
    result: list[dict[str, Any]] = []
    for cfg in _registry.list_providers():
        data = cfg.model_dump(mode="json")
        key = str(data.get("provider"))
        result.append(persisted.get(key, data))
    return result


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
    data = cfg.model_dump(mode="json")
    pg_store.upsert_record(_DEFAULT_TENANT, _MODULE, "provider", str(req.provider.value), data)
    return data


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
    data = receipt.model_dump(mode="json")
    receipt_id = str(data.get("receipt_id") or f"rcpt-{uuid.uuid4().hex[:12]}")
    pg_store.upsert_record(payload.tenant_id, _MODULE, "receipt", receipt_id, data)
    return data


@router.post("/route")
def route_request(request: ModelInferenceRequest) -> dict[str, Any]:
    """Preview Workforce Manager model routing decision without executing inference."""
    try:
        decision = _registry.route_request(request)
    except GovernanceViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    data = decision.model_dump(mode="json")
    tenant_id = str(getattr(request, "tenant_id", None) or _DEFAULT_TENANT)
    decision_id = str(data.get("decision_id") or f"dec-{uuid.uuid4().hex[:12]}")
    pg_store.upsert_record(tenant_id, _MODULE, "decision", decision_id, data)
    return data


@router.get("/receipts")
def list_receipts(limit: int = 100) -> list[dict[str, Any]]:
    """List recorded AI model inference receipts from PostgreSQL."""
    rows = pg_store.list_all_tenant_records(_MODULE, "receipt")
    return rows[-limit:] if limit > 0 else rows


@router.get("/decisions")
def list_decisions(limit: int = 100) -> list[dict[str, Any]]:
    """List recorded Workforce Manager routing decisions from PostgreSQL."""
    rows = pg_store.list_all_tenant_records(_MODULE, "decision")
    return rows[-limit:] if limit > 0 else rows


@router.post("/founder-assistant/model")
def configure_founder_assistant_model(req: FounderAssistantModelRequest) -> dict[str, str]:
    """Configure the dedicated model used by the Founder Assistant."""
    try:
        result = _registry.configure_founder_assistant_model(req.provider, req.model)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    pg_store.upsert_record(_DEFAULT_TENANT, _MODULE, "founder_assistant", "config", result)
    return result


@router.post("/validate-candidate")
def validate_candidate(req: ValidateCandidateRequest) -> dict[str, Any]:
    """Run static security, secret-scan, and AST validation on a code candidate bundle."""
    report = validate_code_candidate(
        req.bundle,
        allowed_prefixes=req.allowed_prefixes,
        forbid_touching_paths=req.forbid_touching_paths,
    )
    data = report.model_dump(mode="json")
    val_id = f"val-{uuid.uuid4().hex[:12]}"
    pg_store.upsert_record(_DEFAULT_TENANT, _MODULE, "validation", val_id, data)
    return data


__all__ = ["get_provider_registry", "router", "TaskPurpose"]

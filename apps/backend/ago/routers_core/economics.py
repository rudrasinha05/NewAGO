"""S24/BUS-001 Economics Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from ago.modules.economics import (
    CreditLedgerEntry,
    RealFinancialRecord,
    VirtualCreditAccount,
    get_economics_repo,
)

router = APIRouter(prefix="/economics", tags=["economics"])


class TransferRequest(BaseModel):
    tenant_id: str = "default"
    debit_account_id: str
    credit_account_id: str
    amount: float = Field(gt=0.0)
    reason: str
    actor_id: str
    reference_id: str | None = None


class CreateFinancialRequest(RealFinancialRecord):
    actor_id: str = "system"


class VerifyFinancialRequest(BaseModel):
    tenant_id: str = "default"
    verifier_id: str


@router.post("/accounts")
def create_account(account: VirtualCreditAccount) -> VirtualCreditAccount:
    return get_economics_repo().create_account(account, actor_id=account.owner_id)


@router.get("/accounts")
def list_accounts(
    tenant_id: str = Query(default="default"),
    scope: str | None = Query(default=None),
) -> list[VirtualCreditAccount]:
    return get_economics_repo().list_accounts(tenant_id, scope=scope)


@router.get("/account/{account_id}")
def get_account(
    account_id: str, tenant_id: str = Query(default="default")
) -> VirtualCreditAccount:
    return get_economics_repo().get_or_create_account(tenant_id, account_id)


@router.get("/account/{account_id}/check")
def check_budget(
    account_id: str,
    required: float = Query(gt=0.0),
    tenant_id: str = Query(default="default"),
) -> dict[str, Any]:
    return get_economics_repo().check_budget_available(tenant_id, account_id, required)


@router.post("/ledger/transfer")
def transfer_credits(req: TransferRequest) -> CreditLedgerEntry:
    return get_economics_repo().transfer_credits(
        tenant_id=req.tenant_id,
        debit_account_id=req.debit_account_id,
        credit_account_id=req.credit_account_id,
        amount=req.amount,
        reason=req.reason,
        actor_id=req.actor_id,
        reference_id=req.reference_id,
    )


@router.get("/ledger")
def list_ledger(tenant_id: str = Query(default="default")) -> list[CreditLedgerEntry]:
    return get_economics_repo().list_ledger(tenant_id)


@router.post("/financials")
def record_financial(req: CreateFinancialRequest) -> RealFinancialRecord:
    record = RealFinancialRecord(**req.model_dump(exclude={"actor_id"}))
    return get_economics_repo().record_real_financial(record, actor_id=req.actor_id)


@router.post("/financials/{record_id}/verify")
def verify_financial(record_id: str, req: VerifyFinancialRequest) -> RealFinancialRecord:
    return get_economics_repo().verify_real_financial(
        req.tenant_id, record_id, req.verifier_id
    )


@router.get("/financials")
def list_financials(tenant_id: str = Query(default="default")) -> list[RealFinancialRecord]:
    return get_economics_repo().list_financial_records(tenant_id)


@router.get("/summary")
def economics_summary(tenant_id: str = Query(default="default")) -> dict[str, Any]:
    return get_economics_repo().compute_summary(tenant_id)

"""S24/BUS-001 Economics Module for AGO.

Strictly separates:
1. Virtual credit budgets & double-entry usage ledger (is_real_money=False ALWAYS).
2. Authentic financial records: invoices, revenue, and ROI records (is_real_money=True).

Includes department/employee budget enforcement and fail-closed exhaustion checks.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ago.domain import BusinessRuleViolation, TenantIsolationViolation


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class VirtualCreditAccount(BaseModel):
    """Backward-compatible virtual credit account (explicitly NOT real money)."""

    account_id: str
    tenant_id: str = "default"
    scope: str = "department"
    owner_id: str = "default"
    balance: float = 1000.0
    monthly_limit: float = 10000.0
    spent_this_period: float = 0.0
    currency_type: str = "virtual_credits"
    is_real_money: Literal[False] = False
    frozen: bool = False
    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)


class CreditLedgerEntry(BaseModel):
    """Balanced double-entry ledger transaction for virtual credits."""

    entry_id: str = Field(default_factory=lambda: _new_id("crd-led"))
    tenant_id: str
    debit_account_id: str
    credit_account_id: str
    amount: float = Field(gt=0.0)
    currency_type: Literal["virtual_credits"] = "virtual_credits"
    is_real_money: Literal[False] = False
    reason: str
    reference_id: str | None = None
    actor_id: str
    created_at: str = Field(default_factory=_now_iso)


class RealFinancialRecord(BaseModel):
    """Authentic real-money invoice, revenue, cost, or ROI record (separate from virtual credits)."""

    record_id: str = Field(default_factory=lambda: _new_id("fin"))
    tenant_id: str
    record_type: Literal["invoice", "revenue", "expense", "roi_snapshot"]
    amount: float = Field(ge=0.0)
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    is_real_money: Literal[True] = True
    counterparty: str
    source_document_ref: str
    verified: bool = False
    verified_by: str | None = None
    period: str | None = None
    notes: str = ""
    created_at: str = Field(default_factory=_now_iso)


class EconomicsAuditEntry(BaseModel):
    audit_id: str = Field(default_factory=lambda: _new_id("eco-aud"))
    tenant_id: str
    action: str
    actor_id: str
    is_real_money: bool
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=_now_iso)


class EconomicsRepository:
    """Thread-safe tenant-scoped economics repository."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._accounts: dict[str, VirtualCreditAccount] = {}
        self._ledger: list[CreditLedgerEntry] = []
        self._financial_records: dict[str, RealFinancialRecord] = {}
        self._audit: list[EconomicsAuditEntry] = []

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _log(
        self,
        tenant_id: str,
        action: str,
        actor_id: str,
        is_real_money: bool,
        details: dict[str, Any],
    ) -> None:
        self._audit.append(
            EconomicsAuditEntry(
                tenant_id=tenant_id,
                action=action,
                actor_id=actor_id,
                is_real_money=is_real_money,
                details=details,
            )
        )

    def create_account(
        self, account: VirtualCreditAccount, actor_id: str = "system"
    ) -> VirtualCreditAccount:
        with self._lock:
            self._accounts[account.account_id] = account
            self._log(
                account.tenant_id,
                "virtual_account_created",
                actor_id,
                False,
                {
                    "account_id": account.account_id,
                    "scope": account.scope,
                    "balance": account.balance,
                    "monthly_limit": account.monthly_limit,
                },
            )
            return account.model_copy(deep=True)

    def get_account(self, tenant_id: str, account_id: str) -> VirtualCreditAccount:
        with self._lock:
            acc = self._accounts.get(account_id)
            if acc is None:
                raise BusinessRuleViolation(f"Virtual credit account '{account_id}' not found")
            self._assert_tenant(acc.tenant_id, tenant_id, account_id)
            return acc.model_copy(deep=True)

    def get_or_create_account(self, tenant_id: str, account_id: str) -> VirtualCreditAccount:
        with self._lock:
            acc = self._accounts.get(account_id)
            if acc is not None:
                self._assert_tenant(acc.tenant_id, tenant_id, account_id)
                return acc.model_copy(deep=True)
            created = VirtualCreditAccount(account_id=account_id, tenant_id=tenant_id)
            self._accounts[account_id] = created
            return created.model_copy(deep=True)

    def list_accounts(self, tenant_id: str, scope: str | None = None) -> list[VirtualCreditAccount]:
        with self._lock:
            return [
                a.model_copy(deep=True)
                for a in self._accounts.values()
                if a.tenant_id == tenant_id and (scope is None or a.scope == scope)
            ]

    def transfer_credits(
        self,
        tenant_id: str,
        debit_account_id: str,
        credit_account_id: str,
        amount: float,
        reason: str,
        actor_id: str,
        reference_id: str | None = None,
    ) -> CreditLedgerEntry:
        if amount <= 0:
            raise BusinessRuleViolation("Transfer amount must be positive")
        if debit_account_id == credit_account_id:
            raise BusinessRuleViolation("Debit and credit accounts must differ")

        with self._lock:
            debit = self._accounts.get(debit_account_id)
            credit = self._accounts.get(credit_account_id)
            if debit is None:
                raise BusinessRuleViolation(f"Debit account '{debit_account_id}' not found")
            if credit is None:
                raise BusinessRuleViolation(f"Credit account '{credit_account_id}' not found")
            self._assert_tenant(debit.tenant_id, tenant_id, debit_account_id)
            self._assert_tenant(credit.tenant_id, tenant_id, credit_account_id)

            if debit.frozen:
                raise BusinessRuleViolation(
                    f"Account '{debit_account_id}' is frozen; transfer denied (fail-closed)"
                )
            if debit.balance < amount:
                raise BusinessRuleViolation(
                    f"Insufficient virtual credits in '{debit_account_id}': "
                    f"balance={debit.balance:.2f} < requested={amount:.2f}"
                )
            if debit.spent_this_period + amount > debit.monthly_limit:
                raise BusinessRuleViolation(
                    f"Monthly virtual credit limit exceeded for '{debit_account_id}': "
                    f"{debit.spent_this_period + amount:.2f} > {debit.monthly_limit:.2f}"
                )

            debit.balance = round(debit.balance - amount, 4)
            debit.spent_this_period = round(debit.spent_this_period + amount, 4)
            debit.updated_at = _now_iso()
            credit.balance = round(credit.balance + amount, 4)
            credit.updated_at = _now_iso()

            entry = CreditLedgerEntry(
                tenant_id=tenant_id,
                debit_account_id=debit_account_id,
                credit_account_id=credit_account_id,
                amount=round(amount, 4),
                reason=reason,
                reference_id=reference_id,
                actor_id=actor_id,
            )
            self._ledger.append(entry)
            self._log(
                tenant_id,
                "virtual_credit_transfer",
                actor_id,
                False,
                entry.model_dump(),
            )
            return entry.model_copy(deep=True)

    def check_budget_available(self, tenant_id: str, account_id: str, required: float) -> dict[str, Any]:
        with self._lock:
            acc = self.get_account(tenant_id, account_id)
            within_balance = acc.balance >= required
            within_limit = (acc.spent_this_period + required) <= acc.monthly_limit
            allowed = (not acc.frozen) and within_balance and within_limit
            return {
                "account_id": account_id,
                "is_real_money": False,
                "allowed": allowed,
                "frozen": acc.frozen,
                "balance": acc.balance,
                "remaining_monthly_limit": round(max(0.0, acc.monthly_limit - acc.spent_this_period), 4),
                "requested": required,
                "reason": "ok" if allowed else "budget_exhausted_or_frozen",
            }

    def record_real_financial(
        self, record: RealFinancialRecord, actor_id: str
    ) -> RealFinancialRecord:
        with self._lock:
            if not record.source_document_ref.strip():
                raise BusinessRuleViolation(
                    "Authentic financial records require a non-empty source_document_ref"
                )
            self._financial_records[record.record_id] = record
            self._log(
                record.tenant_id,
                f"real_{record.record_type}_recorded",
                actor_id,
                True,
                {
                    "record_id": record.record_id,
                    "amount": record.amount,
                    "currency_code": record.currency_code,
                    "source_document_ref": record.source_document_ref,
                },
            )
            return record.model_copy(deep=True)

    def verify_real_financial(
        self, tenant_id: str, record_id: str, verifier_id: str
    ) -> RealFinancialRecord:
        with self._lock:
            rec = self._financial_records.get(record_id)
            if rec is None:
                raise BusinessRuleViolation(f"Financial record '{record_id}' not found")
            self._assert_tenant(rec.tenant_id, tenant_id, record_id)
            rec.verified = True
            rec.verified_by = verifier_id
            self._log(
                tenant_id,
                "real_financial_verified",
                verifier_id,
                True,
                {"record_id": record_id},
            )
            return rec.model_copy(deep=True)

    def compute_summary(self, tenant_id: str) -> dict[str, Any]:
        with self._lock:
            accounts = [a for a in self._accounts.values() if a.tenant_id == tenant_id]
            records = [r for r in self._financial_records.values() if r.tenant_id == tenant_id]
            real_revenue = sum(r.amount for r in records if r.record_type == "revenue")
            real_expenses = sum(r.amount for r in records if r.record_type == "expense")
            real_invoices = sum(r.amount for r in records if r.record_type == "invoice")
            roi_pct = (
                round(((real_revenue - real_expenses) / real_expenses) * 100.0, 2)
                if real_expenses > 0
                else None
            )
            return {
                "tenant_id": tenant_id,
                "virtual_credits": {
                    "is_real_money": False,
                    "account_count": len(accounts),
                    "total_balance": round(sum(a.balance for a in accounts), 2),
                    "total_spent_this_period": round(sum(a.spent_this_period for a in accounts), 2),
                    "ledger_entries": sum(1 for e in self._ledger if e.tenant_id == tenant_id),
                },
                "real_financials": {
                    "is_real_money": True,
                    "record_count": len(records),
                    "total_revenue": round(real_revenue, 2),
                    "total_expenses": round(real_expenses, 2),
                    "total_invoices": round(real_invoices, 2),
                    "net_margin": round(real_revenue - real_expenses, 2),
                    "roi_percent": roi_pct,
                },
            }

    def list_ledger(self, tenant_id: str) -> list[CreditLedgerEntry]:
        with self._lock:
            return [e.model_copy(deep=True) for e in self._ledger if e.tenant_id == tenant_id]

    def list_financial_records(self, tenant_id: str) -> list[RealFinancialRecord]:
        with self._lock:
            return [r.model_copy(deep=True) for r in self._financial_records.values() if r.tenant_id == tenant_id]


_default_repo = EconomicsRepository()


def get_economics_repo() -> EconomicsRepository:
    return _default_repo

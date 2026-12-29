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

from ago.db import pg_store
from ago.domain import BusinessRuleViolation, TenantIsolationViolation

_MODULE = "economics"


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


def _fetch_any_tenant(record_kind: str, record_id: str) -> dict[str, Any] | None:
    row = pg_store.fetch_one(
        "SELECT payload FROM module_records WHERE module_name = %s AND record_kind = %s AND record_id = %s LIMIT 1",
        (_MODULE, record_kind, str(record_id)),
    )
    return dict(row["payload"]) if row else None


class EconomicsRepository:
    """Thread-safe tenant-scoped economics repository (PostgreSQL-backed)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _get_account_raw(self, tenant_id: str, account_id: str) -> VirtualCreditAccount:
        data = pg_store.get_record(tenant_id, _MODULE, "account", account_id)
        if data is None:
            other = _fetch_any_tenant("account", account_id)
            if other is not None:
                self._assert_tenant(other.get("tenant_id", ""), tenant_id, account_id)
            raise BusinessRuleViolation(f"Virtual credit account '{account_id}' not found")
        return VirtualCreditAccount.model_validate(data)

    def _get_financial_raw(self, tenant_id: str, record_id: str) -> RealFinancialRecord:
        data = pg_store.get_record(tenant_id, _MODULE, "financial_record", record_id)
        if data is None:
            other = _fetch_any_tenant("financial_record", record_id)
            if other is not None:
                self._assert_tenant(other.get("tenant_id", ""), tenant_id, record_id)
            raise BusinessRuleViolation(f"Financial record '{record_id}' not found")
        return RealFinancialRecord.model_validate(data)

    def _log(
        self,
        tenant_id: str,
        action: str,
        actor_id: str,
        is_real_money: bool,
        details: dict[str, Any],
    ) -> None:
        entry = EconomicsAuditEntry(
            tenant_id=tenant_id,
            action=action,
            actor_id=actor_id,
            is_real_money=is_real_money,
            details=details,
        )
        pg_store.upsert_record(tenant_id, _MODULE, "audit", entry.audit_id, entry.model_dump(mode="json"))

    def create_account(
        self, account: VirtualCreditAccount, actor_id: str = "system"
    ) -> VirtualCreditAccount:
        with self._lock:
            pg_store.upsert_record(
                account.tenant_id, _MODULE, "account", account.account_id, account.model_dump(mode="json")
            )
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
            return self._get_account_raw(tenant_id, account_id).model_copy(deep=True)

    def get_or_create_account(self, tenant_id: str, account_id: str) -> VirtualCreditAccount:
        with self._lock:
            data = pg_store.get_record(tenant_id, _MODULE, "account", account_id)
            if data is not None:
                acc = VirtualCreditAccount.model_validate(data)
                self._assert_tenant(acc.tenant_id, tenant_id, account_id)
                return acc.model_copy(deep=True)
            other = _fetch_any_tenant("account", account_id)
            if other is not None:
                self._assert_tenant(other.get("tenant_id", ""), tenant_id, account_id)
            created = VirtualCreditAccount(account_id=account_id, tenant_id=tenant_id)
            pg_store.upsert_record(tenant_id, _MODULE, "account", account_id, created.model_dump(mode="json"))
            return created.model_copy(deep=True)

    def list_accounts(self, tenant_id: str, scope: str | None = None) -> list[VirtualCreditAccount]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "account")
            return [
                a
                for a in (VirtualCreditAccount.model_validate(r) for r in rows)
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
            try:
                debit = self._get_account_raw(tenant_id, debit_account_id)
            except BusinessRuleViolation:
                raise BusinessRuleViolation(f"Debit account '{debit_account_id}' not found")
            try:
                credit = self._get_account_raw(tenant_id, credit_account_id)
            except BusinessRuleViolation:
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

            pg_store.upsert_record(tenant_id, _MODULE, "account", debit.account_id, debit.model_dump(mode="json"))
            pg_store.upsert_record(tenant_id, _MODULE, "account", credit.account_id, credit.model_dump(mode="json"))

            entry = CreditLedgerEntry(
                tenant_id=tenant_id,
                debit_account_id=debit_account_id,
                credit_account_id=credit_account_id,
                amount=round(amount, 4),
                reason=reason,
                reference_id=reference_id,
                actor_id=actor_id,
            )
            pg_store.upsert_record(tenant_id, _MODULE, "ledger", entry.entry_id, entry.model_dump(mode="json"))
            self._log(
                tenant_id,
                "virtual_credit_transfer",
                actor_id,
                False,
                entry.model_dump(mode="json"),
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
            pg_store.upsert_record(
                record.tenant_id, _MODULE, "financial_record", record.record_id, record.model_dump(mode="json")
            )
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
            rec = self._get_financial_raw(tenant_id, record_id)
            rec.verified = True
            rec.verified_by = verifier_id
            pg_store.upsert_record(tenant_id, _MODULE, "financial_record", rec.record_id, rec.model_dump(mode="json"))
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
            accounts = self.list_accounts(tenant_id)
            records = self.list_financial_records(tenant_id)
            ledger = self.list_ledger(tenant_id)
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
                    "ledger_entries": len(ledger),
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
            rows = pg_store.list_records(tenant_id, _MODULE, "ledger")
            return [
                e
                for e in (CreditLedgerEntry.model_validate(r) for r in rows)
                if e.tenant_id == tenant_id
            ]

    def list_financial_records(self, tenant_id: str) -> list[RealFinancialRecord]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "financial_record")
            return [
                r
                for r in (RealFinancialRecord.model_validate(x) for x in rows)
                if r.tenant_id == tenant_id
            ]

    # --- BUS-003: Market-Opportunity Proposals Labelled Hypothesis Until Validated ---

    def create_market_proposal(
        self,
        *,
        tenant_id: str,
        proposal_id: str,
        title: str,
        summary: str,
        created_by: str,
        evidence_refs: list[str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            # BUS-003: Every newly created market proposal starts strictly labelled 'hypothesis'.
            rec: dict[str, Any] = {
                "proposal_id": proposal_id.strip(),
                "tenant_id": tenant_id,
                "title": title.strip(),
                "summary": summary.strip(),
                "created_by": created_by,
                "label": "hypothesis",
                "evidence_refs": list(evidence_refs or []),
                "validated_by": None,
                "created_at": _now_iso(),
                "validated_at": None,
            }
            pg_store.upsert_record(tenant_id, _MODULE, "market_proposal", rec["proposal_id"], rec)
            self._log(tenant_id, "market_proposal_created", created_by, False, {"proposal_id": rec["proposal_id"], "label": "hypothesis"})
            return rec

    def validate_market_proposal(
        self,
        *,
        tenant_id: str,
        proposal_id: str,
        validated_by: str,
        evidence_refs: list[str],
    ) -> dict[str, Any]:
        with self._lock:
            clean_refs = [r.strip() for r in evidence_refs if r and r.strip()]
            if not clean_refs:
                raise BusinessRuleViolation(
                    "BUS-003: Cannot promote hypothesis to validated_demand without concrete evidence references."
                )
            rec = pg_store.get_record(tenant_id, _MODULE, "market_proposal", proposal_id)
            if rec is None:
                raise BusinessRuleViolation(f"Market proposal '{proposal_id}' not found.")
            rec["evidence_refs"] = clean_refs
            rec["label"] = "validated_demand"
            rec["validated_by"] = validated_by
            rec["validated_at"] = _now_iso()
            pg_store.upsert_record(tenant_id, _MODULE, "market_proposal", proposal_id, rec)
            self._log(tenant_id, "market_proposal_validated", validated_by, False, {"proposal_id": proposal_id, "label": "validated_demand", "evidence_count": len(clean_refs)})
            return rec

    def get_market_proposal(self, tenant_id: str, proposal_id: str) -> dict[str, Any]:
        with self._lock:
            rec = pg_store.get_record(tenant_id, _MODULE, "market_proposal", proposal_id)
            if rec is None:
                raise BusinessRuleViolation(f"Market proposal '{proposal_id}' not found.")
            return rec


_default_repo = EconomicsRepository()


def get_economics_repo() -> EconomicsRepository:
    return _default_repo

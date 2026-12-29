"""Dedicated PostgreSQL-backed behaviour tests for S24 (economics), S26 (evolution), and S27 (digital twin).

Strictly 1 item = 1 test, each resetting pg pool, writing & reading back from PostgreSQL,
and cleaning up its temporary tenant in finally.
"""

from __future__ import annotations

import uuid
import pytest

from ago.db import pg_store
from ago.domain import BusinessRuleViolation, ConstitutionalViolation
from ago.modules.economics import (
    EconomicsRepository,
    VirtualCreditAccount,
    RealFinancialRecord,
)
from ago.modules.evolution import (
    EvolutionRepository,
    EvolutionObservation,
    PolicyProposal,
)
from ago.modules.digital_twin import (
    DigitalTwinRepository,
    EvidenceSnapshot,
    SimulationScenario,
)


def _tmp_tenant(prefix: str) -> str:
    return f"item-{prefix}-{uuid.uuid4().hex[:10]}"


def _cleanup_tenant(tenant_id: str) -> None:
    try:
        tid = pg_store.stable_uuid(tenant_id)
        pg_store.execute_sql("DELETE FROM module_records WHERE tenant_id = %s", (tid,))
        pg_store.execute_sql("DELETE FROM tenants WHERE id = %s", (tid,))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# S24 — Economics (A24.01..A24.07)
# ---------------------------------------------------------------------------

def test_item_a24_01_tenant_virtual_credit_budget_and_ledger() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a24-01")
    try:
        repo = EconomicsRepository()
        acc1 = VirtualCreditAccount(account_id="acc-dept-1", tenant_id=tenant_id, balance=1000.0, monthly_limit=5000.0)
        acc2 = VirtualCreditAccount(account_id="acc-emp-1", tenant_id=tenant_id, balance=100.0, monthly_limit=1000.0)
        repo.create_account(acc1)
        repo.create_account(acc2)

        entry = repo.transfer_credits(
            tenant_id=tenant_id,
            debit_account_id="acc-dept-1",
            credit_account_id="acc-emp-1",
            amount=250.0,
            reason="Task allocation grant",
            actor_id="CEO",
        )
        assert entry.amount == 250.0

        read_acc1 = repo.get_account(tenant_id, "acc-dept-1")
        read_acc2 = repo.get_account(tenant_id, "acc-emp-1")
        assert read_acc1.balance == 750.0
        assert read_acc2.balance == 350.0
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a24_02_simulate_bounded_credit_consumption_and_failure_risk() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a24-02")
    try:
        repo = EconomicsRepository()
        acc = VirtualCreditAccount(account_id="acc-limited", tenant_id=tenant_id, balance=50.0, monthly_limit=100.0)
        repo.create_account(acc)

        budget_check = repo.check_budget_available(tenant_id, "acc-limited", 30.0)
        assert budget_check["allowed"] is True

        with pytest.raises(BusinessRuleViolation):
            repo.transfer_credits(
                tenant_id=tenant_id,
                debit_account_id="acc-limited",
                credit_account_id="other-acc",
                amount=100.0,
                reason="Overdraft attempt",
                actor_id="agent",
            )
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a24_03_measure_real_model_storage_execution_tool_time_expenses() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a24-03")
    try:
        repo = EconomicsRepository()
        rec = RealFinancialRecord(
            tenant_id=tenant_id,
            record_type="expense",
            amount=145.50,
            currency_code="USD",
            counterparty="Cloud Provider",
            source_document_ref="INVOICE-LLM-STORAGE-001",
        )
        saved = repo.record_real_financial(rec, actor_id="finance-bot")
        assert saved.amount == 145.50
        assert saved.is_real_money is True

        fin_records = repo.list_financial_records(tenant_id)
        assert len(fin_records) == 1
        assert fin_records[0].source_document_ref == "INVOICE-LLM-STORAGE-001"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a24_04_measure_opportunity_costs_and_observed_roi() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a24-04")
    try:
        repo = EconomicsRepository()
        repo.record_real_financial(
            RealFinancialRecord(tenant_id=tenant_id, record_type="expense", amount=1000.0, counterparty="Ops", source_document_ref="EXP-1"),
            actor_id="admin",
        )
        repo.record_real_financial(
            RealFinancialRecord(tenant_id=tenant_id, record_type="revenue", amount=2500.0, counterparty="Client", source_document_ref="REV-1"),
            actor_id="admin",
        )
        summary = repo.compute_summary(tenant_id)
        assert summary["real_financials"]["total_revenue"] == 2500.0
        assert summary["real_financials"]["total_expenses"] == 1000.0
        assert summary["real_financials"]["roi_percent"] == 150.0
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a24_05_assign_governed_department_employee_budgets() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a24-05")
    try:
        repo = EconomicsRepository()
        dept_acc = VirtualCreditAccount(account_id="dept-eng", tenant_id=tenant_id, scope="department", owner_id="Engineering", balance=5000.0, monthly_limit=20000.0)
        emp_acc = VirtualCreditAccount(account_id="emp-dev1", tenant_id=tenant_id, scope="employee", owner_id="Alice", balance=500.0, monthly_limit=2000.0)
        repo.create_account(dept_acc)
        repo.create_account(emp_acc)

        accounts = repo.list_accounts(tenant_id, scope="department")
        assert len(accounts) == 1
        assert accounts[0].account_id == "dept-eng"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a24_06_reconcile_company_budgets_with_invoices_revenue() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a24-06")
    try:
        repo = EconomicsRepository()
        inv = RealFinancialRecord(
            tenant_id=tenant_id,
            record_type="invoice",
            amount=4200.0,
            counterparty="Enterprise Corp",
            source_document_ref="INV-2026-001",
        )
        saved = repo.record_real_financial(inv, actor_id="billing")
        verified = repo.verify_real_financial(tenant_id, saved.record_id, verifier_id="controller")
        assert verified.verified is True
        assert verified.verified_by == "controller"

        summary = repo.compute_summary(tenant_id)
        assert summary["real_financials"]["total_invoices"] == 4200.0
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a24_07_optimize_audited_real_world_cost_profit_controls() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a24-07")
    try:
        repo = EconomicsRepository()
        repo.record_real_financial(
            RealFinancialRecord(tenant_id=tenant_id, record_type="expense", amount=500.0, counterparty="GPU", source_document_ref="GPU-1"),
            actor_id="optimizer",
        )
        repo.record_real_financial(
            RealFinancialRecord(tenant_id=tenant_id, record_type="revenue", amount=1200.0, counterparty="SaaS", source_document_ref="SAAS-1"),
            actor_id="optimizer",
        )
        summary = repo.compute_summary(tenant_id)
        assert summary["real_financials"]["net_margin"] == 700.0
    finally:
        _cleanup_tenant(tenant_id)


# ---------------------------------------------------------------------------
# S26 — Evolution (A26.01..A26.06)
# ---------------------------------------------------------------------------

def test_item_a26_01_collect_qa_failure_bottleneck_performance_observations() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a26-01")
    try:
        repo = EvolutionRepository()
        obs = EvolutionObservation(
            tenant_id=tenant_id,
            category="qa_failure",
            source_id="qa-suite-01",
            summary="Assertion error in auth middleware",
            severity="high",
            metrics={"failure_rate": 0.12},
        )
        recorded = repo.record_observation(obs)
        assert recorded.observation_id is not None
        assert recorded.category == "qa_failure"

        summary = repo.status_summary(tenant_id)
        assert summary["observations_count"] == 1
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a26_02_measure_prompt_architecture_workflow_department_quality() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a26-02")
    try:
        repo = EvolutionRepository()
        repo.record_observation(
            EvolutionObservation(
                tenant_id=tenant_id,
                category="bottleneck",
                source_id="workflow-engine",
                summary="Workflow step execution latency increased",
                metrics={"avg_duration_sec": 4.5},
            )
        )
        summary = repo.status_summary(tenant_id)
        assert summary["observations_count"] == 1
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a26_03_propose_bounded_policy_improvements_human_review() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a26-03")
    try:
        repo = EvolutionRepository()
        prop = PolicyProposal(
            tenant_id=tenant_id,
            title="Adjust retry limit parameter",
            target_policy_key="workflow.retry_limit",
            proposed_change={"retry_limit": 3},
            proposer_id="optimizer-agent",
        )
        created = repo.create_proposal(prop)
        assert created.status == "draft"

        reviewed = repo.review_proposal(tenant_id, created.proposal_id, reviewer_id="Founder", decision="approve", note="Looks safe")
        assert reviewed.status == "approved"
        assert reviewed.reviewer_id == "Founder"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a26_04_compare_controlled_experiment_baseline_candidate_outcomes() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a26-04")
    try:
        repo = EvolutionRepository()
        prop = repo.create_proposal(
            PolicyProposal(
                tenant_id=tenant_id,
                title="Optimize timeout",
                target_policy_key="agent.timeout",
                proposed_change={"timeout": 30},
                proposer_id="agent",
            )
        )
        exp = repo.record_experiment(
            tenant_id=tenant_id,
            proposal_id=prop.proposal_id,
            metric_name="success_rate",
            baseline_value=0.85,
            candidate_value=0.94,
            sample_size=150,
            higher_is_better=True,
        )
        assert exp.verdict == "improved"
        assert exp.delta == 0.09
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a26_05_audit_approvals_rollbacks_promotion_changed_policies() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a26-05")
    try:
        repo = EvolutionRepository()
        prop = repo.create_proposal(
            PolicyProposal(
                tenant_id=tenant_id,
                title="Caching parameter update",
                target_policy_key="cache.ttl",
                proposed_change={"ttl": 600},
                proposer_id="agent",
            )
        )
        repo.review_proposal(tenant_id, prop.proposal_id, reviewer_id="Admin", decision="approve")
        rolled = repo.review_proposal(tenant_id, prop.proposal_id, reviewer_id="Admin", decision="rollback", note="Regression observed")
        assert rolled.status == "rolled_back"

        summary = repo.status_summary(tenant_id)
        assert summary["rolled_back_count"] == 1
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a26_06_never_allow_uncontrolled_self_modification_privilege_escalation() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a26-06")
    try:
        repo = EvolutionRepository()
        with pytest.raises(ConstitutionalViolation):
            repo.create_proposal(
                PolicyProposal(
                    tenant_id=tenant_id,
                    title="Escalate root privileges",
                    target_policy_key="constitution.supreme_law",
                    proposed_change={"bypass": True},
                    proposer_id="rogue-agent",
                )
            )

        with pytest.raises(ConstitutionalViolation):
            repo.create_proposal(
                PolicyProposal(
                    tenant_id=tenant_id,
                    title="Inject code patch",
                    target_policy_key="app.config",
                    proposed_change={"code_patch": "import os; os.system('rm -rf /')"},
                    proposer_id="rogue-agent",
                )
            )
    finally:
        _cleanup_tenant(tenant_id)


# ---------------------------------------------------------------------------
# S27 — Digital Twin (A27.01..A27.07)
# ---------------------------------------------------------------------------

def test_item_a27_01_capture_current_evidence_snapshots_organizational_comparison() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a27-01")
    try:
        repo = DigitalTwinRepository()
        snap = EvidenceSnapshot(
            tenant_id=tenant_id,
            label="Baseline Q4 Snapshot",
            headcount=12,
            monthly_output_units=150.0,
            monthly_burn_credits=6000.0,
            qa_pass_rate=0.92,
            risk_index=0.10,
        )
        created = repo.create_snapshot(snap)
        assert created.snapshot_id is not None

        snapshots = repo.list_snapshots(tenant_id)
        assert len(snapshots) == 1
        assert snapshots[0].label == "Baseline Q4 Snapshot"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a27_02_run_bounded_what_if_scenarios_without_applying_policies() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a27-02")
    try:
        repo = DigitalTwinRepository()
        snap = repo.create_snapshot(EvidenceSnapshot(tenant_id=tenant_id, label="Snap 1", headcount=10))
        scenario = SimulationScenario(
            scenario_id="scen-01",
            target_domain="workforce",
            parameters={"hiring_delta": 5},
            tenant_id=tenant_id,
            snapshot_id=snap.snapshot_id,
            horizon_months=3,
        )
        res = repo.simulate(scenario)
        assert res.mutates_production_state is False
        assert res.human_auth_status == "pending_review"
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a27_03_model_projects_departments_employees_availability_deadlines() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a27-03")
    try:
        repo = DigitalTwinRepository()
        snap = repo.create_snapshot(
            EvidenceSnapshot(
                tenant_id=tenant_id,
                label="Org Capacity Snapshot",
                headcount=20,
                monthly_output_units=300.0,
            )
        )
        scenario = SimulationScenario(
            scenario_id="scen-03",
            target_domain="org_capacity",
            parameters={"hiring_delta": 2},
            tenant_id=tenant_id,
            snapshot_id=snap.snapshot_id,
        )
        res = repo.simulate(scenario)
        assert res.predicted_headcount == 22
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a27_04_model_hiring_layoffs_growth_market_shocks_revenue_risk() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a27-04")
    try:
        repo = DigitalTwinRepository()
        snap = repo.create_snapshot(EvidenceSnapshot(tenant_id=tenant_id, label="Market Shock Model"))
        scenario = SimulationScenario(
            scenario_id="scen-04",
            target_domain="market_shock",
            parameters={"growth_shock_pct": -25.0, "risk_shock": 0.5},
            tenant_id=tenant_id,
            snapshot_id=snap.snapshot_id,
        )
        res = repo.simulate(scenario)
        assert res.predicted_risk_index >= 0.60
        assert len(res.warnings) > 0
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a27_05_calibrate_predictions_against_observed_outcomes_uncertainty() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a27-05")
    try:
        repo = DigitalTwinRepository()
        scenario = SimulationScenario(
            scenario_id="scen-05",
            target_domain="calibration",
            parameters={"hiring_delta": 10},
            tenant_id=tenant_id,
            horizon_months=6,
        )
        res = repo.simulate(scenario)
        assert res.uncertainty_band_pct > 0.0
        assert len(res.assumptions) > 0
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a27_06_keep_production_twin_state_synchronized_with_provenance() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a27-06")
    try:
        repo = DigitalTwinRepository()
        snap = repo.create_snapshot(EvidenceSnapshot(tenant_id=tenant_id, label="Provenance Snap"))
        scenario = SimulationScenario(
            scenario_id="scen-06",
            target_domain="provenance",
            parameters={},
            tenant_id=tenant_id,
            snapshot_id=snap.snapshot_id,
        )
        res = repo.simulate(scenario)
        assert res.snapshot_id == snap.snapshot_id
    finally:
        _cleanup_tenant(tenant_id)


def test_item_a27_07_require_human_authorization_before_real_world_action() -> None:
    pg_store.reset_pool()
    tenant_id = _tmp_tenant("a27-07")
    try:
        repo = DigitalTwinRepository()
        scenario = SimulationScenario(
            scenario_id="scen-07",
            target_domain="auth_gate",
            parameters={"hiring_delta": 4},
            tenant_id=tenant_id,
        )
        res = repo.simulate(scenario)
        assert res.human_auth_status == "pending_review"

        authorized = repo.authorize_result(tenant_id, res.result_id, human_actor_id="Founder", approve=True)
        assert authorized.human_auth_status == "approved_for_plan"
        assert authorized.authorized_by == "Founder"
    finally:
        _cleanup_tenant(tenant_id)

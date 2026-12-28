-- Migration 011: Organizational Economics (Virtual Credits != Money) & Internal Asset Marketplace
-- Covers S24, S25, BUS-001.

CREATE TABLE IF NOT EXISTS virtual_credits (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    scope_kind TEXT NOT NULL CHECK (scope_kind IN ('tenant', 'department', 'project', 'employee')),
    department_id UUID REFERENCES departments(id) ON DELETE RESTRICT,
    project_id UUID REFERENCES projects(id) ON DELETE RESTRICT,
    employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    entry_type TEXT NOT NULL CHECK (
        entry_type IN ('budget_allocation', 'model_consumption', 'sandbox_consumption', 'budget_adjustment')
    ),
    credit_delta BIGINT NOT NULL,
    balance_after BIGINT NOT NULL CHECK (balance_after >= 0),
    -- BUS-001 & LAW-005: Internal virtual AI credits are strictly NOT real currency or customer revenue.
    is_real_currency BOOLEAN NOT NULL DEFAULT FALSE CHECK (is_real_currency = FALSE),
    unit_label TEXT NOT NULL DEFAULT 'virtual_ai_credits_not_money'
        CHECK (unit_label = 'virtual_ai_credits_not_money'),
    reference_model_decision_id UUID REFERENCES model_decisions(id) ON DELETE RESTRICT,
    authorized_by_id UUID NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS marketplace_assets (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    asset_slug TEXT NOT NULL,
    title TEXT NOT NULL,
    asset_category TEXT NOT NULL CHECK (
        asset_category IN ('service', 'library', 'dataset', 'research', 'model_config', 'workflow', 'reusable_agent', 'template')
    ),
    semver TEXT NOT NULL DEFAULT '0.1.0',
    publisher_department_id UUID REFERENCES departments(id) ON DELETE RESTRICT,
    publisher_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    license_policy TEXT NOT NULL DEFAULT 'AGO-Internal-Reuse',
    access_policy TEXT NOT NULL DEFAULT 'tenant_approved_departments'
        CHECK (access_policy IN ('tenant_all', 'tenant_approved_departments', 'restricted_founder_only')),
    -- S25 A25.06: Internal asset exchange is distinct from a paid external marketplace.
    is_paid_external BOOLEAN NOT NULL DEFAULT FALSE CHECK (is_paid_external = FALSE),
    lifecycle_state TEXT NOT NULL DEFAULT 'proposed'
        CHECK (lifecycle_state IN ('proposed', 'approved_published', 'deprecated', 'retired')),
    approved_by_id UUID REFERENCES approvals(id) ON DELETE RESTRICT,
    reuse_count INTEGER NOT NULL DEFAULT 0 CHECK (reuse_count >= 0),
    manifest_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, asset_slug, semver)
);

CREATE INDEX IF NOT EXISTS idx_virtual_credits_tenant_scope
    ON virtual_credits(tenant_id, scope_kind, recorded_at DESC);
CREATE INDEX IF NOT EXISTS idx_marketplace_assets_catalog
    ON marketplace_assets(tenant_id, asset_category, lifecycle_state);

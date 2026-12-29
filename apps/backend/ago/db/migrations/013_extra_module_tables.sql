-- Migration 013: Additive tables for modules without a 1:1 table in 001..012
-- Covers: evolution (S26), psychology (S32), api_platform (S34), planning horizons (S23), analytics reports (S33).
-- Strictly additive; does not alter 001..012.

CREATE TABLE IF NOT EXISTS module_records (
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    module_name TEXT NOT NULL CHECK (
        module_name IN (
            'auth_rbac', 'org_os', 'brain', 'skills', 'workforce_manager',
            'planning', 'economics', 'marketplace', 'evolution', 'digital_twin',
            'calendar', 'knowledge_graph', 'memory', 'psychology', 'analytics',
            'outbox', 'api_platform', 'projects', 'ai', 'qa', 'github'
        )
    ),
    record_kind TEXT NOT NULL,
    record_id TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, module_name, record_kind, record_id)
);

CREATE INDEX IF NOT EXISTS idx_module_records_lookup
    ON module_records (tenant_id, module_name, record_kind, updated_at DESC);

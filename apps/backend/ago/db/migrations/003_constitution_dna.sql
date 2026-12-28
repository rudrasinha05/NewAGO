-- Migration 003: Corporate Constitution & Organizational DNA (S20, S29)
-- Enforces strict precedence: Corporate Constitution (priority 100) > Organizational DNA (priority <= 30).

CREATE TABLE IF NOT EXISTS constitution_dna (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    record_tier TEXT NOT NULL CHECK (
        record_tier IN ('corporate_constitution', 'organizational_dna', 'department_dna_override')
    ),
    precedence_rank SMALLINT NOT NULL CHECK (precedence_rank BETWEEN 10 AND 100),
    policy_key TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL CHECK (
        category IN (
            'fundamental_law',
            'separation_of_powers',
            'emergency_procedure',
            'mission_vision_values',
            'leadership_engineering_research',
            'communication_risk_docs',
            'hiring_promotion_quality'
        )
    ),
    policy_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_immutable BOOLEAN NOT NULL DEFAULT FALSE,
    scope_department_id UUID REFERENCES departments(id) ON DELETE RESTRICT,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    approved_by_founder_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    board_deliberation_id UUID REFERENCES board_deliberations(id) ON DELETE RESTRICT,
    effective_from TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    superseded_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- S29 A29.01 & S20 A20.07: DNA can never claim precedence >= Corporate Constitution (100).
    CONSTRAINT chk_constitution_precedence_rank CHECK (
        (record_tier = 'corporate_constitution' AND precedence_rank = 100 AND scope_department_id IS NULL)
        OR (record_tier = 'organizational_dna' AND precedence_rank = 30 AND scope_department_id IS NULL AND is_immutable = FALSE)
        OR (record_tier = 'department_dna_override' AND precedence_rank = 20 AND scope_department_id IS NOT NULL AND is_immutable = FALSE)
    ),
    UNIQUE (tenant_id, record_tier, policy_key, version)
);

CREATE INDEX IF NOT EXISTS idx_constitution_dna_active
    ON constitution_dna(tenant_id, precedence_rank DESC, policy_key)
    WHERE superseded_at IS NULL;

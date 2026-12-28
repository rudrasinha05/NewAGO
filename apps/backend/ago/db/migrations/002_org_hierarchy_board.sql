-- Migration 002: Organizational Hierarchy, Employees, 5-Seat Board & Revocable CEO Charter
-- Covers S21, S22, ORG-001..016, MGR-003..004.

CREATE TABLE IF NOT EXISTS departments (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    mission TEXT NOT NULL DEFAULT '',
    parent_department_id UUID REFERENCES departments(id) ON DELETE RESTRICT,
    head_employee_id UUID,
    virtual_credit_budget BIGINT NOT NULL DEFAULT 0 CHECK (virtual_credit_budget >= 0),
    operating_state TEXT NOT NULL DEFAULT 'active'
        CHECK (operating_state IN ('active', 'paused', 'maintenance', 'archived')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, code)
);

CREATE TABLE IF NOT EXISTS employees (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    department_id UUID REFERENCES departments(id) ON DELETE RESTRICT,
    employee_code TEXT NOT NULL,
    display_name TEXT NOT NULL,
    designation TEXT NOT NULL,
    hierarchy_tier TEXT NOT NULL CHECK (
        hierarchy_tier IN (
            'ceo',
            'department_head',
            'manager',
            'project_manager',
            'senior_specialist',
            'employee',
            'independent_qa',
            'founder_assistant'
        )
    ),
    reports_to_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    reports_to_founder_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    core_responsibilities JSONB NOT NULL DEFAULT '[]'::jsonb,
    extra_responsibilities JSONB NOT NULL DEFAULT '[]'::jsonb,
    skill_domains JSONB NOT NULL DEFAULT '[]'::jsonb,
    preferred_model TEXT,
    -- MGR-004: Founder Assistant is fixed and isolated from Workforce Manager assignment.
    is_founder_assistant BOOLEAN NOT NULL DEFAULT FALSE,
    assignable_by_workforce_manager BOOLEAN NOT NULL DEFAULT TRUE,
    -- S22 & VIS-006: Truthful persisted worker lifecycle state; never subjective consciousness.
    worker_state TEXT NOT NULL DEFAULT 'idle'
        CHECK (worker_state IN ('idle', 'proposed', 'waiting', 'running', 'failed', 'blocked', 'unknown')),
    active_project_id UUID,
    active_task_id UUID,
    workload_score NUMERIC(5, 2) NOT NULL DEFAULT 0.00 CHECK (workload_score >= 0 AND workload_score <= 100),
    stress_index NUMERIC(5, 2) NOT NULL DEFAULT 0.00 CHECK (stress_index >= 0 AND stress_index <= 100),
    confidence_score NUMERIC(5, 2) NOT NULL DEFAULT 50.00 CHECK (confidence_score >= 0 AND confidence_score <= 100),
    qa_pass_count INTEGER NOT NULL DEFAULT 0 CHECK (qa_pass_count >= 0),
    qa_fail_count INTEGER NOT NULL DEFAULT 0 CHECK (qa_fail_count >= 0),
    total_virtual_credits_used BIGINT NOT NULL DEFAULT 0 CHECK (total_virtual_credits_used >= 0),
    founder_approved_hierarchy BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, employee_code),
    CONSTRAINT chk_employees_no_self_report
        CHECK (reports_to_employee_id IS NULL OR reports_to_employee_id <> id),
    CONSTRAINT chk_founder_assistant_isolated
        CHECK (NOT is_founder_assistant OR (hierarchy_tier = 'founder_assistant' AND assignable_by_workforce_manager = FALSE))
);

CREATE TABLE IF NOT EXISTS board_seats (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    seat_number SMALLINT NOT NULL CHECK (seat_number BETWEEN 1 AND 5),
    seat_code TEXT NOT NULL CHECK (seat_code IN ('CEO', 'CTO', 'CFO', 'CISO', 'CQO')),
    seat_domain TEXT NOT NULL CHECK (seat_domain IN ('executive', 'technology', 'finance', 'risk', 'quality')),
    holder_employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    appointed_by_founder_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    has_runtime_privilege BOOLEAN NOT NULL DEFAULT FALSE CHECK (has_runtime_privilege = FALSE),
    veto_eligible_for_founder_override BOOLEAN NOT NULL DEFAULT TRUE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    appointed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, seat_number),
    UNIQUE (tenant_id, seat_code)
);

CREATE TABLE IF NOT EXISTS ceo_charters (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    ceo_employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    granted_by_founder_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    allowed_capabilities JSONB NOT NULL DEFAULT '[]'::jsonb,
    virtual_credit_cap BIGINT NOT NULL CHECK (virtual_credit_cap >= 0),
    valid_from TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    valid_until TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    revoked_by_founder_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    revocation_reason TEXT,
    CONSTRAINT chk_ceo_charter_term CHECK (valid_until > valid_from)
);

CREATE TABLE IF NOT EXISTS board_deliberations (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    subject_type TEXT NOT NULL CHECK (subject_type IN ('project_scope', 'stage_gate', 'dna_change', 'budget', 'amendment')),
    subject_id UUID NOT NULL,
    revision_attempt SMALLINT NOT NULL DEFAULT 1 CHECK (revision_attempt BETWEEN 1 AND 5),
    seat_votes JSONB NOT NULL DEFAULT '[]'::jsonb,
    consensus_outcome TEXT NOT NULL CHECK (consensus_outcome IN ('approved', 'denied', 'vetoed', 'founder_overridden')),
    denying_seats JSONB NOT NULL DEFAULT '[]'::jsonb,
    deny_reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
    founder_override_by_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    founder_override_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_departments_tenant ON departments(tenant_id);
CREATE INDEX IF NOT EXISTS idx_employees_tenant_hierarchy ON employees(tenant_id, hierarchy_tier, worker_state);
CREATE INDEX IF NOT EXISTS idx_employees_reports_to ON employees(tenant_id, reports_to_employee_id);
CREATE INDEX IF NOT EXISTS idx_board_seats_tenant ON board_seats(tenant_id);
CREATE INDEX IF NOT EXISTS idx_board_deliberations_subject ON board_deliberations(tenant_id, subject_type, subject_id);

-- Migration 012: Organizational Calendar & Digital Twin What-If Snapshots (S27, S30)

CREATE TABLE IF NOT EXISTS calendar_events (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    event_kind TEXT NOT NULL CHECK (
        event_kind IN (
            'working_hours',
            'holiday',
            'weekly_sprint',
            'quarterly_cycle',
            'budget_review',
            'performance_review',
            'maintenance_window',
            'incident_drill',
            'release_freeze',
            'simulation_cycle',
            'learning_cycle',
            'task_deadline'
        )
    ),
    visibility TEXT NOT NULL DEFAULT 'tenant_visible'
        CHECK (visibility IN ('tenant_visible', 'department_private', 'founder_private')),
    department_id UUID REFERENCES departments(id) ON DELETE RESTRICT,
    project_id UUID REFERENCES projects(id) ON DELETE RESTRICT,
    timezone_iana TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL,
    blocks_releases BOOLEAN NOT NULL DEFAULT FALSE,
    enforces_quiet_hours BOOLEAN NOT NULL DEFAULT FALSE,
    attendee_responses JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_calendar_events_window CHECK (ends_at > starts_at)
);

CREATE TABLE IF NOT EXISTS digital_twin_snapshots (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    snapshot_kind TEXT NOT NULL CHECK (
        snapshot_kind IN ('evidence_baseline', 'what_if_workforce', 'what_if_finance', 'what_if_risk', 'what_if_schedule')
    ),
    title TEXT NOT NULL,
    source_audit_sequence BIGINT,
    baseline_state_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    scenario_parameters_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    predicted_outcomes_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    uncertainty_bounds_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    -- S27 A27.02 & A27.07: Bounded what-if simulations never apply automatically without human authorization.
    applied_to_production BOOLEAN NOT NULL DEFAULT FALSE,
    authorized_for_action_by_founder_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    captured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_digital_twin_human_authorization CHECK (
        applied_to_production = FALSE OR authorized_for_action_by_founder_id IS NOT NULL
    )
);

CREATE INDEX IF NOT EXISTS idx_calendar_events_window
    ON calendar_events(tenant_id, starts_at, ends_at);
CREATE INDEX IF NOT EXISTS idx_digital_twin_snapshots_tenant
    ON digital_twin_snapshots(tenant_id, snapshot_kind, captured_at DESC);

-- Migration 010: Durable Transactional Outbox, Employee Notification Cursors & Tamper-Aware Audit Trail
-- Covers S08, S10 A10.03, ORG-014..015, VIS-009..011, ACC-138.

CREATE TABLE IF NOT EXISTS events_outbox (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    envelope_kind TEXT NOT NULL CHECK (
        envelope_kind IN ('command', 'event', 'query', 'notification', 'approval')
    ),
    -- ORG-015: Distinguish private manager reporting from tenant-visible company chat & domain events.
    channel_visibility TEXT NOT NULL DEFAULT 'domain_bus'
        CHECK (channel_visibility IN ('domain_bus', 'company_chat', 'private_manager_report', 'founder_alert')),
    source_context TEXT NOT NULL,
    target_context TEXT NOT NULL,
    topic TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    correlation_id TEXT NOT NULL,
    sender_actor_id UUID,
    recipient_manager_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    delivery_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (delivery_status IN ('pending', 'processing', 'delivered', 'retry_scheduled', 'dead_letter')),
    retry_count SMALLINT NOT NULL DEFAULT 0 CHECK (retry_count >= 0),
    max_retries SMALLINT NOT NULL DEFAULT 5 CHECK (max_retries BETWEEN 0 AND 20),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_error TEXT,
    delivered_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, idempotency_key),
    CONSTRAINT chk_private_manager_report_recipient CHECK (
        channel_visibility <> 'private_manager_report' OR recipient_manager_employee_id IS NOT NULL
    )
);

CREATE TABLE IF NOT EXISTS employee_work_events (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    project_id UUID REFERENCES projects(id) ON DELETE RESTRICT,
    task_id UUID REFERENCES tasks(id) ON DELETE RESTRICT,
    sequence_number BIGINT NOT NULL CHECK (sequence_number >= 1),
    event_category TEXT NOT NULL CHECK (
        event_category IN ('task_started', 'task_completed', 'blocker_reported', 'doubt_raised', 'module_done', 'phase_done', 'qa_verdict')
    ),
    popup_headline TEXT NOT NULL,
    acknowledged_by_founder_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (employee_id, sequence_number)
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    chain_sequence BIGINT NOT NULL CHECK (chain_sequence >= 1),
    actor_id UUID NOT NULL,
    actor_type TEXT NOT NULL CHECK (actor_type IN ('founder_user', 'ai_employee', 'system_guard')),
    bounded_context TEXT NOT NULL,
    action_code TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    evidence_redacted JSONB NOT NULL DEFAULT '{}'::jsonb,
    -- S10 A10.03: Tamper-aware cryptographic hash chain per tenant.
    prev_entry_sha256 CHAR(64) NOT NULL,
    entry_sha256 CHAR(64) NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, chain_sequence),
    UNIQUE (tenant_id, entry_sha256)
);

CREATE INDEX IF NOT EXISTS idx_events_outbox_pending
    ON events_outbox(delivery_status, next_attempt_at)
    WHERE delivery_status IN ('pending', 'retry_scheduled');
CREATE INDEX IF NOT EXISTS idx_employee_work_events_unread
    ON employee_work_events(tenant_id, employee_id, sequence_number DESC);
CREATE INDEX IF NOT EXISTS idx_audit_logs_tenant_seq
    ON audit_logs(tenant_id, chain_sequence DESC);

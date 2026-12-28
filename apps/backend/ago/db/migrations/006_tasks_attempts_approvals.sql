-- Migration 006: Dependency-Aware Tasks, Immutable Task Attempts & Hierarchy Approvals
-- Covers ORG-006..007, PROJ-004, PROJ-008..010, ACC-22, ACC-128, ACC-154, BDR-013.

CREATE TABLE IF NOT EXISTS tasks (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    stage_id UUID NOT NULL REFERENCES stages(id) ON DELETE RESTRICT,
    module_id UUID REFERENCES project_modules(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    depends_on_task_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    suggested_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    authorized_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    created_by_id UUID NOT NULL,
    task_state TEXT NOT NULL DEFAULT 'proposed'
        CHECK (task_state IN ('idle', 'proposed', 'waiting', 'running', 'failed', 'blocked', 'unknown', 'completed')),
    latest_failure_category TEXT NOT NULL DEFAULT 'none'
        CHECK (latest_failure_category IN (
            'none',
            'board_denial',
            'engineering_candidate_invalid',
            'qa_fail',
            'timeout',
            'credit_exhausted',
            'unstaffed',
            'unknown_outcome'
        )),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    matched_skill_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    priority SMALLINT NOT NULL DEFAULT 50 CHECK (priority BETWEEN 1 AND 100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- PROJ-004: Suggested assignee alone never allows running state without authorized_employee_id.
    CONSTRAINT chk_tasks_running_requires_authorized_worker
        CHECK (task_state NOT IN ('waiting', 'running', 'completed') OR authorized_employee_id IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS task_attempts (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    task_id UUID NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    attempt_number INTEGER NOT NULL CHECK (attempt_number >= 1),
    worker_employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    authorization_approval_id UUID,
    lease_owner TEXT,
    lease_expires_at TIMESTAMPTZ,
    attempt_status TEXT NOT NULL DEFAULT 'running'
        CHECK (attempt_status IN ('running', 'succeeded', 'failed', 'interrupted_unknown', 'cancelled')),
    failure_category TEXT NOT NULL DEFAULT 'none'
        CHECK (failure_category IN (
            'none',
            'board_denial',
            'engineering_candidate_invalid',
            'qa_fail',
            'timeout',
            'credit_exhausted',
            'unstaffed',
            'unknown_outcome'
        )),
    model_decision_id UUID,
    used_skill_slugs JSONB NOT NULL DEFAULT '[]'::jsonb,
    staged_artifact_digest CHAR(64),
    self_correction_used BOOLEAN NOT NULL DEFAULT FALSE,
    virtual_credits_spent INTEGER NOT NULL DEFAULT 0 CHECK (virtual_credits_spent >= 0),
    output_summary_redacted TEXT NOT NULL DEFAULT '',
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    UNIQUE (task_id, attempt_number)
);

CREATE TABLE IF NOT EXISTS approvals (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    target_type TEXT NOT NULL CHECK (
        target_type IN (
            'task_start',
            'stage_transition',
            'module_plan',
            'hierarchy_change',
            'employee_promotion',
            'skill_activation',
            'github_write',
            'product_release',
            'dna_update'
        )
    ),
    target_id UUID NOT NULL,
    hierarchy_step TEXT NOT NULL CHECK (
        hierarchy_step IN ('manager', 'project_manager', 'department_head', 'ceo', 'board', 'independent_qa', 'founder')
    ),
    requested_by_id UUID NOT NULL,
    approver_id UUID NOT NULL,
    approver_kind TEXT NOT NULL CHECK (approver_kind IN ('founder_user', 'ai_employee')),
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'denied', 'escalated', 'revoked')),
    rationale TEXT NOT NULL CHECK (length(trim(rationale)) >= 3),
    scope_constraints JSONB NOT NULL DEFAULT '{}'::jsonb,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- BDR-013 & A10.02: Self-approval is structurally impossible at the database layer.
    CONSTRAINT chk_approvals_no_self_approval CHECK (requested_by_id <> approver_id)
);

CREATE INDEX IF NOT EXISTS idx_tasks_project_state ON tasks(tenant_id, project_id, task_state);
CREATE INDEX IF NOT EXISTS idx_tasks_worker_running ON tasks(tenant_id, authorized_employee_id) WHERE task_state = 'running';
CREATE INDEX IF NOT EXISTS idx_task_attempts_task ON task_attempts(task_id, attempt_number DESC);
CREATE INDEX IF NOT EXISTS idx_approvals_target ON approvals(tenant_id, target_type, target_id);

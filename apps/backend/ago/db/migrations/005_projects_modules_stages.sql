-- Migration 005: Multi-Project Portfolio, Prototype+Integration Modules & Ordered Stages
-- Covers FND-001..008, PROJ-001..017.

CREATE TABLE IF NOT EXISTS projects (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    founder_brief TEXT NOT NULL,
    created_by_founder_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    pm_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    backup_pm_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    pm_selection_rationale TEXT,
    handover_context_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    -- PROJ-013: Separate statuses for development, review, release, maintenance, and commercial results.
    development_status TEXT NOT NULL DEFAULT 'queued'
        CHECK (development_status IN (
            'queued',
            'requirement_analysis',
            'module_planning',
            'awaiting_founder_plan_approval',
            'prototype_in_progress',
            'module_integration_in_progress',
            'full_regression',
            'founder_needed',
            'completed',
            'paused'
        )),
    review_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (review_status IN ('pending', 'in_board_review', 'board_approved', 'board_denied', 'qa_verified')),
    release_status TEXT NOT NULL DEFAULT 'not_released'
        CHECK (release_status IN ('not_released', 'not_verified', 'draft_pr_ready', 'released', 'rolled_back')),
    maintenance_status TEXT NOT NULL DEFAULT 'inactive'
        CHECK (maintenance_status IN ('inactive', 'monitoring', 'repair_in_progress', 'retired')),
    verified_commercial_revenue_cents BIGINT NOT NULL DEFAULT 0 CHECK (verified_commercial_revenue_cents >= 0),
    module_plan_approved_by_founder_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    module_plan_approved_at TIMESTAMPTZ,
    prototype_verified BOOLEAN NOT NULL DEFAULT FALSE,
    integrated_files_manifest JSONB NOT NULL DEFAULT '{}'::jsonb,
    virtual_credit_budget BIGINT NOT NULL DEFAULT 0 CHECK (virtual_credit_budget >= 0),
    virtual_credits_spent BIGINT NOT NULL DEFAULT 0 CHECK (virtual_credits_spent >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, slug),
    CONSTRAINT chk_projects_distinct_backup_pm
        CHECK (backup_pm_employee_id IS NULL OR backup_pm_employee_id <> pm_employee_id)
);

CREATE TABLE IF NOT EXISTS project_modules (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    module_code TEXT NOT NULL,
    sequence_order INTEGER NOT NULL CHECK (sequence_order >= 0),
    is_prototype BOOLEAN NOT NULL DEFAULT FALSE,
    priority_tier TEXT NOT NULL DEFAULT 'P0' CHECK (priority_tier IN ('P0', 'P1', 'P2')),
    title TEXT NOT NULL,
    specification TEXT NOT NULL,
    owned_file_paths JSONB NOT NULL DEFAULT '[]'::jsonb,
    test_file_paths JSONB NOT NULL DEFAULT '[]'::jsonb,
    module_status TEXT NOT NULL DEFAULT 'planned'
        CHECK (module_status IN (
            'planned',
            'approved',
            'developing',
            'testing',
            'qa_review',
            'integrated',
            'failed_qa',
            'regression_blocked'
        )),
    candidate_source_sha256 CHAR(64),
    integrated_version INTEGER,
    qa_passed BOOLEAN NOT NULL DEFAULT FALSE,
    regression_passed BOOLEAN NOT NULL DEFAULT FALSE,
    integrated_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, module_code),
    UNIQUE (project_id, sequence_order),
    -- PROJ-014 & PROJ-016: No shortcut around QA + regression before module integration.
    CONSTRAINT chk_module_integration_requires_qa_and_regression
        CHECK (module_status <> 'integrated' OR (qa_passed = TRUE AND regression_passed = TRUE AND candidate_source_sha256 IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS stages (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    stage_code TEXT NOT NULL CHECK (
        stage_code IN ('discovery', 'architecture', 'implementation', 'quality', 'release')
    ),
    stage_order SMALLINT NOT NULL CHECK (stage_order BETWEEN 1 AND 5),
    depends_on_stage_id UUID REFERENCES stages(id) ON DELETE RESTRICT,
    owner_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    qa_reviewer_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    stage_status TEXT NOT NULL DEFAULT 'locked'
        CHECK (stage_status IN ('locked', 'ready', 'in_progress', 'awaiting_qa', 'qa_failed', 'passed', 'blocked')),
    recorded_run_count INTEGER NOT NULL DEFAULT 0 CHECK (recorded_run_count >= 0),
    latest_qa_verdict TEXT CHECK (latest_qa_verdict IN ('pass', 'fail')),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, stage_code),
    UNIQUE (project_id, stage_order),
    -- PROJ-011 & BDR-013: Stage never passes without a recorded run, QA pass, and distinct reviewer.
    CONSTRAINT chk_stages_independent_qa
        CHECK (qa_reviewer_employee_id IS NULL OR owner_employee_id IS NULL OR qa_reviewer_employee_id <> owner_employee_id),
    CONSTRAINT chk_stages_passed_requires_evidence
        CHECK (stage_status <> 'passed' OR (recorded_run_count >= 1 AND latest_qa_verdict = 'pass'))
);

CREATE INDEX IF NOT EXISTS idx_projects_tenant_status ON projects(tenant_id, development_status);
CREATE INDEX IF NOT EXISTS idx_project_modules_project_seq ON project_modules(project_id, sequence_order);
CREATE INDEX IF NOT EXISTS idx_stages_project_order ON stages(project_id, stage_order);

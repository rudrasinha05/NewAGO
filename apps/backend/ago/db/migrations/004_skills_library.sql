-- Migration 004: Company Brain 21-Domain Sourced Skill Library & Skill Gaps (SKL-001..005)

CREATE TABLE IF NOT EXISTS skills (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    skill_slug TEXT NOT NULL,
    title TEXT NOT NULL,
    domain_area TEXT NOT NULL CHECK (
        domain_area IN (
            'software_development',
            'design',
            'graphics',
            'product',
            'project_management',
            'qa',
            'data',
            'ai',
            'business',
            'opportunity_finding',
            'marketing',
            'sales',
            'finance',
            'legal',
            'hr',
            'operations',
            'research',
            'writing',
            'education',
            'communication',
            'politics_and_public_policy'
        )
    ),
    guide_markdown TEXT NOT NULL CHECK (length(trim(guide_markdown)) >= 20),
    -- SKL-004: Every skill keeps its source, license, and attribution.
    source_origin TEXT NOT NULL DEFAULT 'ago_original',
    source_url TEXT,
    license_spdx TEXT NOT NULL DEFAULT 'AGO-Internal-1.0',
    attribution_notice TEXT NOT NULL DEFAULT 'AGO Original Guide',
    drafted_by_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    approved_by_ceo_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    retired_by_founder_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    lifecycle_status TEXT NOT NULL DEFAULT 'draft'
        CHECK (lifecycle_status IN ('draft', 'active', 'denied', 'retired')),
    times_used INTEGER NOT NULL DEFAULT 0 CHECK (times_used >= 0),
    qa_pass_uses INTEGER NOT NULL DEFAULT 0 CHECK (qa_pass_uses >= 0),
    qa_fail_uses INTEGER NOT NULL DEFAULT 0 CHECK (qa_fail_uses >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, skill_slug),
    -- SKL-003: AI-drafted skills join active Brain only after CEO approval (or built-in AGO original).
    CONSTRAINT chk_skills_active_requires_approval CHECK (
        lifecycle_status <> 'active'
        OR source_origin = 'ago_original'
        OR approved_by_ceo_employee_id IS NOT NULL
    )
);

CREATE TABLE IF NOT EXISTS skill_gaps (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    detected_in_project_id UUID,
    detected_in_task_id UUID,
    requested_domain_area TEXT NOT NULL,
    missing_capability_summary TEXT NOT NULL,
    draft_skill_id UUID REFERENCES skills(id) ON DELETE RESTRICT,
    assigned_drafter_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    reviewed_by_ceo_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    gap_status TEXT NOT NULL DEFAULT 'open'
        CHECK (gap_status IN ('open', 'drafted', 'ceo_approved', 'ceo_denied', 'resolved')),
    ceo_decision_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_skills_tenant_domain_status ON skills(tenant_id, domain_area, lifecycle_status);
CREATE INDEX IF NOT EXISTS idx_skill_gaps_tenant_status ON skill_gaps(tenant_id, gap_status);

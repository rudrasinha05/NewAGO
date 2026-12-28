-- Migration 008: Governed GitHub Repository Bindings, Versioned Releases & Bug Lifecycle
-- Covers GIT-001..009, ACC-92, ACC-97..98, ACC-147..148, ACC-160, BUS-005.

CREATE TABLE IF NOT EXISTS github_bindings (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    project_id UUID NOT NULL UNIQUE REFERENCES projects(id) ON DELETE RESTRICT,
    repo_owner TEXT NOT NULL,
    repo_name TEXT NOT NULL,
    repo_visibility TEXT NOT NULL DEFAULT 'private' CHECK (repo_visibility IN ('private', 'internal', 'public')),
    target_branch TEXT NOT NULL DEFAULT 'develop' CHECK (target_branch <> 'main'),
    credential_binding_ref TEXT,
    -- GIT-007 & GIT-009: Honest verification tracking; human pushes != AGO-origin delivery.
    verification_state TEXT NOT NULL DEFAULT 'not_verified'
        CHECK (verification_state IN ('not_verified', 'bound_unpushed', 'commit_verified', 'ci_green', 'draft_pr_open', 'uncertain_needs_reconcile')),
    last_expected_parent_sha CHAR(40),
    last_ago_commit_sha CHAR(40),
    is_ago_origin_write BOOLEAN NOT NULL DEFAULT FALSE,
    required_ci_checks JSONB NOT NULL DEFAULT '[]'::jsonb,
    ci_verified_on_sha CHAR(40),
    draft_pr_number INTEGER CHECK (draft_pr_number IS NULL OR draft_pr_number > 0),
    draft_pr_url TEXT,
    auto_merge_enabled BOOLEAN NOT NULL DEFAULT FALSE CHECK (auto_merge_enabled = FALSE),
    approved_by_id UUID REFERENCES approvals(id) ON DELETE RESTRICT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- GIT-004 & GIT-005: Draft PR requires verified CI on the exact AGO commit SHA.
    CONSTRAINT chk_github_draft_pr_requires_ci_sha CHECK (
        verification_state <> 'draft_pr_open'
        OR (last_ago_commit_sha IS NOT NULL AND ci_verified_on_sha = last_ago_commit_sha AND draft_pr_number IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS releases (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    semver TEXT NOT NULL CHECK (semver ~ '^[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9.-]+)?$'),
    artifact_sha256 CHAR(64) NOT NULL,
    git_commit_sha CHAR(40),
    qa_run_id UUID NOT NULL REFERENCES qa_runs(id) ON DELETE RESTRICT,
    rollback_target_semver TEXT,
    rollback_instructions TEXT NOT NULL CHECK (length(trim(rollback_instructions)) >= 10),
    release_state TEXT NOT NULL DEFAULT 'candidate'
        CHECK (release_state IN ('candidate', 'founder_accepted', 'released', 'rolled_back')),
    founder_accepted_by_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    founder_accepted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, semver),
    -- ACC-160: Release requires explicit human Founder acceptance decision.
    CONSTRAINT chk_releases_founder_signoff CHECK (
        release_state NOT IN ('founder_accepted', 'released') OR founder_accepted_by_id IS NOT NULL
    )
);

CREATE TABLE IF NOT EXISTS bugs (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    release_id UUID REFERENCES releases(id) ON DELETE RESTRICT,
    failing_qa_run_id UUID REFERENCES qa_runs(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'medium' CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    diagnosis_summary TEXT NOT NULL DEFAULT '',
    -- QA-005 & ACC-97: Source-only repair without rewriting original tests.
    original_test_digest_sha256 CHAR(64),
    repaired_test_digest_sha256 CHAR(64),
    repaired_source_sha256 CHAR(64),
    retest_qa_run_id UUID REFERENCES qa_runs(id) ON DELETE RESTRICT,
    bug_status TEXT NOT NULL DEFAULT 'open'
        CHECK (bug_status IN ('open', 'diagnosing', 'repair_staged', 'retested_verified', 'wont_fix')),
    assigned_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ,
    CONSTRAINT chk_bugs_source_only_repair_preserves_tests CHECK (
        original_test_digest_sha256 IS NULL
        OR repaired_test_digest_sha256 IS NULL
        OR original_test_digest_sha256 = repaired_test_digest_sha256
    )
);

CREATE INDEX IF NOT EXISTS idx_github_bindings_tenant ON github_bindings(tenant_id, verification_state);
CREATE INDEX IF NOT EXISTS idx_releases_project ON releases(tenant_id, project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_bugs_project_status ON bugs(tenant_id, project_id, bug_status);

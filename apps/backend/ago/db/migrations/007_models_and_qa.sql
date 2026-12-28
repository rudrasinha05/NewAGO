-- Migration 007: Multi-Provider AI Connectors, Workforce Manager Model Routing & Isolated Docker QA
-- Covers AI-001..012, MGR-002, QA-001..007.

CREATE TABLE IF NOT EXISTS model_providers (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    provider_code TEXT NOT NULL CHECK (
        provider_code IN ('ollama', 'openai', 'gemini', 'claude', 'groq')
    ),
    model_name TEXT NOT NULL,
    endpoint_url TEXT NOT NULL,
    is_local_free BOOLEAN NOT NULL DEFAULT FALSE,
    supports_json_schema BOOLEAN NOT NULL DEFAULT TRUE,
    -- ACC-10 & AI-002: Never store raw plaintext API keys in queryable receipts; consumer quota != balance.
    credential_ref TEXT,
    key_fingerprint_redacted TEXT,
    monthly_call_limit INTEGER NOT NULL DEFAULT 0 CHECK (monthly_call_limit >= 0),
    monthly_calls_used INTEGER NOT NULL DEFAULT 0 CHECK (monthly_calls_used >= 0),
    virtual_credits_per_call INTEGER NOT NULL DEFAULT 1 CHECK (virtual_credits_per_call >= 0),
    timeout_seconds INTEGER NOT NULL DEFAULT 120 CHECK (timeout_seconds BETWEEN 5 AND 1800),
    max_context_tokens INTEGER NOT NULL DEFAULT 8192 CHECK (max_context_tokens >= 512),
    last_verified_at TIMESTAMPTZ,
    is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    configured_by_founder_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, provider_code, model_name),
    CONSTRAINT chk_model_monthly_cap CHECK (monthly_call_limit = 0 OR monthly_calls_used <= monthly_call_limit)
);

CREATE TABLE IF NOT EXISTS model_decisions (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    project_id UUID REFERENCES projects(id) ON DELETE RESTRICT,
    task_id UUID REFERENCES tasks(id) ON DELETE RESTRICT,
    worker_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    work_category TEXT NOT NULL CHECK (
        work_category IN ('code_authoring', 'qa_review', 'board_deliberation', 'planning', 'short_work', 'founder_assistant')
    ),
    selected_provider_id UUID NOT NULL REFERENCES model_providers(id) ON DELETE RESTRICT,
    fallback_provider_id UUID REFERENCES model_providers(id) ON DELETE RESTRICT,
    used_fallback BOOLEAN NOT NULL DEFAULT FALSE,
    manager_routing_reason TEXT NOT NULL CHECK (length(trim(manager_routing_reason)) >= 5),
    prompt_tokens INTEGER NOT NULL DEFAULT 0 CHECK (prompt_tokens >= 0),
    completion_tokens INTEGER NOT NULL DEFAULT 0 CHECK (completion_tokens >= 0),
    latency_ms INTEGER NOT NULL DEFAULT 0 CHECK (latency_ms >= 0),
    virtual_credits_charged INTEGER NOT NULL DEFAULT 0 CHECK (virtual_credits_charged >= 0),
    device_evidence TEXT NOT NULL DEFAULT 'unspecified',
    receipt_sha256 CHAR(64) NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS qa_runs (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    stage_id UUID REFERENCES stages(id) ON DELETE RESTRICT,
    module_id UUID REFERENCES project_modules(id) ON DELETE RESTRICT,
    task_attempt_id UUID REFERENCES task_attempts(id) ON DELETE RESTRICT,
    qa_kind TEXT NOT NULL CHECK (
        qa_kind IN ('isolated_docker_tests', 'independent_ai_stage_qa', 'full_regression', 'human_release_qa')
    ),
    author_employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    reviewer_id UUID NOT NULL,
    candidate_source_sha256 CHAR(64) NOT NULL,
    test_digest_sha256 CHAR(64),
    -- QA-002: Non-root user 65534, --network none, --read-only, bounded resources.
    container_image TEXT NOT NULL DEFAULT 'python:3.11-slim',
    sandbox_uid INTEGER NOT NULL DEFAULT 65534,
    network_disabled BOOLEAN NOT NULL DEFAULT TRUE,
    readonly_rootfs BOOLEAN NOT NULL DEFAULT TRUE,
    memory_limit_mb INTEGER NOT NULL DEFAULT 256 CHECK (memory_limit_mb BETWEEN 32 AND 4096),
    cpu_limit NUMERIC(4, 2) NOT NULL DEFAULT 1.00 CHECK (cpu_limit > 0 AND cpu_limit <= 8.00),
    pids_limit INTEGER NOT NULL DEFAULT 64 CHECK (pids_limit BETWEEN 8 AND 512),
    executed_test_count INTEGER NOT NULL DEFAULT 0 CHECK (executed_test_count >= 0),
    passed_test_count INTEGER NOT NULL DEFAULT 0 CHECK (passed_test_count >= 0),
    failed_test_count INTEGER NOT NULL DEFAULT 0 CHECK (failed_test_count >= 0),
    timed_out BOOLEAN NOT NULL DEFAULT FALSE,
    verdict TEXT NOT NULL CHECK (verdict IN ('passed', 'failed', 'error', 'blocked')),
    failure_category TEXT NOT NULL DEFAULT 'none',
    evidence_log_redacted TEXT NOT NULL DEFAULT '',
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    -- BDR-013: QA reviewer cannot be the candidate author.
    CONSTRAINT chk_qa_runs_independent_reviewer CHECK (author_employee_id <> reviewer_id),
    -- QA-002 & QA-003: Zero-test runs, timeouts, root containers, or network-enabled runs NEVER pass!
    CONSTRAINT chk_qa_runs_no_zero_test_or_unsafe_pass CHECK (
        verdict <> 'passed'
        OR (
            executed_test_count > 0
            AND failed_test_count = 0
            AND timed_out = FALSE
            AND (
                qa_kind <> 'isolated_docker_tests'
                OR (sandbox_uid <> 0 AND network_disabled = TRUE AND readonly_rootfs = TRUE)
            )
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_model_providers_tenant ON model_providers(tenant_id, is_enabled);
CREATE INDEX IF NOT EXISTS idx_model_decisions_project ON model_decisions(tenant_id, project_id, decided_at DESC);
CREATE INDEX IF NOT EXISTS idx_qa_runs_project_verdict ON qa_runs(tenant_id, project_id, verdict);

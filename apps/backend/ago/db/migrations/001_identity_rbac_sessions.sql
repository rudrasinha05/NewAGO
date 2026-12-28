-- Migration 001: Identity, Multi-Tenancy, RBAC & Signed Sessions (S03, S05, S07, S10)
-- Additive schema only; zero seed/mock rows inserted (LOC-003, LOC-010).

CREATE TABLE IF NOT EXISTS tenants (
    id UUID PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE CHECK (length(trim(slug)) >= 2),
    display_name TEXT NOT NULL CHECK (length(trim(display_name)) >= 2),
    operating_mode TEXT NOT NULL DEFAULT 'normal'
        CHECK (operating_mode IN ('normal', 'maintenance', 'emergency_paused')),
    data_retention_days INTEGER NOT NULL DEFAULT 365 CHECK (data_retention_days >= 30),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    email TEXT NOT NULL CHECK (position('@' IN email) > 1),
    display_name TEXT NOT NULL,
    principal_kind TEXT NOT NULL DEFAULT 'founder'
        CHECK (principal_kind IN ('founder', 'human_reviewer', 'service_principal')),
    password_hash TEXT NOT NULL,
    mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, email)
);

CREATE TABLE IF NOT EXISTS rbac (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    principal_id UUID NOT NULL,
    principal_type TEXT NOT NULL CHECK (principal_type IN ('user', 'employee', 'api_client')),
    role_code TEXT NOT NULL CHECK (
        role_code IN (
            'founder',
            'board_seat',
            'ceo',
            'cto',
            'cfo',
            'ciso',
            'cqo',
            'department_head',
            'project_manager',
            'manager',
            'independent_qa',
            'employee',
            'founder_assistant',
            'readonly_auditor'
        )
    ),
    permission_scopes JSONB NOT NULL DEFAULT '[]'::jsonb,
    granted_by_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    grants_runtime_execution BOOLEAN NOT NULL DEFAULT TRUE,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- ORG-003: Board seat appointments never grant runtime execution privilege.
    CONSTRAINT chk_rbac_board_no_runtime_exec
        CHECK (role_code <> 'board_seat' OR grants_runtime_execution = FALSE)
);

CREATE TABLE IF NOT EXISTS sessions (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    token_sha256 CHAR(64) NOT NULL UNIQUE,
    csrf_nonce CHAR(32) NOT NULL,
    client_ip TEXT NOT NULL DEFAULT '127.0.0.1',
    user_agent TEXT NOT NULL DEFAULT '',
    issued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    revocation_reason TEXT,
    CONSTRAINT chk_sessions_valid_window CHECK (expires_at > issued_at)
);

CREATE INDEX IF NOT EXISTS idx_users_tenant_id ON users(tenant_id);
CREATE INDEX IF NOT EXISTS idx_rbac_tenant_principal ON rbac(tenant_id, principal_id) WHERE revoked_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_sessions_tenant_user_active ON sessions(tenant_id, user_id, expires_at) WHERE revoked_at IS NULL;

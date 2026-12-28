-- Migration 009: Scoped Memory Architecture & Enterprise Knowledge Graph (S07 A07.04/07.05, S09, S31)

CREATE TABLE IF NOT EXISTS memory_records (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    memory_scope TEXT NOT NULL CHECK (
        memory_scope IN ('employee', 'department', 'project', 'company')
    ),
    memory_tier TEXT NOT NULL CHECK (
        memory_tier IN ('short_term', 'episodic', 'semantic_consolidated')
    ),
    owner_employee_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    department_id UUID REFERENCES departments(id) ON DELETE RESTRICT,
    project_id UUID REFERENCES projects(id) ON DELETE RESTRICT,
    content_redacted TEXT NOT NULL,
    summary_text TEXT NOT NULL DEFAULT '',
    -- S07 A07.05 & S09 A09.04: Vector embedding payload (JSON float vector portable across all PG installs).
    embedding_model TEXT NOT NULL DEFAULT 'local-bge-small',
    embedding_dimensions SMALLINT NOT NULL DEFAULT 384 CHECK (embedding_dimensions BETWEEN 8 AND 4096),
    embedding_vector JSONB NOT NULL DEFAULT '[]'::jsonb,
    provenance_source_type TEXT NOT NULL CHECK (
        provenance_source_type IN ('task_attempt', 'qa_run', 'board_deliberation', 'skill_guide', 'founder_note', 'consolidation')
    ),
    provenance_source_id UUID,
    privacy_classification TEXT NOT NULL DEFAULT 'internal'
        CHECK (privacy_classification IN ('public', 'internal', 'confidential_project', 'founder_private')),
    retention_expires_at TIMESTAMPTZ,
    forgotten_at TIMESTAMPTZ,
    superseded_by_memory_id UUID REFERENCES memory_records(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS knowledge_nodes (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    node_kind TEXT NOT NULL CHECK (
        node_kind IN (
            'fact',
            'policy',
            'artifact',
            'decision',
            'person',
            'department',
            'project',
            'customer',
            'product',
            'asset',
            'workflow',
            'research',
            'model',
            'skill',
            'tool',
            'incident',
            'document'
        )
    ),
    canonical_key TEXT NOT NULL,
    label TEXT NOT NULL,
    properties JSONB NOT NULL DEFAULT '{}'::jsonb,
    verified_by_id UUID,
    is_independently_verified BOOLEAN NOT NULL DEFAULT FALSE,
    provenance_memory_id UUID REFERENCES memory_records(id) ON DELETE RESTRICT,
    provenance_audit_id UUID,
    acl_allowed_roles JSONB NOT NULL DEFAULT '["founder", "ceo"]'::jsonb,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, node_kind, canonical_key)
);

CREATE TABLE IF NOT EXISTS knowledge_edges (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    source_node_id UUID NOT NULL REFERENCES knowledge_nodes(id) ON DELETE RESTRICT,
    target_node_id UUID NOT NULL REFERENCES knowledge_nodes(id) ON DELETE RESTRICT,
    -- S31 A31.02: Strictly bounded typed relationships.
    relation_type TEXT NOT NULL CHECK (
        relation_type IN ('supports', 'contradicts', 'depends_on', 'references')
    ),
    confidence NUMERIC(4, 3) NOT NULL DEFAULT 1.000 CHECK (confidence >= 0 AND confidence <= 1),
    evidence_ref TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_knowledge_edges_no_self_loop CHECK (source_node_id <> target_node_id),
    UNIQUE (tenant_id, source_node_id, target_node_id, relation_type)
);

CREATE INDEX IF NOT EXISTS idx_memory_records_scope ON memory_records(tenant_id, memory_scope, memory_tier) WHERE forgotten_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_knowledge_nodes_kind ON knowledge_nodes(tenant_id, node_kind) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_knowledge_edges_traversal ON knowledge_edges(tenant_id, source_node_id, relation_type) WHERE deleted_at IS NULL;

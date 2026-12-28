# AGO Planned Service Extraction Boundaries (`S04 A04.04`, `S05 A05.06`, `S14 A14.05`)

AGO operates localhost-first as a governed modular monolith (`apps/backend/ago`) with explicit DDD bounded contexts (`ago.domain.contexts`) and extraction contracts (`ago.domain.contracts.PLANNED_SERVICE_CONTRACTS`).

Each directory under `/services` defines the versioned synchronous REST prefix, asynchronous `events_outbox` command/event topics, and exclusive PostgreSQL table ownership for future extraction (PH-11 deferred while localhost-only):

- `brain-gateway`: Corporate Constitution, Organizational DNA, 5-Seat Board & 21-Domain Skill Library.
- `workforce-orchestrator`: Organizational OS, Hierarchy, Workforce Manager & Multi-Project Pipeline.
- `sandbox-runner`: Multi-Provider AI Authoring & Isolated Non-Root Docker Test Execution.
- `knowledge-memory`: Scoped Episodic/Semantic Memory & Enterprise Knowledge Graph.
- `delivery-github`: Governed Exact-Parent GitHub Adapter, Versioning, Releases & Bug Lifecycle.
- `digital-twin`: Evidence Snapshots, Bounded What-If Simulations, Calendar & Tamper-Aware Audit.

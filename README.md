# NewAGO — Autonomous Governed Organization OS (S01–S34)

NewAGO is an enterprise-grade Autonomous Governed Organization Operating System built around Domain-Driven Design (DDD), 9-job AI workforce orchestration, strict cryptographic schema validations, and multi-workspace executive console interfaces.

---

## Architecture Overview (S01–S34)

NewAGO implements a rigorous 34-section architectural specification:
- **Core Layers (S01–S03)**: Presentation, Application, Domain, Infrastructure, and Shared layers with strict unidirectional dependency enforcement.
- **Organization OS & Brain (S05–S20)**: Multi-departmental council governance, stateful digital twins, memory graphs, and reasoning loops.
- **AI Employees & Sandbox (S09–S15)**: Governed AI roles (authoring, review, validation, execution) with isolated sandbox runs and redaction policies.
- **Platform Operations (S29–S34)**: Guarded startup preflights (`start_ago.py`, `doctor.py`), SHA-256 integrity-manifest backups (`backup_db.py`, `restore_db.py`), and non-root production hardening.

---

## Directory Layout

```text
NewAGO/
├── apps/
│   ├── backend/          # FastAPI backend (Python 3.12, DDD architecture, Dockerfile)
│   └── web/              # Next.js 15 Executive Console (@ago/web, Dockerfile, 3D Brain)
├── packages/
│   ├── sdk/              # Shared TypeScript domain contracts & typed API client (@ago/sdk)
│   └── ui/               # Shared WCAG 2.1 AA accessible React design system (@ago/ui)
├── services/             # Independent micro-services (brain-gateway, workforce-orchestrator, etc.)
├── scripts/              # Operational scripts (start_ago.py, doctor.py, backup_db.py, restore_db.py)
├── docs/                 # Master checklist & operator guide
└── docker-compose.yml    # Local multi-service orchestration (Postgres, Backend, Web)
```

---

## Local Quick-Start

### 1. Prerequisites
- Python 3.12+
- Node.js 22+ & pnpm 9+
- Docker & Docker Compose (optional for containerized runs)

### 2. Backend Quick-Start
```bash
# Install backend dependencies in editable mode
pip install -e apps/backend[dev]

# Run preflight diagnostics
python3 scripts/doctor.py

# Start backend on loopback (guarded mode)
python3 scripts/start_ago.py --host 127.0.0.1 --port 8000
```

### 3. Frontend Console Quick-Start
```bash
# Install root/workspace dependencies
pnpm install

# Run web development server
pnpm dev:web
```

### 4. Docker Compose Quick-Start
```bash
# Validate docker compose configuration
docker compose config --quiet

# Start local stack (Postgres, Backend, Web)
docker compose --profile preview up --build
```

---

## Verified Automated Check Commands

Run the platform verification suites:
```bash
# Architecture policy check
python3 check_backend_architecture.py

# Database migration verification & checksum checks
PYTHONPATH=apps/backend python3 -m ago.db.migrations --verify-checksums

# Preflight system doctor check
python3 scripts/doctor.py

# Backend unit & integration tests
pytest apps/backend/tests
```

---

## Honest Status & Gate Requirements

While NewAGO's architecture, domain logic, DB migrations, doctor diagnostics, and container configurations are fully implemented and checked:
1. **Live PostgreSQL**: Required for live database migrations, session persistence, and full API operations.
2. **Local Ollama / LLM Models**: Required for autonomous AI code generation and employee execution loops (e.g. `qwen2.5-coder`).
3. **GitHub Personal Access Token**: Required for live GitHub delivery adapters, draft PR creation, and CI proof generation.

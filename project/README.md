# Solution Repository Platform — Backend

> **Enterprise-grade internal platform** for submitting, validating, reviewing, and discovering reusable code solutions.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Tech Stack](#tech-stack)
3. [ER Diagram](#er-diagram)
4. [Project Layout](#project-layout)
5. [Quick Start (Docker Compose)](#quick-start-docker-compose)
6. [Local Development](#local-development)
7. [Configuration](#configuration)
8. [Database Migrations](#database-migrations)
9. [Seeding](#seeding)
10. [API Reference](#api-reference)
11. [Authentication Flow](#authentication-flow)
12. [Validation Pipeline](#validation-pipeline)
13. [Search (Hybrid)](#search-hybrid)
14. [Background Jobs](#background-jobs)
15. [Security Measures](#security-measures)
16. [Testing](#testing)
17. [Makefile Commands](#makefile-commands)
18. [Production Deployment Notes](#production-deployment-notes)

---

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────────────┐
│                         FastAPI Application                         │
│  ┌───────┐ ┌──────────┐ ┌────────┐ ┌───────┐ ┌─────┐              │
│  │ Auth  │ │Solutions │ │ Expert │ │ Admin │ │ Ops │   Routers     │
│  └───┬───┘ └────┬─────┘ └───┬────┘ └───┬───┘ └──┬──┘              │
│      │          │            │          │        │                  │
│  ┌───▼──────────▼────────────▼──────────▼────────▼───┐             │
│  │                  Service Layer                     │             │
│  │  Ingestion · Sandbox · Security · Embeddings       │             │
│  │  Expert Assignment · Git Ops · Search · Notify     │             │
│  └──────────────────────┬────────────────────────────┘             │
│                         │                                           │
│  ┌──────────────────────▼────────────────────────────┐             │
│  │        LangGraph Validation Pipeline              │             │
│  │  file_validator → env_check → structure →         │             │
│  │  security_scan → dedup → execution →              │             │
│  │  domain_detect → expert_assign → persist          │             │
│  └───────────────────────────────────────────────────┘             │
└──────────────────────────┬───────────────────────────────────────────┘
                           │
     ┌─────────────────────┼─────────────────────┐
     │                     │                     │
┌────▼─────┐       ┌──────▼──────┐       ┌──────▼──────┐
│PostgreSQL│       │   Redis     │       │   Docker    │
│+ pgvector│       │(cache+queue)│       │  Sandbox    │
└──────────┘       └─────────────┘       └─────────────┘
```

---

## Tech Stack

| Layer           | Technology                                    |
|-----------------|-----------------------------------------------|
| Web Framework   | FastAPI 0.115 · Uvicorn                       |
| ORM / DB        | SQLAlchemy 2.x (async) · PostgreSQL 16        |
| Vector Search   | pgvector (HNSW index)                         |
| Migrations      | Alembic                                       |
| Auth            | JWT (access + refresh rotation) · bcrypt      |
| Pipeline Engine | LangGraph (StateGraph)                        |
| Task Queue      | Celery 5.4 · Redis broker/backend             |
| Sandbox         | Docker (hardened: cap-drop ALL, no-network)   |
| Security Scan   | Bandit + Trivy + custom secret detection      |
| Embeddings      | OpenAI text-embedding-3-large / local models  |

---

## ER Diagram

```mermaid
erDiagram
    users ||--o{ solutions       : "submits"
    users ||--o| experts         : "profile"
    users ||--o{ refresh_tokens  : "owns"
    users ||--o{ audit_logs      : "actor"
    users ||--o{ notifications   : "receives"

    solutions ||--o{ solution_files   : "has"
    solutions ||--o{ embeddings       : "indexed_by"
    solutions ||--o| solution_graphs  : "graph_data"
    solutions ||--o{ validation_jobs  : "validated_by"
    solutions ||--o{ expert_reviews   : "reviewed_by"

    experts ||--o{ expert_reviews : "writes"

    users {
        uuid   id PK
        string email UK
        string username UK
        string hashed_password
        enum   role
        bool   is_active
        ts     created_at
        ts     updated_at
    }

    experts {
        uuid   id PK
        uuid   user_id FK
        json   domains
        enum   availability
        int    max_pending
    }

    solutions {
        uuid   id PK
        uuid   submitted_by FK
        enum   submission_type
        string title
        text   description
        string source_url
        string local_path
        enum   status
        string language
        string domain
        string central_repo_path
        ts     created_at
        ts     updated_at
    }

    solution_files {
        uuid   id PK
        uuid   solution_id FK
        string file_path
        string sha256
        int    size_bytes
    }

    embeddings {
        uuid     id PK
        uuid     solution_id FK
        string   chunk_text
        vector   vector_3072
        int      chunk_index
    }

    solution_graphs {
        uuid   id PK
        uuid   solution_id FK
        json   graph_json
        string mermaid_text
    }

    validation_jobs {
        uuid   id PK
        uuid   solution_id FK
        enum   status
        json   report
        ts     started_at
        ts     finished_at
    }

    expert_reviews {
        uuid   id PK
        uuid   solution_id FK
        uuid   expert_id FK
        enum   decision
        text   comments
        int    quality_score
        ts     created_at
    }

    refresh_tokens {
        uuid   id PK
        uuid   user_id FK
        string token_hash
        ts     expires_at
        bool   revoked
    }

    audit_logs {
        uuid   id PK
        uuid   user_id FK
        string action
        json   details
        string ip_address
        ts     created_at
    }

    notifications {
        uuid   id PK
        uuid   user_id FK
        string title
        text   body
        bool   read
        ts     created_at
    }
```

---

## Project Layout

```
project/
├── alembic/                    # Database migrations
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
│       └── 0001_initial_schema.py
├── app/
│   ├── core/                   # Configuration, security, deps, logging
│   │   ├── audit.py
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── deps.py
│   │   ├── enums.py
│   │   ├── exceptions.py
│   │   ├── logging.py
│   │   ├── rate_limit.py
│   │   └── security.py
│   ├── middleware.py            # Correlation-ID middleware
│   ├── models/
│   │   ├── base.py
│   │   └── models.py           # 11 SQLAlchemy tables
│   ├── pipeline/               # LangGraph validation pipeline
│   │   ├── graph.py
│   │   ├── nodes.py
│   │   └── state.py
│   ├── routers/                # FastAPI routers
│   │   ├── admin.py
│   │   ├── auth.py
│   │   ├── expert.py
│   │   ├── ops.py
│   │   └── solutions.py
│   ├── schemas/
│   │   └── schemas.py          # Pydantic request/response models
│   ├── services/               # Business-logic services
│   │   ├── embeddings.py
│   │   ├── expert_assignment.py
│   │   ├── git_ops.py
│   │   ├── ingestion.py
│   │   ├── notifications.py
│   │   ├── sandbox.py
│   │   ├── search.py
│   │   └── security_scan.py
│   ├── workers/                # Celery tasks
│   │   ├── celery_app.py
│   │   └── tasks.py
│   └── main.py                 # FastAPI app factory
├── scripts/
│   └── seed.py                 # Admin + expert seeder
├── tests/                      # Full test suite
│   ├── conftest.py
│   ├── test_api.py
│   ├── test_auth.py
│   ├── test_expert_assignment.py
│   ├── test_git_ops.py
│   ├── test_ingestion.py
│   ├── test_sandbox.py
│   ├── test_services.py
│   └── test_validators.py
├── .env.example
├── alembic.ini
├── docker-compose.yml
├── Dockerfile
├── Makefile
├── pytest.ini
├── README.md
└── requirements.txt
```

---

## Quick Start (Docker Compose)

```bash
# 1. Clone the repo
git clone <repo-url> && cd project

# 2. Copy and edit environment variables
cp .env.example .env
# → edit .env with your secrets

# 3. Start all services
docker compose up -d --build

# 4. Run migrations
docker compose exec app alembic upgrade head

# 5. Seed admin + experts
docker compose exec app python scripts/seed.py

# 6. Verify health
curl http://localhost:8000/ops/health
# → {"status":"ok","detail":{"db":"ok","redis":"ok"}}
```

### Default URLs

| Service        | URL                                 |
|----------------|-------------------------------------|
| API            | http://localhost:8000               |
| Interactive docs | http://localhost:8000/docs         |
| ReDoc          | http://localhost:8000/redoc         |
| PostgreSQL     | localhost:5432                      |
| Redis          | localhost:6379                      |

---

## Local Development

```bash
# Create a virtual environment
python -m venv .venv
source .venv/bin/activate  # or .venv\Scripts\activate on Windows

# Install deps
pip install -r requirements.txt

# Start Postgres + Redis (or use Docker)
docker compose up -d postgres redis

# Run migrations
alembic upgrade head

# Seed
python scripts/seed.py

# Dev server with hot-reload
make dev
```

---

## Configuration

All settings are loaded from environment variables (see `.env.example`).  
Key variables:

| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://...` | Async Postgres connection |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis for cache + Celery |
| `JWT_SECRET` | *(required)* | HMAC key for JWT tokens |
| `JWT_ALGORITHM` | `HS256` | Token signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | Short-lived access token |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Refresh token lifetime |
| `OPENAI_API_KEY` | *(optional)* | For remote embeddings |
| `EMBEDDING_PROVIDER` | `openai` | `openai` or `local` |
| `EMBEDDING_MODEL` | `text-embedding-3-large` | Model name |
| `CENTRAL_REPO_URL` | *(required)* | Git remote for approved solutions |
| `DOCKER_SANDBOX_ENABLED` | `true` | Toggle sandbox execution |
| `DOCKER_SANDBOX_TIMEOUT` | `60` | Max seconds per sandbox run |
| `RATE_LIMIT_PER_MINUTE` | `30` | Per-user API rate limit |

---

## Database Migrations

```bash
# Apply all migrations
alembic upgrade head

# Revert last migration
alembic downgrade -1

# Auto-generate a new migration after model changes
alembic revision --autogenerate -m "add foo column"
```

The initial migration (`0001_initial_schema.py`) creates:
- `pgcrypto` and `vector` PostgreSQL extensions
- All 11 tables with proper types, FK constraints, and indexes
- Full-text search trigger on `solutions` table
- HNSW index on `embeddings.vector` column (cosine distance)

---

## Seeding

```bash
python scripts/seed.py
```

Creates:
| Account | Email | Password | Role |
|---------|-------|----------|------|
| Admin | `admin@company.com` | `Admin@12345` | admin |
| Expert 1 | `alice.expert@company.com` | `Expert@111` | expert |
| Expert 2 | `bob.expert@company.com` | `Expert@222` | expert |
| Expert 3 | `carol.expert@company.com` | `Expert@333` | expert |

---

## API Reference

### Auth (`/auth`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/auth/register` | — | Register new user |
| POST | `/auth/login` | — | Get access + refresh tokens |
| POST | `/auth/refresh` | — | Rotate refresh token |
| GET  | `/auth/me` | Bearer | Current user profile |
| POST | `/auth/logout` | Bearer | Revoke refresh token |

### Solutions (`/solutions`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/solutions/submit` | Bearer | Submit (github_url, zip, or snippet) |
| GET  | `/solutions/my` | Bearer | List own submissions |
| POST | `/solutions/search` | Bearer | Hybrid search |
| GET  | `/solutions/{id}` | Bearer | Get solution detail |
| GET  | `/solutions/{id}/redirect` | Bearer | Redirect to central repo |

### Expert (`/expert`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET  | `/expert/pending` | Expert | Assigned pending reviews |
| GET  | `/expert/solutions/{id}` | Expert | Solution detail for review |
| POST | `/expert/review` | Expert | Submit review decision |
| POST | `/expert/rerun-validation/{id}` | Expert | Rerun validation pipeline |

### Admin (`/admin`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST  | `/admin/experts` | Admin | Create expert profile |
| PATCH | `/admin/experts/{id}` | Admin | Update expert |
| GET   | `/admin/solutions` | Admin | List all solutions |
| POST  | `/admin/solutions/{id}/override-approve` | Admin | Force approve |
| POST  | `/admin/solutions/{id}/override-reject` | Admin | Force reject |
| POST  | `/admin/solutions/{id}/rerun-validation` | Admin | Rerun pipeline |
| GET   | `/admin/config` | Admin | View runtime config |

### Ops (`/ops`)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/ops/health` | — | DB + Redis health check |
| GET | `/ops/ready` | — | Readiness probe |
| GET | `/ops/version` | — | App version |
| GET | `/ops/jobs/{id}` | Bearer | Validation job status |

---

## Authentication Flow

```
 Client                          Server
   │                               │
   ├── POST /auth/login ──────────►│  Validate credentials
   │◄── { access_token,            │  Return JWT pair
   │      refresh_token } ─────────│
   │                               │
   ├── GET /solutions/my ─────────►│  Verify access_token (15 min)
   │   Authorization: Bearer <AT>  │
   │◄── 200 OK ───────────────────│
   │                               │
   │  (access token expires)       │
   │                               │
   ├── POST /auth/refresh ────────►│  Verify refresh_token
   │   { refresh_token: <RT> }     │  Revoke old RT
   │◄── { new_access_token,        │  Issue new pair (rotation)
   │      new_refresh_token } ─────│
```

- Access tokens: 15-minute lifetime, HS256 signed
- Refresh tokens: 7-day lifetime, SHA-256 hashed in DB, rotate on use
- All tokens are revocable via `/auth/logout`

---

## Validation Pipeline

The LangGraph pipeline runs as a Celery task with 9 sequential nodes:

```mermaid
graph LR
    A[file_validator] --> B[env_file_validator]
    B --> C[repo_structure_validator]
    C --> D{security_scan}
    D -->|pass| E[duplicate_check]
    D -->|fail| Z[persist_results]
    E --> F[project_execution]
    F --> G[domain_detection]
    G --> H[expert_assignment]
    H --> Z[persist_results]
```

Each node updates a shared `ValidationState`:
- **file_validator** — max file sizes, banned extensions
- **env_file_validator** — detects `.env` / secrets in committed files
- **repo_structure_validator** — checks for README, entry points, structure
- **security_scan** — Bandit + custom secret patterns + Trivy
- **duplicate_check** — cosine similarity via pgvector
- **project_execution** — Docker sandbox with hardened settings
- **domain_detection** — language & framework classification
- **expert_assignment** — matches domain experts, load-balanced
- **persist_results** — writes validation job + report to DB

**Short-circuit**: If any critical node fails, the pipeline jumps to `persist_results`.

---

## Search (Hybrid)

Two search modes merged with configurable weights:

1. **Keyword (FTS)** — PostgreSQL `tsvector` / `tsquery` with `ts_rank`
2. **Semantic** — pgvector cosine distance on 3072-dim embeddings

```
final_score = keyword_weight × norm(fts_rank) + semantic_weight × norm(cosine_sim)
```

Default weights: keyword=0.3, semantic=0.7. Results are min-max normalised before merging.

---

## Background Jobs

| Task | Queue | Retry | Description |
|------|-------|-------|-------------|
| `run_validation_pipeline_task` | default | 3× (exp. backoff) | Full pipeline: ingest → validate → embed → assign |
| `push_to_central_repo` | default | 3× (exp. backoff) | Git clone/pull → copy files → commit → push |

Monitor via:
```bash
# Job status API
GET /ops/jobs/{job_id}

# Celery Flower (optional)
celery -A app.workers.celery_app flower
```

---

## Security Measures

| Area | Implementation |
|------|----------------|
| **Authentication** | JWT + bcrypt, refresh rotation, token revocation |
| **Authorization** | RBAC (user / expert / admin) via `RoleChecker` dependency |
| **Rate Limiting** | Redis-based sliding window, fallback to in-memory |
| **SSRF Protection** | URL allowlist for GitHub clone (hostname validation) |
| **Zip Slip** | Path traversal prevention in zip extraction |
| **Sandbox** | `--cap-drop=ALL`, `--network=none`, `--read-only`, resource limits |
| **Secret Detection** | 7 regex patterns (AWS keys, API tokens, private keys, etc.) |
| **Static Analysis** | Bandit severity threshold, Trivy container scan |
| **Audit Logging** | Every state-changing action recorded with user + IP |
| **Correlation IDs** | `X-Request-ID` propagated through all layers |
| **Password Policy** | Min 8 chars, uppercase, lowercase, digit required |
| **SQL Injection** | Parameterised queries via SQLAlchemy ORM |

---

## Testing

```bash
# Run full suite with coverage
make test

# Skip slow / integration tests
make test-fast

# Single test file
pytest tests/test_auth.py -v
```

Test fixtures use **SQLite in-memory** with async via `aiosqlite`, so no external services needed.

Coverage report is generated at `htmlcov/index.html`.

---

## Makefile Commands

| Command | Description |
|---------|-------------|
| `make install` | Install Python dependencies |
| `make run` | Production server (4 workers) |
| `make dev` | Dev server with auto-reload |
| `make migrate-up` | Apply all Alembic migrations |
| `make migrate-down` | Revert last migration |
| `make migrate msg="..."` | Generate new migration |
| `make seed` | Seed admin + experts |
| `make test` | Run tests with coverage |
| `make test-fast` | Tests without slow markers |
| `make lint` | Bandit security lint |
| `make format` | Black + isort formatting |
| `make docker-build` | Build Docker image |
| `make docker-up` | Start all services |
| `make docker-down` | Stop and clean volumes |
| `make clean` | Remove caches |

---

## Production Deployment Notes

1. **Secrets**: Use a secrets manager (Vault, AWS SSM) — never commit `.env`.
2. **TLS**: Terminate TLS at a reverse proxy (nginx / Traefik) in front of Uvicorn.
3. **Workers**: Scale Celery workers independently: `docker compose up -d --scale celery-worker=3`.
4. **Database**: Use managed PostgreSQL with pgvector extension (AWS RDS, Supabase, Neon).
5. **Backups**: Schedule `pg_dump` or use managed snapshots.
6. **Monitoring**: Integrate Prometheus + Grafana; add `/metrics` endpoint with `prometheus-fastapi-instrumentator`.
7. **Logging**: Ship JSON logs to ELK / Datadog via the correlation ID.
8. **CI/CD**: Run `make lint && make test` in CI; build & push image on main branch merge.
9. **Docker Socket**: The sandbox mounts `/var/run/docker.sock` — in production, use a rootless Docker daemon or gVisor runtime.
10. **Embedding costs**: For high volume, switch `EMBEDDING_PROVIDER=local` to avoid OpenAI API costs.

---

## License

Internal / Proprietary — see your organisation's license policy.

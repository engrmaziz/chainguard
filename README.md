# ChainGuard — Supply Chain Disruption & Exception Resolution Engine

## 1. Executive Brief: The Enterprise Problem & Solution

Global supply chain operations teams drown in thousands of unstructured, multilingual disruption notices every week—supplier emails with typos and missing PO numbers, OCR-degraded bills of lading with conflicting ETAs, carrier port-strike bulletins, and noisy regional news alerts. Routing every alert through a frontier LLM is slow (~2.5s P50), expensive (\$185+ per 10k alerts), and prone to hallucinated ERP joins, while manual triage lets critical stockouts slip past safety buffers. **ChainGuard** solves this with a CPU-native, zero-dollar-infrastructure hybrid pipeline: local neural NER (`GLiNER`) + regex post-processing extracts supply-chain entities with exact character spans, PostgreSQL `pg_trgm` + `pgvector` (`BAAI/bge-small-en-v1.5`) resolves messy supplier names via Reciprocal Rank Fusion (RRF), a deterministic Blast-Radius Engine computes exact SKU days-to-stockout and backup Air/Sea Net Savings, and a confidence/financial-impact router offloads routine alerts locally while invoking Gemini strictly for high-impact or ambiguous Human-in-the-Loop (HITL) escalations—all enforced by PostgreSQL Row-Level Security (RLS) inside an operator-first triage console.

---

## 2. Architecture & Data Flow

```text
Incoming Chaos (Email / Carrier Note / Multilingual / PDF OCR / News)
        │
        ▼
┌────────────────────────────────────────────────────────────────────┐
│ 1. CPU Entity Extraction (GLiNER + Regex Post-Processor)           │
│    Extracts supplier_name, po_number, sku_code, delay_days,        │
│    disruption_type, location_port with exact character spans       │
└────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌────────────────────────────────────────────────────────────────────┐
│ 2. Hybrid Entity Resolution (PostgreSQL pg_trgm + pgvector RRF)    │
│    • Direct PO/SKU ERP anchor when present                         │
│    • Lexical trigram similarity across supplier name + aliases     │
│    • Dense 384-dim cosine similarity (BAAI/bge-small-en-v1.5)      │
│    • Reciprocal Rank Fusion (k=60) + calibrated confidence [0..1]  │
└────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌────────────────────────────────────────────────────────────────────┐
│ 3. Deterministic Triage & Blast-Radius Engine (PostgreSQL RLS)     │
│    • Multilingual severity & false-alarm detector (en/es/zh/de)    │
│    • days_to_stockout = current_stock / max(daily_burn_rate, 0.1)  │
│    • revenue_at_risk = stockout_gap_days * burn * unit_margin      │
│    • Ranks backup Air vs. Sea Freight by Net Savings               │
└────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌────────────────────────────────────────────────────────────────────┐
│ 4. Confidence & Financial-Impact Router                            │
│    • FALSE_ALARM ──────────────────────────────► Zero LLM Calls    │
│    • conf >= 0.85 & risk < $10k & !CRITICAL ───► AUTO_LOGGED       │
│    • Otherwise ────────────────────────────────► HITL_REVIEW       │
│        └─► Gemini Structured Synthesis (8 RPM Token Bucket +       │
│            Deterministic Template Fallback) + SSE Live Queue Push  │
└────────────────────────────────────────────────────────────────────┘
```

### Tech Stack
- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.0 (async), Alembic, Server-Sent Events (SSE)
- **Database:** PostgreSQL 16 + `pgvector` + `pg_trgm` with strict `FORCE ROW LEVEL SECURITY` multi-tenant isolation
- **Local NLP (CPU-Only, AMD64 & ARM64):** `gliner` (`fastino/gliner2.5-multi-v1` -> `fastino/gliner2.5-small-v1` -> `urchade/gliner_multi-v2.1` automatic fallback) + `sentence-transformers` (`BAAI/bge-small-en-v1.5`, 384-dim)
- **LLM Synthesis:** `google-genai` SDK (`gemini-3.8-flash`, env-configurable) gated by an async 8 RPM token-bucket limiter and deterministic fallback
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, Lucide Icons (dark-mode enterprise triage workspace, zero chatbot UI)
- **Infrastructure:** Docker Compose (memory-capped for Oracle Always Free 12 GB RAM), Caddy 2 auto-HTTPS, GitHub Actions CI/CD

---

## 3. Real Benchmark Results

Measured directly via `python backend/evals/run_evals.py` across all **50 labeled cases** in [`backend/evals/golden_dataset.json`](backend/evals/golden_dataset.json) (15 messy emails, 10 multilingual alerts in Spanish/Mandarin/German, 10 OCR-noisy carrier notices, 10 false-alarm news articles, and 5 critical multi-PO stockout scenarios). Full report saved to [`backend/evals/latest_benchmark.md`](backend/evals/latest_benchmark.md).

_NER Model: `urchade/gliner_multi-v2.1` (CPU) | Embeddings: `BAAI/bge-small-en-v1.5` (CPU)_

| Metric | ChainGuard Hybrid Pipeline | Naive Frontier-LLM-Only Baseline |
| :--- | :---: | :---: |
| **NER Entity F1 Score** | **85.5%** (P=75.0%, R=99.3%) | ~92.0% |
| **Entity Resolution Top-1 Accuracy** | **100.0%** (40/40) | ~84.0% (no pgvector/pg_trgm RRF) |
| **False-Alarm Rejection Accuracy** | **100.0%** (50/50) | ~90.0% |
| **P50 Pipeline Latency (CPU)** | **140.6 ms** | ~2,450 ms |
| **P95 Pipeline Latency (CPU)** | **219.3 ms** | ~4,800 ms |
| **LLM Offload Rate (Local NLP Only)** | **24.0%** (12/50 alerts) | 0.0% |
| **Estimated Cost per 10,000 Alerts** | **$6.08** (96.7% savings) | **$185.00** |

### Routing Breakdown (50 Golden Cases)
- **HITL Review (LLM Synthesis Invoked):** 38
- **Auto-Logged (Zero LLM Calls):** 2
- **False Alarm Rejected (Zero LLM Calls):** 10
- **Critical Multi-PO Cases > $50k Risk:** 5/5

---

## 4. Failure Modes & Mitigations

| Failure Mode | Mitigation in ChainGuard |
| :--- | :--- |
| **Gemini Free-Tier `HTTP 429` / Missing `GEMINI_API_KEY`** | Async `AsyncTokenBucket` caps outbound calls at `LLM_MAX_RPM` (default 8 RPM). On rate-limit exhaustion, missing key, or API error, `build_deterministic_fallback()` immediately synthesizes a structured executive summary and PO-referenced expedite email so the operator workflow never crashes. |
| **Low-Confidence or Ambiguous Supplier Resolution** | Any alert with RRF confidence `< 0.85` (or unresolved supplier) is automatically routed to `HITL_REVIEW`. Operators use **Edit Entity Mapping** in the sticky action bar to override the ERP supplier and recalculate blast radius and backup economics live, logged to `audit_logs`. |
| **OCR Noise, Typos & Conflicting ETAs** | Deterministic regex post-processing extracts strict `PO-\d+`, `SKU-*`, and multilingual delay durations (taking the conservative worst-case delay when conflicting ETAs appear), while `pg_trgm` trigram similarity + `pgvector` dense embeddings recover misspelled supplier names (`Busan Displayz` -> `KR-BUSAN-02`). |
| **Multi-Tenant Data Leakage** | PostgreSQL `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` is enforced on all 6 tenant tables via a non-superuser `chainguard_app` role (`NOBYPASSRLS`). Every API transaction executes `SET LOCAL ROLE chainguard_app` and `set_config('app.current_tenant_id', <uuid>, true)`. Verified by `backend/tests/test_rls.py`. |
| **GLiNER Model Format / Offline Fallback** | Startup loader attempts `GLINER_MODEL` (`fastino/gliner2.5-multi-v1`), falls back to `fastino/gliner2.5-small-v1`, then `urchade/gliner_multi-v2.1`, and finally a pure regex extractor if offline. |

---

## 5. Zero-Dollar Vercel Hobby + Neon Free Deployment Guide

Deploy ChainGuard live for **\$0 with zero credit card** using **Vercel Hobby** (React/Vite CDN + single FastAPI Python Serverless Function at `/api/index.py`, under 120 MB uncompressed with zero PyTorch) and **Neon Free** (PostgreSQL 16 + `pgvector` + `pg_trgm`).

### Step 1: Provision Neon Free PostgreSQL
1. Create a free project at [neon.tech](https://neon.tech) and copy the **Pooled** connection string (`...-pooler...neon.tech/neondb?sslmode=require&channel_binding=require`).
2. ChainGuard's `normalize_database_url()` automatically converts `postgresql://` -> `postgresql+asyncpg://`, strips `sslmode`/`channel_binding`, enables TLS (`ssl=True`), sets `statement_cache_size=0`, and uses `NullPool` on Vercel.

### Step 2: Deploy to Vercel Hobby
1. Import the GitHub repository into [vercel.com](https://vercel.com) (Vercel automatically reads `vercel.json`, root `requirements.txt`, `api/index.py`, and builds `frontend/`).
2. Add these Environment Variables in **Project Settings -> Environment Variables**:
   ```env
   DATABASE_URL=postgresql://neondb_owner:...@ep-...-pooler...neon.tech/neondb?sslmode=require&channel_binding=require
   NLP_MODE=serverless
   GEMINI_API_KEY=            # Optional: free Google AI Studio key (falls back deterministically if empty)
   ```
3. Click **Deploy**.

### Step 3: Bootstrap Neon Database (One Command or Automatic)
- **Automatic:** On the first visit to your Vercel URL, the dashboard automatically triggers `POST /api/admin/bootstrap` if 0 tenants exist, creating the schema, RLS policies, 2 tenants, 25 suppliers, 80 SKUs, 120 POs, and 15 demo incidents (zero PyTorch required).
- **Or CLI:** Run once locally against your Neon URL:
  ```bash
  DATABASE_URL="postgresql://..." python backend/scripts/init_neon.py
  ```
- **Custom Domain:** Add your domain under **Vercel -> Project Settings -> Domains** and create the prompted CNAME/A record. All frontend requests use relative `/api/*` paths, so preview URLs and custom domains work with zero CORS configuration.

---

## 6. One-Command Local & Oracle Always Free Deployment Guide

### Prerequisites
- Docker & Docker Compose v2
- (Optional) Free Google AI Studio `GEMINI_API_KEY` (leave blank to run 100% deterministically at zero cost)

### Local Quickstart (One Command)
```bash
cp .env.example .env
# Optional: set GEMINI_API_KEY in .env
docker compose up -d --build
```
- Dashboard: `http://localhost` (proxied through Caddy 2)
- Health Check: `http://localhost/api/health`
- First startup automatically runs `alembic upgrade head` and `python scripts/seed_chaos.py` (idempotent: seeds 2 tenants, 25 suppliers, 30+ backup suppliers, 80 SKUs, 120 active POs, and 12 pre-processed demo incidents).

### Oracle Always Free (Ampere A1 ARM64, 2 OCPUs, 12 GB RAM)
1. Provision an Ubuntu 24.04 ARM64 VM on Oracle Cloud Always Free and open ports `80` and `443` in your VCN security list.
2. Point your domain's DNS `A` record to the VM's public IP and set `DOMAIN=chainguard.yourdomain.com` in `.env` (Caddy 2 provisions Let's Encrypt TLS automatically).
3. Run `docker compose up -d --build`. Memory limits are tuned for 12 GB RAM (`postgres: 2g`, `backend: 4g`, `frontend: 256m`, `caddy: 256m`).
4. Add `ORACLE_HOST`, `ORACLE_USER`, and `ORACLE_SSH_KEY` repository secrets in GitHub to enable automated CI testing + SSH deploys via `.github/workflows/deploy.yml`.

### Running Tests & Benchmarks Locally
```bash
cd backend
alembic upgrade head
python scripts/seed_chaos.py
pytest -v
python evals/run_evals.py
```

### Pragmatic Engineering Decisions
- **Non-Superuser RLS Role (`chainguard_app`):** Because `pgvector/pgvector:pg16` runs migrations as superuser `chainguard`, `init_rls()` creates a `NOBYPASSRLS` role (`chainguard_app`) and every tenant-scoped DB transaction runs `SET LOCAL ROLE chainguard_app` so PostgreSQL strictly enforces RLS policies without breaking migrations or seeding.
- **GLiNER Automatic Fallback Chain:** `fastino/gliner2.5-*` uses the newer `gliner2` checkpoint layout; `extractor.py` attempts `fastino/gliner2.5-multi-v1` and `fastino/gliner2.5-small-v1` first and seamlessly falls back to `urchade/gliner_multi-v2.1` (multilingual mDeBERTa-v3) under `gliner==0.2.x` with full CPU compatibility on AMD64 and ARM64.

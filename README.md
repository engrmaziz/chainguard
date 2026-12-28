# ChainGuard

Supply chain disruption triage and exception resolution engine.

**Live Demo:** [https://chainguard.maziz.me](https://chainguard.maziz.me)

## Why I Built This

Operations teams deal with a constant stream of messy, multilingual disruption alerts: supplier emails with typos and missing PO numbers, OCR scans of bills of lading with conflicting ETAs, port strike notices, and regional news blurbs that look urgent but have zero operational impact. Sending every alert straight to a large LLM is slow (~2.5s P50), gets expensive quickly ($185+ per 10k alerts), and still risks hallucinated ERP joins. On the other hand, manual triage means high-impact stockouts slip through.

ChainGuard uses a hybrid pipeline that runs on standard CPUs. Local NER (`GLiNER` in local/Docker mode, or a zero-PyTorch regex + gazetteer extractor in serverless mode) pulls out supply chain entities with exact character spans. PostgreSQL `pg_trgm` and `pgvector` (`BAAI/bge-small-en-v1.5`) match messy supplier names to ERP records via Reciprocal Rank Fusion (RRF). From there, a deterministic blast-radius engine calculates days to stockout and ranks backup Air vs. Sea freight options by net savings. Routine alerts and false alarms stay 100% local, and Gemini is only called when an incident needs human-in-the-loop (HITL) review and an expedite email draft. Every tenant is isolated using PostgreSQL Row-Level Security (RLS) plus explicit `tenant_id` filtering.

## Product Demo

<!-- DRAG AND DROP demo/chainguard_demo_web.mp4 HERE IN GITHUB WEB EDITOR -->

---

## Architecture & Data Flow

```text
Incoming Alerts (Email / Carrier Note / Multilingual / PDF OCR / News)
        |
        v
+--------------------------------------------------------------------+
| 1. Entity Extraction (GLiNER + Regex, or Serverless Gazetteer)     |
|    Extracts supplier_name, po_number, sku_code, delay_days,        |
|    disruption_type, location_port with exact character spans       |
+--------------------------------------------------------------------+
        |
        v
+--------------------------------------------------------------------+
| 2. Hybrid Entity Resolution (PostgreSQL pg_trgm + pgvector RRF)    |
|    * Direct PO/SKU ERP lookup when present                         |
|    * Lexical trigram similarity across supplier name + aliases     |
|    * Dense 384-dim cosine similarity (BAAI/bge-small-en-v1.5)      |
|    * Reciprocal Rank Fusion (k=60) + calibrated confidence [0..1]  |
+--------------------------------------------------------------------+
        |
        v
+--------------------------------------------------------------------+
| 3. Deterministic Triage & Blast-Radius Engine (PostgreSQL RLS)     |
|    * Multilingual severity & false-alarm filter (en/es/zh/de)      |
|    * days_to_stockout = current_stock / max(daily_burn_rate, 0.1)  |
|    * revenue_at_risk = stockout_gap_days * burn * unit_margin      |
|    * Ranks backup Air vs. Sea Freight by Net Savings               |
+--------------------------------------------------------------------+
        |
        v
+--------------------------------------------------------------------+
| 4. Confidence & Financial-Impact Router                            |
|    * FALSE_ALARM ------------------------------> Zero LLM Calls    |
|    * conf >= 0.85 & risk < $10k & !CRITICAL ---> AUTO_LOGGED       |
|    * Otherwise --------------------------------> HITL_REVIEW       |
|        +-> Gemini Structured Synthesis (8 RPM Token Bucket +       |
|            Deterministic Template Fallback) + Live Queue Update    |
+--------------------------------------------------------------------+
```

### Stack
- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.0 (async), Alembic, Server-Sent Events (SSE) with serverless polling fallback
- **Database:** PostgreSQL 16 + `pgvector` + `pg_trgm` with `FORCE ROW LEVEL SECURITY` and defense-in-depth `tenant_id` query filters
- **NLP (CPU-only, AMD64 & ARM64):** `gliner` (`urchade/gliner_multi-v2.1`) + `sentence-transformers` (`BAAI/bge-small-en-v1.5`, 384-dim) in `local_ml` mode; zero-PyTorch regex + `rapidfuzz` gazetteer + `pg_trgm` in `serverless` mode
- **LLM Synthesis:** `google-genai` SDK (`gemini-2.5-flash`, configurable via env) behind an async 8 RPM token-bucket limiter and deterministic fallback
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, Lucide Icons (operator triage dashboard, no chatbot UI)
- **Deployment:** Vercel Hobby + Neon Free (serverless), or Docker Compose + Caddy 2 + GitHub Actions (self-hosted / Oracle Always Free)

---

## Benchmark Results

Evaluated via `python backend/evals/run_evals.py` against all **50 labeled cases** in [`backend/evals/golden_dataset.json`](backend/evals/golden_dataset.json): 15 messy emails, 10 multilingual alerts (Spanish, Mandarin, German), 10 OCR-noisy carrier notices, 10 false-alarm news articles, and 5 critical multi-PO stockout cases. Full output is saved in [`backend/evals/latest_benchmark.md`](backend/evals/latest_benchmark.md).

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

## Failure Modes & How They Are Handled

| Failure Mode | How ChainGuard Handles It |
| :--- | :--- |
| **Gemini Free-Tier `HTTP 429` or Missing `GEMINI_API_KEY`** | `AsyncTokenBucket` caps outbound LLM requests at `LLM_MAX_RPM` (default 8 RPM). If the key is unset, rate-limited, or returns 400/404/429, `build_deterministic_fallback()` generates a clean mitigation summary and PO-referenced expedite email in under 50ms without stalling on retries. |
| **Low-Confidence or Ambiguous Supplier Match** | Any alert with RRF confidence below `0.85` (or no resolved supplier) routes straight to `HITL_REVIEW`. Operators can override the supplier via **Edit Entity Mapping** in the action bar, which recalculates blast radius and backup options live and writes an entry to `audit_logs`. |
| **OCR Noise, Typos & Conflicting ETAs** | Regex post-processing captures `PO-\d+`, `SKU-*`, and multilingual or hyphenated delay durations (`14-day`, `2 semanas`, `12天`), taking the conservative max delay when conflicting ETAs appear. `pg_trgm` trigram similarity and `pgvector` embeddings recover misspelled names like `Busan Displayz` -> `KR-BUSAN-02`. |
| **Multi-Tenant Data Leakage** | All 6 tenant-scoped tables use PostgreSQL `FORCE ROW LEVEL SECURITY` with `app.current_tenant_id`, backed by explicit `.where(Model.tenant_id == tenant_id)` filters on every query for defense-in-depth on managed hosts like Neon. Covered by `backend/tests/test_rls.py`. |
| **GLiNER Model Format / Offline Fallback** | In `local_ml` mode, the loader tries `GLINER_MODEL`, falls back to `urchade/gliner_multi-v2.1`, and drops down to the regex + gazetteer extractor if offline. |

---

## Deploying Free on Vercel Hobby + Neon

You can run the full stack for **$0 without a credit card** using **Vercel Hobby** (React/Vite static frontend + a single FastAPI Python Serverless Function at `/api/index.py`, ~140 MB uncompressed with no PyTorch) and **Neon Free** (PostgreSQL 16 with `pgvector` and `pg_trgm`).

### 1. Set Up Neon PostgreSQL
1. Create a free project at [neon.tech](https://neon.tech) and copy the **Pooled** connection string (`...-pooler...neon.tech/neondb?sslmode=require&channel_binding=require`).
2. `normalize_database_url()` automatically rewrites `postgresql://` to `postgresql+asyncpg://`, strips `sslmode` and `channel_binding`, enables TLS (`ssl=True`), sets `statement_cache_size=0`, and switches to `NullPool` on Vercel.

### 2. Deploy on Vercel
1. Import the repo into [vercel.com](https://vercel.com). Vercel picks up `vercel.json`, root `requirements.txt`, `api/index.py`, and the `frontend/` Vite build automatically.
2. Add these environment variables under **Project Settings -> Environment Variables**:
   ```env
   DATABASE_URL=postgresql://neondb_owner:...@ep-...-pooler...neon.tech/neondb?sslmode=require&channel_binding=require
   NLP_MODE=serverless
   GEMINI_API_KEY=            # Optional: free Google AI Studio key (uses deterministic fallback if empty)
   ```
3. Deploy.

### 3. Bootstrap the Database
- **Automatic:** On the first page load, if the database has 0 tenants, the frontend calls `POST /api/admin/bootstrap` to create the schema, RLS policies, 2 demo tenants, 25 suppliers, 80 SKUs, 120 POs, and 15 sample incidents (no PyTorch required).
- **Manual CLI:** You can also run the bootstrap script directly from your machine:
  ```bash
  DATABASE_URL="postgresql://..." python backend/scripts/init_neon.py
  ```
- **Custom Domain:** Add your domain in **Vercel -> Project Settings -> Domains** and add the CNAME/A record. All API calls use relative `/api/*` paths, so preview URLs and custom domains work without extra CORS config.

---

## Local & Oracle Always Free (Docker) Deployment

### Prerequisites
- Docker and Docker Compose v2
- (Optional) Free Google AI Studio `GEMINI_API_KEY`

### Local Quickstart
```bash
cp .env.example .env
# Optional: set GEMINI_API_KEY in .env
docker compose up -d --build
```
- Dashboard: `http://localhost` (proxied through Caddy 2)
- Health Check: `http://localhost/api/health`
- First startup runs `alembic upgrade head` and `python scripts/seed_chaos.py` automatically (idempotent).

### Oracle Always Free (Ampere A1 ARM64, 2 OCPUs, 12 GB RAM)
1. Provision an Ubuntu 24.04 ARM64 VM on Oracle Cloud Always Free and open ports `80` and `443` in your VCN security list.
2. Point your domain's `A` record to the VM's public IP and set `DOMAIN=chainguard.yourdomain.com` in `.env` so Caddy 2 handles Let's Encrypt TLS.
3. Run `docker compose up -d --build`. Container memory limits are sized for 12 GB RAM (`postgres: 2g`, `backend: 4g`, `frontend: 256m`, `caddy: 256m`).
4. Add `ORACLE_HOST`, `ORACLE_USER`, and `ORACLE_SSH_KEY` to GitHub repository secrets if you want `.github/workflows/deploy.yml` to run CI tests and SSH deploys on push to `main`.

### Running Tests & Benchmarks Locally
```bash
cd backend
alembic upgrade head
python scripts/seed_chaos.py
pytest -v
python evals/run_evals.py
```

### Engineering Notes
- **Non-Superuser RLS Role (`chainguard_app`):** Local `pgvector/pgvector:pg16` runs migrations as superuser `chainguard`, which bypasses RLS by default. `init_rls()` creates a `NOBYPASSRLS` role (`chainguard_app`) and switches into it per transaction via `SET LOCAL ROLE` when permitted, while falling back to `app.current_tenant_id` + explicit `tenant_id` filters on managed hosts like Neon.
- **GLiNER Model Fallback:** `fastino/gliner2.5-*` uses the newer `gliner2` checkpoint layout. `extractor.py` tries the configured model first and falls back to `urchade/gliner_multi-v2.1` (multilingual mDeBERTa-v3) under `gliner==0.2.x` so CPU inference works on both AMD64 and ARM64.

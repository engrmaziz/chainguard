# ChainGuard Evaluation Benchmark (`golden_dataset.json` — 50 Cases)

_Generated: 2026-12-28 13:33 UTC | NER Model: `urchade/gliner_multi-v2.1` | Embeddings: `BAAI/bge-small-en-v1.5`_

| Metric | ChainGuard Hybrid Pipeline | Naive Frontier-LLM-Only Baseline |
| :--- | :---: | :---: |
| **NER Entity F1 Score** | **85.5%** (P=75.0%, R=99.3%) | ~92.0% |
| **Entity Resolution Top-1 Accuracy** | **100.0%** (40/40) | ~84.0% (no pgvector/pg_trgm RRF) |
| **False-Alarm Rejection Accuracy** | **100.0%** (50/50) | ~90.0% |
| **P50 Pipeline Latency (CPU)** | **140.6 ms** | ~2450 ms |
| **P95 Pipeline Latency (CPU)** | **219.3 ms** | ~4,800 ms |
| **LLM Offload Rate (Local NLP Only)** | **24.0%** (12/50 alerts) | 0.0% |
| **Estimated Cost per 10,000 Alerts** | **$6.08** (96.7% savings) | **$185.00** |

### Routing Breakdown (50 Golden Cases)
- **HITL Review (LLM Synthesis Invoked):** 38
- **Auto-Logged (Zero LLM Calls):** 2
- **False Alarm Rejected (Zero LLM Calls):** 10
- **Critical Multi-PO Cases > $50k Risk:** 5/5

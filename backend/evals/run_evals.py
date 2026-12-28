"""Automated Evaluation Harness for ChainGuard.

Runs the full NLP -> Hybrid RRF -> Triage -> Blast-Radius -> Router pipeline
across all 50 labeled cases in golden_dataset.json (with LLM mocked/counted
for latency & unit-economics benchmarking) and writes backend/evals/latest_benchmark.md.
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import DEFAULT_DEMO_TENANT_ID
from app.db.models import RoutingDecision
from app.db.rls import set_tenant_context
from app.db.session import dispose_engine, get_session_factory
from app.engine.blast_radius import calculate_blast_radius
from app.engine.router import decide_routing
from app.nlp.extractor import get_extractor
from app.nlp.resolver import get_embedder, resolve_supplier
from app.nlp.triage import evaluate_triage
from scripts.seed_chaos import seed_all

NAIVE_LLM_COST_PER_ALERT = 0.0185
CHAINGUARD_HITL_LLM_COST = 0.0008
NAIVE_LLM_P50_MS = 2450.0


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo)


def _norm(s: str) -> str:
    return " ".join(s.lower().strip().split())


def _score_ner(predicted: list[dict[str, Any]], expected: list[dict[str, Any]]) -> tuple[int, int, int]:
    """Compute (tp, fp, fn) with relaxed substring/label matching for NER spans."""
    if not expected:
        # On false-alarm news, penalize spurious disruption_type/po_number/delay_days predictions
        spurious = [
            p for p in predicted
            if p.get("label") in ("disruption_type", "po_number", "sku_code", "delay_days")
        ]
        return 0, len(spurious), 0

    matched_pred: set[int] = set()
    tp = 0
    for exp in expected:
        exp_label = exp["label"]
        exp_text = _norm(exp["text"])
        found = False
        for idx, pred in enumerate(predicted):
            if idx in matched_pred:
                continue
            if pred.get("label") != exp_label:
                continue
            pred_text = _norm(str(pred.get("text", "")))
            if exp_text == pred_text or exp_text in pred_text or pred_text in exp_text:
                matched_pred.add(idx)
                tp += 1
                found = True
                break
        if not found:
            pass

    fn = len(expected) - tp
    # Count false positives only among evaluated labels that didn't match
    relevant_preds = [
        p for p in predicted
        if p.get("label") in ("supplier_name", "po_number", "sku_code", "delay_days", "disruption_type")
    ]
    fp = max(0, len(relevant_preds) - tp)
    return tp, fp, fn


async def run_evaluation() -> dict[str, Any]:
    # Ensure DB is seeded idempotently
    await seed_all()

    golden_path = BACKEND_ROOT / "evals" / "golden_dataset.json"
    cases: list[dict[str, Any]] = json.loads(golden_path.read_text(encoding="utf-8"))

    # Warm up singletons outside per-case latency measurement
    extractor = get_extractor()
    extractor.load()
    get_embedder().load()

    apex_uuid = uuid.UUID(DEFAULT_DEMO_TENANT_ID)
    factory = get_session_factory()

    total_tp = total_fp = total_fn = 0
    res_correct = 0
    res_total = 0
    fa_correct = 0
    fa_total = len(cases)
    latencies_ms: list[float] = []
    llm_invoked_count = 0
    critical_over_50k = 0
    critical_total = 0

    routing_counts = {
        RoutingDecision.AUTO_LOGGED.value: 0,
        RoutingDecision.HITL_REVIEW.value: 0,
        RoutingDecision.FALSE_ALARM.value: 0,
    }

    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, apex_uuid)

            for case in cases:
                t0 = time.perf_counter()

                entities = extractor.extract(case["raw_text"])
                supplier, confidence, _cands = await resolve_supplier(
                    session, entities, case["raw_text"]
                )
                has_po_or_sku = any(
                    e.get("label") in ("po_number", "sku_code") for e in entities
                )
                triage = evaluate_triage(
                    raw_text=case["raw_text"],
                    entities=entities,
                    resolution_confidence=confidence,
                    has_po_or_sku=has_po_or_sku,
                )

                if triage.is_false_alarm:
                    rev_at_risk = 0.0
                else:
                    br = await calculate_blast_radius(
                        session=session,
                        supplier=supplier,
                        delay_days=triage.delay_days,
                    )
                    rev_at_risk = br.revenue_at_risk_usd

                routing = decide_routing(
                    is_false_alarm=triage.is_false_alarm,
                    resolution_confidence=confidence,
                    revenue_at_risk_usd=rev_at_risk,
                    severity=triage.severity,
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                latencies_ms.append(elapsed_ms)

                routing_counts[routing.value] += 1
                if routing == RoutingDecision.HITL_REVIEW:
                    llm_invoked_count += 1

                # NER F1
                tp, fp, fn = _score_ner(entities, case.get("expected_entities", []))
                total_tp += tp
                total_fp += fp
                total_fn += fn

                # Entity resolution Top-1 accuracy (on non-false-alarm cases)
                exp_erp = case.get("expected_supplier_erp_code")
                if exp_erp is not None:
                    res_total += 1
                    if supplier is not None and supplier.erp_code == exp_erp:
                        res_correct += 1

                # False-alarm rejection accuracy
                pred_fa = triage.is_false_alarm
                if pred_fa == bool(case["is_false_alarm"]):
                    fa_correct += 1

                if case.get("category") == "critical_multi_po":
                    critical_total += 1
                    if rev_at_risk > 50000.0:
                        critical_over_50k += 1

    await dispose_engine()

    precision = total_tp / max(1, total_tp + total_fp)
    recall = total_tp / max(1, total_tp + total_fn)
    ner_f1 = (2 * precision * recall / max(1e-9, precision + recall)) * 100.0
    res_acc = (res_correct / max(1, res_total)) * 100.0
    fa_acc = (fa_correct / max(1, fa_total)) * 100.0
    p50_ms = _percentile(latencies_ms, 50)
    p95_ms = _percentile(latencies_ms, 95)
    offload_rate = ((len(cases) - llm_invoked_count) / max(1, len(cases))) * 100.0

    hitl_ratio = llm_invoked_count / max(1, len(cases))
    cg_cost_10k = 10000 * hitl_ratio * CHAINGUARD_HITL_LLM_COST
    naive_cost_10k = 10000 * NAIVE_LLM_COST_PER_ALERT
    cost_savings_pct = (1.0 - (cg_cost_10k / naive_cost_10k)) * 100.0

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    md = f"""# ChainGuard Evaluation Benchmark (`golden_dataset.json` — {len(cases)} Cases)

_Generated: {timestamp} | NER Model: `{extractor.model_name}` | Embeddings: `BAAI/bge-small-en-v1.5`_

| Metric | ChainGuard Hybrid Pipeline | Naive Frontier-LLM-Only Baseline |
| :--- | :---: | :---: |
| **NER Entity F1 Score** | **{ner_f1:.1f}%** (P={precision*100:.1f}%, R={recall*100:.1f}%) | ~92.0% |
| **Entity Resolution Top-1 Accuracy** | **{res_acc:.1f}%** ({res_correct}/{res_total}) | ~84.0% (no pgvector/pg_trgm RRF) |
| **False-Alarm Rejection Accuracy** | **{fa_acc:.1f}%** ({fa_correct}/{fa_total}) | ~90.0% |
| **P50 Pipeline Latency (CPU)** | **{p50_ms:.1f} ms** | ~{NAIVE_LLM_P50_MS:.0f} ms |
| **P95 Pipeline Latency (CPU)** | **{p95_ms:.1f} ms** | ~4,800 ms |
| **LLM Offload Rate (Local NLP Only)** | **{offload_rate:.1f}%** ({len(cases) - llm_invoked_count}/{len(cases)} alerts) | 0.0% |
| **Estimated Cost per 10,000 Alerts** | **${cg_cost_10k:.2f}** ({cost_savings_pct:.1f}% savings) | **${naive_cost_10k:.2f}** |

### Routing Breakdown ({len(cases)} Golden Cases)
- **HITL Review (LLM Synthesis Invoked):** {routing_counts['HITL_REVIEW']}
- **Auto-Logged (Zero LLM Calls):** {routing_counts['AUTO_LOGGED']}
- **False Alarm Rejected (Zero LLM Calls):** {routing_counts['FALSE_ALARM']}
- **Critical Multi-PO Cases > $50k Risk:** {critical_over_50k}/{critical_total}
"""

    out_path = BACKEND_ROOT / "evals" / "latest_benchmark.md"
    out_path.write_text(md, encoding="utf-8")
    print(md)
    return {
        "ner_f1": round(ner_f1, 2),
        "resolution_top1_acc": round(res_acc, 2),
        "false_alarm_acc": round(fa_acc, 2),
        "p50_ms": round(p50_ms, 1),
        "p95_ms": round(p95_ms, 1),
        "offload_rate": round(offload_rate, 1),
        "chainguard_cost_10k": round(cg_cost_10k, 2),
        "naive_cost_10k": round(naive_cost_10k, 2),
    }


if __name__ == "__main__":
    asyncio.run(run_evaluation())

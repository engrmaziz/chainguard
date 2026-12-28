"""Confidence-based routing engine and end-to-end disruption processing pipeline."""

from __future__ import annotations

import time
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import (
    AuditAction,
    AuditActor,
    AuditLog,
    DisruptionEvent,
    EventStatus,
    RoutingDecision,
    Severity,
    SourceType,
    Tenant,
)
from app.engine.blast_radius import BlastRadiusResult, calculate_blast_radius
from app.llm.mitigation import synthesize_mitigation
from app.nlp.extractor import detect_language, get_extractor
from app.nlp.resolver import resolve_supplier
from app.nlp.triage import evaluate_triage


def decide_routing(
    is_false_alarm: bool,
    resolution_confidence: float,
    revenue_at_risk_usd: float,
    severity: Severity,
) -> RoutingDecision:
    """
    Deterministic confidence & financial-impact router:
    - FALSE_ALARM -> FALSE_ALARM (no LLM)
    - confidence >= 0.85 AND revenue_at_risk < $10,000 AND severity != CRITICAL -> AUTO_LOGGED (no LLM)
    - Otherwise -> HITL_REVIEW (invoke LLM synthesis)
    """
    settings = get_settings()
    if is_false_alarm:
        return RoutingDecision.FALSE_ALARM

    if (
        resolution_confidence >= settings.confidence_auto_threshold
        and revenue_at_risk_usd < settings.revenue_hitl_threshold
        and severity != Severity.CRITICAL
    ):
        return RoutingDecision.AUTO_LOGGED

    return RoutingDecision.HITL_REVIEW


async def process_disruption_event(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    raw_text: str,
    source_type: SourceType = SourceType.EMAIL,
    force_llm_fallback: bool = False,
) -> tuple[DisruptionEvent, BlastRadiusResult, list[dict[str, Any]]]:
    """
    Execute the complete ChainGuard NLP -> RRF -> Triage -> Blast-Radius -> Router -> LLM pipeline
    and persist the DisruptionEvent + AuditLog inside the active RLS-scoped transaction.
    """
    t0 = time.perf_counter()

    # 1. Language detection & entity extraction (passes tenant gazetteer in serverless mode)
    language = detect_language(raw_text)
    gazetteer: list[str] | None = None
    if get_settings().effective_nlp_mode != "local_ml":
        from sqlalchemy import select
        from app.db.models import Supplier

        sup_rows = (
            await session.execute(
                select(Supplier.name, Supplier.aliases, Supplier.erp_code).where(
                    Supplier.tenant_id == tenant_id
                )
            )
        ).all()
        gazetteer = []
        for s_name, s_aliases, s_erp in sup_rows:
            gazetteer.append(s_name)
            gazetteer.append(s_erp)
            if isinstance(s_aliases, list):
                gazetteer.extend(str(a) for a in s_aliases if a)

    entities = get_extractor().extract(raw_text, supplier_gazetteer=gazetteer)

    # 2. Hybrid entity resolution (pg_trgm + pgvector RRF) with explicit tenant_id filter
    supplier, confidence, top_candidates = await resolve_supplier(
        session, entities, raw_text, tenant_id=tenant_id
    )

    has_po_or_sku = any(
        e.get("label") in ("po_number", "sku_code") for e in entities
    )

    # 3. Deterministic urgency & false-alarm triage
    triage = evaluate_triage(
        raw_text=raw_text,
        entities=entities,
        resolution_confidence=confidence,
        has_po_or_sku=has_po_or_sku,
    )

    # 4. Deterministic blast-radius & backup ranking
    if triage.is_false_alarm:
        blast_radius = BlastRadiusResult(
            supplier_id=str(supplier.id) if supplier else None,
            supplier_name=supplier.name if supplier else None,
            supplier_erp_code=supplier.erp_code if supplier else None,
            delay_days=0,
            days_to_stockout=None,
            revenue_at_risk_usd=0.0,
        )
    else:
        blast_radius = await calculate_blast_radius(
            session=session,
            supplier=supplier,
            delay_days=triage.delay_days,
        )

    # 5. Confidence-based routing
    routing = decide_routing(
        is_false_alarm=triage.is_false_alarm,
        resolution_confidence=confidence,
        revenue_at_risk_usd=blast_radius.revenue_at_risk_usd,
        severity=triage.severity,
    )

    # Measure core NLP + Resolution + Blast-Radius pipeline latency separately from optional LLM call
    latency_ms = max(1, int((time.perf_counter() - t0) * 1000))

    # 6. Conditional LLM synthesis (ONLY for HITL_REVIEW)
    recommended_action: dict[str, Any] = {
        "triage_reasons": triage.reasons,
        "delay_days": triage.delay_days,
        "urgency_score": triage.urgency_score,
        "top_candidates": top_candidates,
        "blast_radius": blast_radius.to_dict(),
    }
    drafted_email: str | None = None
    llm_invoked = False

    if routing == RoutingDecision.HITL_REVIEW:
        tenant = await session.get(Tenant, tenant_id)
        tenant_name = tenant.name if tenant else "Apex Electronics Manufacturing"
        synthesis, used_live_llm = await synthesize_mitigation(
            raw_text=raw_text,
            blast_radius=blast_radius,
            severity=triage.severity.value,
            tenant_name=tenant_name,
            force_fallback=force_llm_fallback,
        )
        llm_invoked = True
        recommended_action["mitigation"] = {
            "executive_summary": synthesis.executive_summary,
            "recommended_option_id": synthesis.recommended_option_id,
            "rationale": synthesis.rationale,
            "expedite_email_subject": synthesis.expedite_email_subject,
            "llm_mode": "gemini_live" if used_live_llm else "deterministic_fallback",
        }
        drafted_email = (
            f"Subject: {synthesis.expedite_email_subject}\n\n"
            f"{synthesis.expedite_email_body}"
        )

    event = DisruptionEvent(
        tenant_id=tenant_id,
        source_type=source_type,
        raw_text=raw_text,
        language=language,
        extracted_entities=entities,
        resolved_supplier_id=supplier.id if supplier and not triage.is_false_alarm else None,
        resolution_confidence=round(confidence, 4),
        severity=triage.severity,
        days_to_stockout=blast_radius.days_to_stockout,
        revenue_at_risk_usd=blast_radius.revenue_at_risk_usd,
        routing_decision=routing,
        recommended_action=recommended_action,
        drafted_email=drafted_email,
        status=EventStatus.OPEN,
        processing_latency_ms=latency_ms,
        llm_invoked=llm_invoked,
    )
    session.add(event)
    await session.flush()

    # Audit log: INGESTED + routing action
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            event_id=event.id,
            actor=AuditActor.SYSTEM,
            action=AuditAction.INGESTED,
            details={
                "source_type": source_type.value,
                "language": language,
                "entities_count": len(entities),
                "latency_ms": latency_ms,
            },
        )
    )
    if routing == RoutingDecision.AUTO_LOGGED:
        session.add(
            AuditLog(
                tenant_id=tenant_id,
                event_id=event.id,
                actor=AuditActor.SYSTEM,
                action=AuditAction.AUTO_LOGGED,
                details={
                    "confidence": round(confidence, 4),
                    "revenue_at_risk_usd": blast_radius.revenue_at_risk_usd,
                },
            )
        )
    elif routing == RoutingDecision.HITL_REVIEW:
        session.add(
            AuditLog(
                tenant_id=tenant_id,
                event_id=event.id,
                actor=AuditActor.SYSTEM,
                action=AuditAction.ROUTED_HITL,
                details={
                    "confidence": round(confidence, 4),
                    "severity": triage.severity.value,
                    "revenue_at_risk_usd": blast_radius.revenue_at_risk_usd,
                },
            )
        )

    await session.flush()
    return event, blast_radius, top_candidates

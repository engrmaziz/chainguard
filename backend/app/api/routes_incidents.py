"""Incident triage, entity override, approval, audit log, and SSE stream routes."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AuditAction,
    AuditActor,
    AuditLog,
    DisruptionEvent,
    EventStatus,
    POStatus,
    PurchaseOrder,
    RoutingDecision,
    SourceType,
    Supplier,
    Tenant,
)
from app.db.rls import get_tenant_db, resolve_tenant_id
from app.db.session import get_raw_session
from app.engine.blast_radius import calculate_blast_radius
from app.engine.router import decide_routing, process_disruption_event
from app.llm.mitigation import synthesize_mitigation

router = APIRouter(tags=["incidents"])


class EventBroadcaster:
    """In-memory per-tenant pub/sub broadcaster for Server-Sent Events (SSE)."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    def subscribe(self, tenant_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._subscribers[tenant_id].add(q)
        return q

    def unsubscribe(self, tenant_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers[tenant_id].discard(q)

    async def publish(self, tenant_id: str, event_name: str, payload: dict[str, Any]) -> None:
        dead: list[asyncio.Queue[dict[str, Any]]] = []
        for q in self._subscribers.get(tenant_id, set()):
            try:
                q.put_nowait({"event": event_name, "data": payload})
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            self._subscribers[tenant_id].discard(q)


broadcaster = EventBroadcaster()


class IngestRequest(BaseModel):
    raw_text: str = Field(..., min_length=5, max_length=10000)
    source_type: SourceType = SourceType.EMAIL


class ApproveRequest(BaseModel):
    drafted_email: str | None = None
    selected_option_id: str | None = None
    operator_note: str | None = None


class EditMappingRequest(BaseModel):
    supplier_id: uuid.UUID


class DismissRequest(BaseModel):
    reason: str | None = None


def serialize_event(
    ev: DisruptionEvent,
    supplier: Supplier | None = None,
) -> dict[str, Any]:
    """Convert DisruptionEvent ORM instance into JSON-ready dict."""
    return {
        "id": str(ev.id),
        "tenant_id": str(ev.tenant_id),
        "source_type": ev.source_type.value if hasattr(ev.source_type, "value") else str(ev.source_type),
        "raw_text": ev.raw_text,
        "language": ev.language,
        "extracted_entities": ev.extracted_entities or [],
        "resolved_supplier_id": str(ev.resolved_supplier_id) if ev.resolved_supplier_id else None,
        "resolved_supplier_name": supplier.name if supplier else (
            (ev.recommended_action or {}).get("blast_radius", {}).get("supplier_name")
        ),
        "resolved_supplier_erp_code": supplier.erp_code if supplier else (
            (ev.recommended_action or {}).get("blast_radius", {}).get("supplier_erp_code")
        ),
        "resolution_confidence": round(float(ev.resolution_confidence), 4),
        "severity": ev.severity.value if hasattr(ev.severity, "value") else str(ev.severity),
        "days_to_stockout": round(float(ev.days_to_stockout), 2) if ev.days_to_stockout is not None else None,
        "revenue_at_risk_usd": round(float(ev.revenue_at_risk_usd), 2),
        "routing_decision": ev.routing_decision.value if hasattr(ev.routing_decision, "value") else str(ev.routing_decision),
        "recommended_action": ev.recommended_action or {},
        "drafted_email": ev.drafted_email,
        "status": ev.status.value if hasattr(ev.status, "value") else str(ev.status),
        "processing_latency_ms": int(ev.processing_latency_ms),
        "llm_invoked": bool(ev.llm_invoked),
        "created_at": ev.created_at.isoformat() if ev.created_at else None,
    }


@router.get("/tenants")
async def list_tenants(session: AsyncSession = Depends(get_raw_session)) -> list[dict[str, Any]]:
    """Return available tenants for the operator switcher."""
    rows = (await session.execute(select(Tenant).order_by(Tenant.name.asc()))).scalars().all()
    return [
        {"id": str(t.id), "name": t.name, "slug": t.slug}
        for t in rows
    ]


@router.get("/suppliers")
async def list_suppliers(
    db: tuple[AsyncSession, uuid.UUID] = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    """List all suppliers visible to the active tenant (RLS + explicit tenant_id filter)."""
    session, tenant_id = db
    rows = (
        await session.execute(
            select(Supplier)
            .where(Supplier.tenant_id == tenant_id)
            .order_by(Supplier.name.asc())
        )
    ).scalars().all()
    return [
        {
            "id": str(s.id),
            "erp_code": s.erp_code,
            "name": s.name,
            "aliases": s.aliases,
            "country": s.country,
            "primary_port": s.primary_port,
            "lead_time_days": s.lead_time_days,
            "reliability_score": s.reliability_score,
        }
        for s in rows
    ]


@router.post("/admin/bootstrap")
async def bootstrap_neon_db() -> dict[str, Any]:
    """Idempotent bootstrap endpoint (only seeds if the database has 0 tenants)."""
    from scripts.init_neon import bootstrap_database

    return await bootstrap_database(only_if_empty=True)


@router.get("/incidents/stream")
async def stream_incidents(
    tenant_id: str | None = Query(default=None),
) -> StreamingResponse:
    """Server-Sent Events endpoint for live disruption queue updates.

    On Vercel Serverless (VERCEL=1), emits a single connected event instructing
    the client to use 10s polling and closes cleanly to avoid 60s function timeouts.
    """
    resolved = str(resolve_tenant_id(tenant_id))

    if os.getenv("VERCEL") == "1":
        async def serverless_one_shot():
            yield (
                "event: connected\n"
                f"data: {json.dumps({'tenant_id': resolved, 'status': 'connected', 'mode': 'polling'})}\n\n"
            )

        return StreamingResponse(
            serverless_one_shot(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    queue = broadcaster.subscribe(resolved)

    async def event_generator():
        try:
            yield (
                "event: connected\n"
                f"data: {json.dumps({'tenant_id': resolved, 'status': 'subscribed', 'mode': 'sse'})}\n\n"
            )
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield (
                        f"event: {msg['event']}\n"
                        f"data: {json.dumps(msg['data'])}\n\n"
                    )
                except asyncio.TimeoutError:
                    yield "event: heartbeat\ndata: {}\n\n"
        finally:
            broadcaster.unsubscribe(resolved, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def _get_tenant_event(
    session: AsyncSession, event_id: uuid.UUID, tenant_id: uuid.UUID
) -> DisruptionEvent | None:
    return (
        await session.execute(
            select(DisruptionEvent).where(
                DisruptionEvent.id == event_id,
                DisruptionEvent.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()


async def _get_tenant_supplier(
    session: AsyncSession, supplier_id: uuid.UUID | None, tenant_id: uuid.UUID
) -> Supplier | None:
    if supplier_id is None:
        return None
    return (
        await session.execute(
            select(Supplier).where(
                Supplier.id == supplier_id,
                Supplier.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()


@router.get("/incidents")
async def list_incidents(
    routing_decision: RoutingDecision | None = Query(default=None),
    status: EventStatus | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: tuple[AsyncSession, uuid.UUID] = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    """Return live disruption queue sorted by revenue_at_risk_usd descending."""
    session, tenant_id = db
    stmt = (
        select(DisruptionEvent, Supplier)
        .outerjoin(
            Supplier,
            (DisruptionEvent.resolved_supplier_id == Supplier.id)
            & (Supplier.tenant_id == tenant_id),
        )
        .where(DisruptionEvent.tenant_id == tenant_id)
        .order_by(
            desc(DisruptionEvent.revenue_at_risk_usd),
            desc(DisruptionEvent.created_at),
        )
        .limit(limit)
    )
    if routing_decision is not None:
        stmt = stmt.where(DisruptionEvent.routing_decision == routing_decision)
    if status is not None:
        stmt = stmt.where(DisruptionEvent.status == status)

    rows = (await session.execute(stmt)).all()
    return [serialize_event(ev, sup) for ev, sup in rows]


@router.get("/incidents/{event_id}")
async def get_incident(
    event_id: uuid.UUID,
    db: tuple[AsyncSession, uuid.UUID] = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Fetch a single incident with full details and its audit logs."""
    session, tenant_id = db
    ev = await _get_tenant_event(session, event_id, tenant_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    sup = await _get_tenant_supplier(session, ev.resolved_supplier_id, tenant_id)
    logs = (
        await session.execute(
            select(AuditLog)
            .where(
                AuditLog.tenant_id == tenant_id,
                AuditLog.event_id == ev.id,
            )
            .order_by(desc(AuditLog.created_at))
        )
    ).scalars().all()
    data = serialize_event(ev, sup)
    data["audit_logs"] = [
        {
            "id": str(lg.id),
            "actor": lg.actor.value if hasattr(lg.actor, "value") else str(lg.actor),
            "action": lg.action.value if hasattr(lg.action, "value") else str(lg.action),
            "details": lg.details,
            "created_at": lg.created_at.isoformat() if lg.created_at else None,
        }
        for lg in logs
    ]
    return data


@router.post("/incidents/ingest")
async def ingest_incident(
    payload: IngestRequest,
    db: tuple[AsyncSession, uuid.UUID] = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Ingest a disruption alert, run the full NLP + blast-radius + routing pipeline, and broadcast via SSE."""
    session, tenant_id = db
    event, _br, _cands = await process_disruption_event(
        session=session,
        tenant_id=tenant_id,
        raw_text=payload.raw_text,
        source_type=payload.source_type,
    )
    sup = await _get_tenant_supplier(session, event.resolved_supplier_id, tenant_id)
    serialized = serialize_event(event, sup)
    await broadcaster.publish(str(tenant_id), "incident_created", serialized)
    return serialized


@router.post("/incidents/{event_id}/approve")
async def approve_incident(
    event_id: uuid.UUID,
    payload: ApproveRequest = ApproveRequest(),
    db: tuple[AsyncSession, uuid.UUID] = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Approve mitigation, update affected POs to SPLIT_EXPEDITED, and write audit log."""
    session, tenant_id = db
    ev = await _get_tenant_event(session, event_id, tenant_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Incident not found")

    ev.status = EventStatus.APPROVED
    if payload.drafted_email is not None:
        ev.drafted_email = payload.drafted_email

    updated_po_numbers: list[str] = []
    if ev.resolved_supplier_id is not None:
        pos = (
            await session.execute(
                select(PurchaseOrder).where(
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrder.supplier_id == ev.resolved_supplier_id,
                    PurchaseOrder.status.in_([POStatus.IN_TRANSIT, POStatus.DELAYED]),
                )
            )
        ).scalars().all()
        for po in pos:
            po.status = POStatus.SPLIT_EXPEDITED
            updated_po_numbers.append(po.po_number)

    session.add(
        AuditLog(
            tenant_id=tenant_id,
            event_id=ev.id,
            actor=AuditActor.OPERATOR,
            action=AuditAction.APPROVED,
            details={
                "selected_option_id": payload.selected_option_id,
                "updated_pos": updated_po_numbers,
                "operator_note": payload.operator_note,
            },
        )
    )
    await session.flush()

    sup = await _get_tenant_supplier(session, ev.resolved_supplier_id, tenant_id)
    serialized = serialize_event(ev, sup)
    await broadcaster.publish(str(tenant_id), "incident_updated", serialized)
    return serialized


@router.post("/incidents/{event_id}/edit-mapping")
@router.patch("/incidents/{event_id}/mapping")
async def edit_incident_mapping(
    event_id: uuid.UUID,
    payload: EditMappingRequest,
    db: tuple[AsyncSession, uuid.UUID] = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Override resolved supplier, recalculate blast radius & backup options live, and write audit log."""
    session, tenant_id = db
    ev = await _get_tenant_event(session, event_id, tenant_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Incident not found")

    new_supplier = await _get_tenant_supplier(session, payload.supplier_id, tenant_id)
    if new_supplier is None:
        raise HTTPException(status_code=404, detail="Supplier not found in tenant")

    prev_supplier_id = str(ev.resolved_supplier_id) if ev.resolved_supplier_id else None
    delay_days = int((ev.recommended_action or {}).get("delay_days") or 7)
    blast_radius = await calculate_blast_radius(
        session=session,
        supplier=new_supplier,
        delay_days=delay_days,
    )

    ev.resolved_supplier_id = new_supplier.id
    ev.resolution_confidence = 1.0
    ev.days_to_stockout = blast_radius.days_to_stockout
    ev.revenue_at_risk_usd = blast_radius.revenue_at_risk_usd
    ev.status = EventStatus.EDITED
    ev.routing_decision = decide_routing(
        is_false_alarm=False,
        resolution_confidence=1.0,
        revenue_at_risk_usd=blast_radius.revenue_at_risk_usd,
        severity=ev.severity,
    )

    rec = dict(ev.recommended_action or {})
    rec["blast_radius"] = blast_radius.to_dict()

    tenant = await session.get(Tenant, tenant_id)
    synthesis, used_live = await synthesize_mitigation(
        raw_text=ev.raw_text,
        blast_radius=blast_radius,
        severity=ev.severity.value if hasattr(ev.severity, "value") else str(ev.severity),
        tenant_name=tenant.name if tenant else "Apex Electronics Manufacturing",
    )
    rec["mitigation"] = {
        "executive_summary": synthesis.executive_summary,
        "recommended_option_id": synthesis.recommended_option_id,
        "rationale": synthesis.rationale,
        "expedite_email_subject": synthesis.expedite_email_subject,
        "llm_mode": "gemini_live" if used_live else "deterministic_fallback",
    }
    ev.recommended_action = rec
    ev.drafted_email = (
        f"Subject: {synthesis.expedite_email_subject}\n\n"
        f"{synthesis.expedite_email_body}"
    )

    session.add(
        AuditLog(
            tenant_id=tenant_id,
            event_id=ev.id,
            actor=AuditActor.OPERATOR,
            action=AuditAction.EDITED_MAPPING,
            details={
                "previous_supplier_id": prev_supplier_id,
                "new_supplier_id": str(new_supplier.id),
                "new_supplier_name": new_supplier.name,
                "recalculated_revenue_at_risk_usd": blast_radius.revenue_at_risk_usd,
            },
        )
    )
    await session.flush()

    serialized = serialize_event(ev, new_supplier)
    await broadcaster.publish(str(tenant_id), "incident_updated", serialized)
    return serialized


@router.post("/incidents/{event_id}/dismiss")
async def dismiss_incident(
    event_id: uuid.UUID,
    payload: DismissRequest = DismissRequest(),
    db: tuple[AsyncSession, uuid.UUID] = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Dismiss incident as false alarm / non-actionable and write audit log."""
    session, tenant_id = db
    ev = await _get_tenant_event(session, event_id, tenant_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Incident not found")

    ev.status = EventStatus.DISMISSED
    ev.routing_decision = RoutingDecision.FALSE_ALARM

    session.add(
        AuditLog(
            tenant_id=tenant_id,
            event_id=ev.id,
            actor=AuditActor.OPERATOR,
            action=AuditAction.DISMISSED,
            details={"reason": payload.reason or "Operator dismissed as false alarm"},
        )
    )
    await session.flush()

    sup = await _get_tenant_supplier(session, ev.resolved_supplier_id, tenant_id)
    serialized = serialize_event(ev, sup)
    await broadcaster.publish(str(tenant_id), "incident_updated", serialized)
    return serialized


@router.get("/audit-logs")
async def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    db: tuple[AsyncSession, uuid.UUID] = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    """Return tenant-scoped audit trail sorted newest first."""
    session, tenant_id = db
    rows = (
        await session.execute(
            select(AuditLog)
            .where(AuditLog.tenant_id == tenant_id)
            .order_by(desc(AuditLog.created_at))
            .limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": str(lg.id),
            "event_id": str(lg.event_id),
            "actor": lg.actor.value if hasattr(lg.actor, "value") else str(lg.actor),
            "action": lg.action.value if hasattr(lg.action, "value") else str(lg.action),
            "details": lg.details,
            "created_at": lg.created_at.isoformat() if lg.created_at else None,
        }
        for lg in rows
    ]

"""Chaos simulation endpoint for injecting realistic messy alerts live via SSE."""

from __future__ import annotations

import json
import random
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes_incidents import broadcaster, serialize_event
from app.config import NORDIC_TENANT_ID
from app.db.models import SourceType, Supplier
from app.db.rls import get_tenant_db
from app.engine.router import process_disruption_event

router = APIRouter(tags=["simulate"])

NORDIC_CHAOS_POOL: list[dict[str, str]] = [
    {
        "source_type": "EMAIL",
        "raw_text": "URGENT: Uppsala Precision Optics (UPP-OPT-01) reports a 14-day production halt due to cleanroom power outage affecting PO-9101 and PO-9102. Immediate stockout risk on surgical lenses.",
    },
    {
        "source_type": "CARRIER_NOTE",
        "raw_text": "ACHTUNG: Hafen Hamburg Streik blockiert Container von Rhine MedComponents GmbH. Erwartete Verspätung: 11 Tage für PO-9104.",
    },
    {
        "source_type": "PDF_OCR",
        "raw_text": "CARRIER N0TICE // B/L #77412 // SUPPLlER: Aarhus BioPolymers A/S // STATUS: CUSTOMS HOLD AT ROTTERDAM // DELAY: 9 days // REF PO-9105",
    },
    {
        "source_type": "NEWS",
        "raw_text": "Gothenburg Maritime Museum opens annual summer festival with record tourism attendance; port commercial operations unaffected.",
    },
    {
        "source_type": "EMAIL",
        "raw_text": "Notice from Bergen CryoTech: minor weather delay of 2 days on coastal feeder vessel for PO-9107. No line stoppage expected.",
    },
]


def _load_golden_pool() -> list[dict[str, Any]]:
    golden_path = Path(__file__).resolve().parents[2] / "evals" / "golden_dataset.json"
    if golden_path.exists():
        try:
            data = json.loads(golden_path.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return data
        except Exception:
            pass
    return []


@router.post("/simulate/random")
async def simulate_random_chaos(
    db: tuple[AsyncSession, uuid.UUID] = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Inject a random realistic disruption alert from the chaos pool and stream it live via SSE."""
    session, tenant_id = db

    if str(tenant_id) == NORDIC_TENANT_ID:
        sample = random.choice(NORDIC_CHAOS_POOL)
        raw_text = sample["raw_text"]
        source_type = SourceType(sample.get("source_type", "EMAIL"))
    else:
        pool = _load_golden_pool()
        if pool:
            sample = random.choice(pool)
            raw_text = sample["raw_text"]
            source_type = SourceType(sample.get("source_type", "EMAIL"))
        else:
            raw_text = (
                "URGENT: Shenzhen MicroTech reports a 12-day factory power outage impacting "
                "PO-8001 and SKU-MCU-400. Vessel ETD pushed back by 12 days."
            )
            source_type = SourceType.EMAIL

    event, _blast_radius, _cands = await process_disruption_event(
        session=session,
        tenant_id=tenant_id,
        raw_text=raw_text,
        source_type=source_type,
    )
    from sqlalchemy import select

    sup = (
        (
            await session.execute(
                select(Supplier).where(
                    Supplier.id == event.resolved_supplier_id,
                    Supplier.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if event.resolved_supplier_id
        else None
    )
    serialized = serialize_event(event, sup)
    await broadcaster.publish(str(tenant_id), "incident_created", serialized)
    return serialized

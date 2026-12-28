"""Balanced chaos simulation endpoint (60% HITL, 20% Auto-Logged, 20% False Alarm)."""

from __future__ import annotations

import json
import random
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes_incidents import broadcaster, serialize_event
from app.config import NORDIC_TENANT_ID
from app.db.models import SourceType, Supplier
from app.db.rls import get_tenant_db
from app.engine.router import process_disruption_event

router = APIRouter(tags=["simulate"])

# High-confidence minor 1-day delays on buffered SKUs -> AUTO_LOGGED (zero LLM call)
APEX_AUTO_LOGGED_POOL: list[dict[str, str]] = [
    {
        "source_type": "EMAIL",
        "raw_text": "Routine update from Munich Precision Sensors GmbH (DE-MUNICH-06): minor 1-day transit delay on PO-8031 due to coastal fog. Safety stock remains healthy.",
    },
    {
        "source_type": "CARRIER_NOTE",
        "raw_text": "Carrier advisory for Austin Silicon Labs Inc. (US-AUSTIN-10): 1-day minor weather delay on domestic truck for PO-8047. No production impact expected.",
    },
    {
        "source_type": "EMAIL",
        "raw_text": "FYI from Monterrey Enclosures S.A. (MX-MTY-13): customs paperwork verification adds a 1-day minor delay to PO-8061. Warehouse stock covers runway.",
    },
    {
        "source_type": "EMAIL",
        "raw_text": "Notice from Kyoto Ceramic Inductors KK (JP-KYOTO-15): 1-day feeder vessel schedule adjustment on PO-8071. Normal operations continue.",
    },
    {
        "source_type": "CARRIER_NOTE",
        "raw_text": "Update from Stuttgart Power Electronics GmbH (DE-STR-17): 1-day minor port gate delay at Bremerhaven affecting PO-8081.",
    },
]

# Regional news mentioning a port/city without affecting any supplier/PO -> FALSE_ALARM (zero LLM call)
APEX_FALSE_ALARM_POOL: list[dict[str, str]] = [
    {
        "source_type": "NEWS",
        "raw_text": "Shenzhen international tech expo opens downtown with 40,000 visitors; local hotels and tourism report record attendance and normal operations.",
    },
    {
        "source_type": "NEWS",
        "raw_text": "Port of Rotterdam celebrates annual Maritime Festival this weekend with historic tall ships; commercial container terminals remain completely unaffected.",
    },
    {
        "source_type": "NEWS",
        "raw_text": "Busan International Film Festival announces autumn lineup and waterfront cultural events across Haeundae district.",
    },
    {
        "source_type": "NEWS",
        "raw_text": "Osaka city council approves new riverside public park and marathon route for spring tourism season with no operational impact on industrial zones.",
    },
    {
        "source_type": "NEWS",
        "raw_text": "Singapore waterfront ribbon cutting opens new green pedestrian bridge; port shipping lanes unaffected.",
    },
]

NORDIC_HITL_POOL: list[dict[str, str]] = [
    {
        "source_type": "EMAIL",
        "raw_text": "URGENT: Uppsala Precision Optics (UPP-OPT-01) reports a 14-day production halt due to cleanroom power outage affecting PO-9101 and PO-9102. Immediate stockout risk on surgical lenses.",
    },
    {
        "source_type": "CARRIER_NOTE",
        "raw_text": "ACHTUNG: Hafen Hamburg Streik blockiert Container von Rhine MedComponents GmbH. Erwartete Verspätung: 11 Tage für PO-9105.",
    },
    {
        "source_type": "PDF_OCR",
        "raw_text": "CARRIER N0TICE // B/L #77412 // SUPPLlER: Aarhus BioPolymers A/S // STATUS: CUSTOMS HOLD AT ROTTERDAM // DELAY: 9 days // REF PO-9109",
    },
]

NORDIC_AUTO_LOGGED_POOL: list[dict[str, str]] = [
    {
        "source_type": "EMAIL",
        "raw_text": "Routine update from Bergen CryoTech AS (NO-BCT-04): minor 1-day weather delay on coastal feeder vessel for PO-9113. Buffer inventory covers schedule.",
    },
    {
        "source_type": "EMAIL",
        "raw_text": "Notice from Tampere Sensorics Oy (FI-TMP-05): 1-day minor ferry rescheduling out of Helsinki for PO-9117. No line stoppage expected.",
    },
]

NORDIC_FALSE_ALARM_POOL: list[dict[str, str]] = [
    {
        "source_type": "NEWS",
        "raw_text": "Gothenburg Maritime Museum opens annual summer festival with record tourism attendance; port commercial operations unaffected.",
    },
    {
        "source_type": "NEWS",
        "raw_text": "Helsinki waterfront hosts Nordic design conference keynote and charity gala; regional freight terminals report normal operations.",
    },
]


def _load_golden_hitl_pool() -> list[dict[str, Any]]:
    golden_path = Path(__file__).resolve().parents[2] / "evals" / "golden_dataset.json"
    if golden_path.exists():
        try:
            data = json.loads(golden_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                hitl_items = [item for item in data if not item.get("is_false_alarm")]
                if hitl_items:
                    return hitl_items
        except Exception:
            pass
    return [
        {
            "source_type": "EMAIL",
            "raw_text": "URGENT: Shenzhen MicroTech reports a 12-day factory power outage impacting PO-8001 and SKU-MCU-400.",
        }
    ]


@router.post("/simulate/random")
async def simulate_random_chaos(
    db: tuple[AsyncSession, uuid.UUID] = Depends(get_tenant_db),
) -> dict[str, Any]:
    """
    Inject a realistic alert from a balanced 60% HITL / 20% AUTO_LOGGED / 20% FALSE_ALARM pool
    and broadcast it live via SSE.
    """
    session, tenant_id = db
    bucket = random.choices(
        population=["HITL", "AUTO", "FALSE_ALARM"],
        weights=[0.60, 0.20, 0.20],
        k=1,
    )[0]

    if str(tenant_id) == NORDIC_TENANT_ID:
        if bucket == "AUTO":
            sample = random.choice(NORDIC_AUTO_LOGGED_POOL)
        elif bucket == "FALSE_ALARM":
            sample = random.choice(NORDIC_FALSE_ALARM_POOL)
        else:
            sample = random.choice(NORDIC_HITL_POOL)
    else:
        if bucket == "AUTO":
            sample = random.choice(APEX_AUTO_LOGGED_POOL)
        elif bucket == "FALSE_ALARM":
            sample = random.choice(APEX_FALSE_ALARM_POOL)
        else:
            sample = random.choice(_load_golden_hitl_pool())

    raw_text = sample["raw_text"]
    source_type = SourceType(sample.get("source_type", "EMAIL"))

    event, _blast_radius, _cands = await process_disruption_event(
        session=session,
        tenant_id=tenant_id,
        raw_text=raw_text,
        source_type=source_type,
    )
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

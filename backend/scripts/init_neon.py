"""One-command zero-PyTorch Neon Free bootstrap script.

Runs database initialization / RLS setup and idempotently seeds:
- 2 tenants (Apex Electronics Manufacturing, Nordic MedTech Systems)
- 25 suppliers (name_embedding=None in serverless mode; zero PyTorch required)
- 30+ backup suppliers
- 80 SKUs
- 120 active Purchase Orders
- 12 demo disruption events in Apex + 3 in Nordic
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# Ensure zero-PyTorch serverless mode by default when invoked standalone
os.environ.setdefault("NLP_MODE", "serverless")

from sqlalchemy import func, select

from app.config import DEFAULT_DEMO_TENANT_ID, NORDIC_TENANT_ID
from app.db.models import (
    BackupSupplier,
    DisruptionEvent,
    POStatus,
    PurchaseOrder,
    SKU,
    SourceType,
    Supplier,
    Tenant,
)
from app.db.rls import init_rls, set_tenant_context
from app.db.session import dispose_engine, get_engine, get_session_factory, init_db
from app.engine.router import process_disruption_event
from scripts.seed_chaos import (
    APEX_SUPPLIERS,
    BACKUP_TEMPLATES,
    NORDIC_SUPPLIERS,
    SKU_PREFIXES_APEX,
    SKU_PREFIXES_NORDIC,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("init_neon")

APEX_UUID = uuid.UUID(DEFAULT_DEMO_TENANT_ID)
NORDIC_UUID = uuid.UUID(NORDIC_TENANT_ID)


async def bootstrap_database(only_if_empty: bool = False) -> dict[str, Any]:
    """
    Idempotently initialize schema, RLS policies, and demo ERP/incident data
    without importing PyTorch or SentenceTransformers.
    """
    await init_db()
    await init_rls(get_engine())
    factory = get_session_factory()

    async with factory() as session:
        async with session.begin():
            tenant_count = (
                await session.execute(select(func.count()).select_from(Tenant))
            ).scalar_one()
            if only_if_empty and tenant_count > 0:
                return {
                    "status": "already_initialized",
                    "tenants": int(tenant_count),
                }

            for tid, name, slug in (
                (APEX_UUID, "Apex Electronics Manufacturing", "apex-electronics"),
                (NORDIC_UUID, "Nordic MedTech Systems", "nordic-medtech"),
            ):
                if await session.get(Tenant, tid) is None:
                    session.add(Tenant(id=tid, name=name, slug=slug))
            await session.flush()

            sup_count = (
                await session.execute(select(func.count()).select_from(Supplier))
            ).scalar_one()

            if sup_count < 25:
                logger.info("Seeding 25 suppliers, backup suppliers, 80 SKUs, and 120 POs (zero-PyTorch)...")
                all_sup_defs = [
                    (APEX_UUID, s) for s in APEX_SUPPLIERS
                ] + [
                    (NORDIC_UUID, s) for s in NORDIC_SUPPLIERS
                ]

                apex_suppliers_db: list[Supplier] = []
                nordic_suppliers_db: list[Supplier] = []

                for idx, (tid, sdef) in enumerate(all_sup_defs):
                    erp_code, name, aliases, country, port, lead, rel = sdef
                    sup = Supplier(
                        tenant_id=tid,
                        erp_code=erp_code,
                        name=name,
                        aliases=aliases,
                        country=country,
                        primary_port=port,
                        lead_time_days=lead,
                        reliability_score=rel,
                        name_embedding=None,
                    )
                    session.add(sup)
                    await session.flush()

                    if tid == APEX_UUID:
                        apex_suppliers_db.append(sup)
                    else:
                        nordic_suppliers_db.append(sup)

                    b1 = BACKUP_TEMPLATES[idx % len(BACKUP_TEMPLATES)]
                    session.add(
                        BackupSupplier(
                            tenant_id=tid,
                            primary_supplier_id=sup.id,
                            erp_code=f"{b1[0]}-{idx+1:02d}",
                            name=b1[1],
                            country=b1[2],
                            air_freight_lead_days=b1[3],
                            air_freight_cost_usd=b1[4],
                            sea_freight_lead_days=b1[5],
                            sea_freight_cost_usd=b1[6],
                            unit_cost_delta_pct=b1[7],
                        )
                    )
                    if idx % 3 == 0:
                        b2 = BACKUP_TEMPLATES[(idx + 2) % len(BACKUP_TEMPLATES)]
                        session.add(
                            BackupSupplier(
                                tenant_id=tid,
                                primary_supplier_id=sup.id,
                                erp_code=f"{b2[0]}-ALT-{idx+1:02d}",
                                name=f"{b2[1]} (Secondary Hub)",
                                country=b2[2],
                                air_freight_lead_days=b2[3] + 1,
                                air_freight_cost_usd=b2[4] * 1.15,
                                sea_freight_lead_days=b2[5] + 2,
                                sea_freight_cost_usd=b2[6] * 0.9,
                                unit_cost_delta_pct=b2[7] + 1.5,
                            )
                        )

                apex_skus: list[SKU] = []
                for i in range(65):
                    pref, label, base_margin = SKU_PREFIXES_APEX[i % len(SKU_PREFIXES_APEX)]
                    if i < 15:
                        burn = 140.0 + (i % 5) * 35.0
                        stock = int(burn * (4 + (i % 3)))
                        margin = base_margin * 1.8
                    else:
                        burn = 35.0 + (i % 7) * 15.0
                        stock = int(burn * (7 + (i % 6)))
                        margin = base_margin

                    sku_code = f"SKU-{pref}-{100 + i}"
                    if i == 3:
                        sku_code = "SKU-CAP-104"
                    elif i == 7:
                        sku_code = "SKU-BAT-201"
                    elif i == 0:
                        sku_code = "SKU-MCU-400"

                    sku = SKU(
                        tenant_id=APEX_UUID,
                        sku_code=sku_code,
                        name=f"{label} Rev-{1 + (i % 4)}",
                        current_stock=stock,
                        daily_burn_rate=burn,
                        safety_stock_days=5,
                        unit_margin_usd=round(margin, 2),
                    )
                    session.add(sku)
                    apex_skus.append(sku)

                nordic_skus: list[SKU] = []
                for i in range(15):
                    pref, label, base_margin = SKU_PREFIXES_NORDIC[i % len(SKU_PREFIXES_NORDIC)]
                    burn = 22.0 + (i % 4) * 8.0
                    stock = int(burn * (5 + (i % 4)))
                    sku = SKU(
                        tenant_id=NORDIC_UUID,
                        sku_code=f"SKU-MED-{pref}-{200 + i}",
                        name=f"{label} MK-{1 + (i % 3)}",
                        current_stock=stock,
                        daily_burn_rate=burn,
                        safety_stock_days=6,
                        unit_margin_usd=round(base_margin, 2),
                    )
                    session.add(sku)
                    nordic_skus.append(sku)

                await session.flush()

                today = date.today()
                po_num = 8001
                for s_idx, sup in enumerate(apex_suppliers_db):
                    for k in range(5):
                        sku = apex_skus[(s_idx * 3 + k) % len(apex_skus)]
                        if sup.erp_code in ("SZ-MTECH-09", "TW-HWF-01", "KR-BUSAN-02", "CN-SUZHOU-08", "KR-SEOUL-20"):
                            sku = apex_skus[(s_idx + k) % 15]
                            eta = today + timedelta(days=3 + k)
                            qty = 1200 + k * 300
                        else:
                            eta = today + timedelta(days=4 + (k * 2))
                            qty = 400 + k * 150

                        session.add(
                            PurchaseOrder(
                                tenant_id=APEX_UUID,
                                po_number=f"PO-{po_num}",
                                supplier_id=sup.id,
                                sku_id=sku.id,
                                quantity=qty,
                                expected_eta=eta,
                                status=POStatus.IN_TRANSIT if k % 4 != 3 else POStatus.DELAYED,
                            )
                        )
                        po_num += 1

                po_num_n = 9101
                for s_idx, sup in enumerate(nordic_suppliers_db):
                    for k in range(4):
                        sku = nordic_skus[(s_idx * 3 + k) % len(nordic_skus)]
                        session.add(
                            PurchaseOrder(
                                tenant_id=NORDIC_UUID,
                                po_number=f"PO-{po_num_n}",
                                supplier_id=sup.id,
                                sku_id=sku.id,
                                quantity=250 + k * 75,
                                expected_eta=today + timedelta(days=4 + k * 2),
                                status=POStatus.IN_TRANSIT,
                            )
                        )
                        po_num_n += 1

                await session.flush()

    # Pre-populate 12 demo incidents in Apex
    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, APEX_UUID)
            ev_count = (
                await session.execute(select(func.count()).select_from(DisruptionEvent))
            ).scalar_one()
            if ev_count < 12:
                golden_path = BACKEND_ROOT / "evals" / "golden_dataset.json"
                golden = json.loads(golden_path.read_text(encoding="utf-8"))
                sample_ids = [
                    "G46", "G47", "G48", "G49", "G50",
                    "G16", "G17", "G18",
                    "G26", "G05",
                    "G36", "G37",
                ]
                by_id = {item["id"]: item for item in golden}
                for gid in sample_ids:
                    item = by_id[gid]
                    await process_disruption_event(
                        session=session,
                        tenant_id=APEX_UUID,
                        raw_text=item["raw_text"],
                        source_type=SourceType(item["source_type"]),
                        force_llm_fallback=True,
                    )

    # Pre-populate 3 demo incidents in Nordic
    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, NORDIC_UUID)
            n_count = (
                await session.execute(select(func.count()).select_from(DisruptionEvent))
            ).scalar_one()
            if n_count == 0:
                nordic_samples = [
                    (
                        SourceType.EMAIL,
                        "URGENT: Uppsala Precision Optics (UPP-OPT-01) reports a 14-day production halt due to cleanroom power outage affecting PO-9101 and PO-9102.",
                    ),
                    (
                        SourceType.CARRIER_NOTE,
                        "ACHTUNG: Hafen Hamburg Streik blockiert Container von Rhine MedComponents GmbH. Erwartete Verspätung: 11 Tage für PO-9105.",
                    ),
                    (
                        SourceType.NEWS,
                        "Gothenburg Maritime Museum opens annual summer festival with record tourism attendance; commercial terminals unaffected.",
                    ),
                ]
                for stype, text_msg in nordic_samples:
                    await process_disruption_event(
                        session=session,
                        tenant_id=NORDIC_UUID,
                        raw_text=text_msg,
                        source_type=stype,
                        force_llm_fallback=True,
                    )

    return {
        "status": "bootstrapped",
        "tenants": 2,
        "suppliers": 25,
        "skus": 80,
        "purchase_orders": 120,
        "demo_incidents": 15,
    }


async def _main() -> None:
    result = await bootstrap_database(only_if_empty=False)
    await dispose_engine()
    logger.info("Neon bootstrap complete: %s", result)


if __name__ == "__main__":
    asyncio.run(_main())

"""Idempotent Synthetic Chaos Seeder for ChainGuard.

Seeds:
- 2 tenants: Apex Electronics Manufacturing (default demo) & Nordic MedTech Systems
- 25 suppliers (20 Apex, 5 Nordic) with BAAI/bge-small-en-v1.5 384-dim embeddings
- 30 backup suppliers (air & sea freight costs/lead times)
- 80 SKUs (65 Apex, 15 Nordic) with realistic burn rates & tight safety stock
- 120 active Purchase Orders (100 Apex, 20 Nordic)
- 12 pre-populated processed disruption events in the demo tenant
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

# Allow running directly as `python scripts/seed_chaos.py`
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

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
from app.nlp.resolver import get_embedder

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("seed_chaos")

APEX_UUID = uuid.UUID(DEFAULT_DEMO_TENANT_ID)
NORDIC_UUID = uuid.UUID(NORDIC_TENANT_ID)

APEX_SUPPLIERS = [
    ("SZ-MTECH-09", "Shenzhen MicroTech Semiconductor Co.", ["Shenzhen MicroTech", "SZ MicroTech", "MicroTech SZ", "SZ-MTECH"], "China", "Port of Shenzhen", 18, 0.88),
    ("TW-HWF-01", "Hsinchu Wafer Fab Corp.", ["Hsinchu Wafer Fab", "HWF", "Hsinchu Fab", "Taiwan Wafer"], "Taiwan", "Port of Kaohsiung", 21, 0.94),
    ("KR-BUSAN-02", "Busan Displays Ltd.", ["Busan Displays", "Busan Displayz", "BDL Korea", "Busan OLED"], "South Korea", "Port of Busan", 16, 0.91),
    ("JP-OSAKA-03", "Osaka Capacitor Corp.", ["Osaka Capacitor", "OCC Japan", "Osaka Caps"], "Japan", "Port of Osaka", 14, 0.96),
    ("MY-PENANG-04", "Penang Assembly Solutions Sdn Bhd", ["Penang Assembly Solutions", "PAS", "Penang Assembly"], "Malaysia", "Port of Penang", 15, 0.90),
    ("MX-GDL-05", "Guadalajara Harnesses SA de CV", ["Guadalajara Harnesses SA", "GDL Harnesses", "Guadalajara Wire"], "Mexico", "Port of Manzanillo", 10, 0.86),
    ("DE-MUNICH-06", "Munich Precision Sensors GmbH", ["Munich Precision Sensors", "MPS", "Munich Sensors"], "Germany", "Port of Hamburg", 12, 0.95),
    ("VN-HANOI-07", "Hanoi PCB Works JSC", ["Hanoi PCB Works", "Hanoi PCB", "HPW Vietnam"], "Vietnam", "Port of Haiphong", 17, 0.87),
    ("CN-SUZHOU-08", "Suzhou Battery Tech Co. Ltd.", ["Suzhou Battery Tech", "SBT", "Suzhou Cells"], "China", "Port of Shanghai", 19, 0.85),
    ("US-AUSTIN-10", "Austin Silicon Labs Inc.", ["Austin Silicon Labs", "ASL", "Austin Silicon"], "United States", "Port of Houston", 7, 0.97),
    ("IN-BLR-11", "Bangalore Firmware & Modules Pvt Ltd", ["Bangalore Firmware & Modules", "BFM", "Bangalore Modules"], "India", "Port of Chennai", 18, 0.89),
    ("NL-RTM-12", "Rotterdam Connectors BV", ["Rotterdam Connectors", "RCBV", "RTM Connectors"], "Netherlands", "Port of Rotterdam", 11, 0.93),
    ("MX-MTY-13", "Monterrey Enclosures S.A.", ["Monterrey Enclosures", "MTY-ENC", "Monterrey Metal"], "Mexico", "Port of Laredo", 9, 0.88),
    ("SG-PHOTON-14", "Singapore Photonics Pte Ltd", ["Singapore Photonics Pte", "SG-PHO", "SG Photonics"], "Singapore", "Port of Singapore", 13, 0.95),
    ("JP-KYOTO-15", "Kyoto Ceramic Inductors KK", ["Kyoto Ceramic Inductors", "KCI", "Kyoto Ceramics"], "Japan", "Port of Kobe", 14, 0.96),
    ("CN-DG-16", "Dongguan Thermal Modules Ltd.", ["Dongguan Thermal Modules", "DG Thermal", "Dongguan Cooling"], "China", "Port of Yantian", 17, 0.86),
    ("DE-STR-17", "Stuttgart Power Electronics GmbH", ["Stuttgart Power Electronics", "SPE GmbH", "Stuttgart Power"], "Germany", "Port of Bremerhaven", 12, 0.94),
    ("MX-TIJ-18", "Tijuana Cable Assemblies SA", ["Tijuana Cable Assemblies", "TIJ Cables", "Tijuana Cables"], "Mexico", "Port of Ensenada", 8, 0.87),
    ("CZ-PRG-19", "Prague Optics s.r.o.", ["Prague Optics", "PRG Optics", "Prague Lenses"], "Czech Republic", "Port of Hamburg", 13, 0.92),
    ("KR-SEOUL-20", "Seoul Memory Systems Inc.", ["Seoul Memory Systems", "SMS Korea", "Seoul DRAM"], "South Korea", "Port of Incheon", 15, 0.93),
]

NORDIC_SUPPLIERS = [
    ("UPP-OPT-01", "Uppsala Precision Optics AB", ["Uppsala Precision Optics", "UPO Sweden", "Uppsala Optics"], "Sweden", "Port of Gothenburg", 11, 0.95),
    ("DE-RMC-02", "Rhine MedComponents GmbH", ["Rhine MedComponents", "RMC Germany", "Rhine Med"], "Germany", "Port of Hamburg", 10, 0.94),
    ("DK-ABP-03", "Aarhus BioPolymers A/S", ["Aarhus BioPolymers", "ABP Denmark", "Aarhus Bio"], "Denmark", "Port of Aarhus", 12, 0.92),
    ("NO-BCT-04", "Bergen CryoTech AS", ["Bergen CryoTech", "BCT Norway", "Bergen Cryo"], "Norway", "Port of Bergen", 13, 0.91),
    ("FI-TMP-05", "Tampere Sensorics Oy", ["Tampere Sensorics", "TMP Finland", "Tampere Sensors"], "Finland", "Port of Helsinki", 12, 0.93),
]

BACKUP_TEMPLATES = [
    ("BK-US-A", "Phoenix Rapid Micro Inc.", "United States", 3, 6200.0, 12, 1800.0, 6.5),
    ("BK-JP-B", "Nagoya Precision Backup KK", "Japan", 4, 7400.0, 14, 2100.0, 5.0),
    ("BK-DE-C", "Frankfurt Flex Supply GmbH", "Germany", 3, 6800.0, 11, 1950.0, 7.2),
    ("BK-SG-D", "Jurong Express Components Pte", "Singapore", 4, 5900.0, 13, 1650.0, 4.8),
    ("BK-MX-E", "Queretaro Nearshore Mfg SA", "Mexico", 2, 4800.0, 9, 1400.0, 5.5),
]

SKU_PREFIXES_APEX = [
    ("MCU", "32-bit ARM Microcontroller", 18.0),
    ("WAF", "300mm Epitaxial Silicon Wafer", 85.0),
    ("DSP", "AMOLED Industrial Display Panel", 42.0),
    ("CAP", "High-Voltage MLCC Capacitor Array", 6.5),
    ("SNS", "MEMS Inertial Sensor Module", 24.0),
    ("HRN", "Shielded Automotive Wire Harness", 19.0),
    ("PCB", "8-Layer HDI Rigid-Flex PCB", 28.0),
    ("BAT", "21700 High-Density Li-Ion Pack", 54.0),
    ("CON", "IP68 Industrial Circular Connector", 14.0),
    ("ENC", "CNC Anodized Aluminum Enclosure", 31.0),
    ("OPT", "100G QSFP28 Optical Transceiver", 68.0),
    ("IND", "High-Current Ceramic Power Inductor", 11.0),
    ("THM", "Vapor Chamber Thermal Module", 22.0),
    ("PWR", "SiC MOSFET Power Inverter Stage", 49.0),
    ("CBL", "Coaxial RF Interconnect Assembly", 15.0),
    ("MEM", "LPDDR5X 16GB Industrial DRAM", 62.0),
]

SKU_PREFIXES_NORDIC = [
    ("LNS", "Sterile Endoscope Optical Lens", 120.0),
    ("VLV", "Microfluidic Titanium Control Valve", 95.0),
    ("PLY", "Medical-Grade PEEK Polymer Housing", 58.0),
    ("CRY", "Cryogenic MRI Cooling Coil", 210.0),
    ("BIO", "Implantable Biosensor Electrode", 145.0),
]


async def seed_all() -> None:
    await init_db()
    await init_rls(get_engine())
    factory = get_session_factory()
    embedder = get_embedder()

    async with factory() as session:
        async with session.begin():
            # 1. Seed Tenants (idempotent)
            for tid, name, slug in (
                (APEX_UUID, "Apex Electronics Manufacturing", "apex-electronics"),
                (NORDIC_UUID, "Nordic MedTech Systems", "nordic-medtech"),
            ):
                existing = await session.get(Tenant, tid)
                if existing is None:
                    session.add(Tenant(id=tid, name=name, slug=slug))
            await session.flush()

            # Check if suppliers already seeded
            sup_count = (
                await session.execute(select(func.count()).select_from(Supplier))
            ).scalar_one()

            if sup_count >= 25:
                logger.info("ERP data already seeded (%d suppliers); skipping ERP creation.", sup_count)
            else:
                logger.info("Seeding 25 suppliers, backup suppliers, 80 SKUs, and 120 active POs...")
                all_sup_defs = [
                    (APEX_UUID, s) for s in APEX_SUPPLIERS
                ] + [
                    (NORDIC_UUID, s) for s in NORDIC_SUPPLIERS
                ]

                embed_texts = [
                    f"{s[1]} | {s[0]} | {' '.join(s[2])} | {s[3]} | {s[4]}"
                    for _tid, s in all_sup_defs
                ]
                vectors = embedder.embed_batch(embed_texts)

                apex_suppliers_db: list[Supplier] = []
                nordic_suppliers_db: list[Supplier] = []

                for idx, ((tid, sdef), vec) in enumerate(zip(all_sup_defs, vectors)):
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
                        name_embedding=vec,
                    )
                    session.add(sup)
                    await session.flush()

                    if tid == APEX_UUID:
                        apex_suppliers_db.append(sup)
                    else:
                        nordic_suppliers_db.append(sup)

                    # Seed 1-2 backup suppliers per primary (total >= 30)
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

                # Seed 65 SKUs for Apex + 15 SKUs for Nordic = 80 SKUs
                apex_skus: list[SKU] = []
                for i in range(65):
                    pref, label, base_margin = SKU_PREFIXES_APEX[i % len(SKU_PREFIXES_APEX)]
                    # Make first 15 SKUs high-velocity / tight stock for dramatic critical blast radius
                    if i < 15:
                        burn = 140.0 + (i % 5) * 35.0
                        stock = int(burn * (4 + (i % 3)))  # 4-6 days runway
                        margin = base_margin * 1.8
                    else:
                        burn = 35.0 + (i % 7) * 15.0
                        stock = int(burn * (7 + (i % 6)))  # 7-12 days runway
                        margin = base_margin

                    sku_code = f"SKU-{pref}-{100 + i}"
                    # Ensure specific golden dataset SKUs exist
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

                # Seed 100 active POs for Apex (PO-8001 .. PO-8100), 5 per supplier
                today = date.today()
                po_num = 8001
                for s_idx, sup in enumerate(apex_suppliers_db):
                    for k in range(5):
                        sku = apex_skus[(s_idx * 3 + k) % len(apex_skus)]
                        # High-value critical suppliers (SZ-MTECH-09, TW-HWF-01, KR-BUSAN-02, CN-SUZHOU-08, KR-SEOUL-20)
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

                # Seed 20 active POs for Nordic (PO-9101 .. PO-9120), 4 per supplier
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
                logger.info("Seeded 25 suppliers, 80 SKUs, and 120 active POs.")

    # 2. Pre-populate 12 processed disruption events in Demo Tenant (idempotent)
    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, APEX_UUID)
            ev_count = (
                await session.execute(select(func.count()).select_from(DisruptionEvent))
            ).scalar_one()

            if ev_count >= 12:
                logger.info("Demo tenant already has %d disruption events; skipping pre-population.", ev_count)
            else:
                golden_path = BACKEND_ROOT / "evals" / "golden_dataset.json"
                golden = json.loads(golden_path.read_text(encoding="utf-8"))
                # Pick a diverse mix of 12 events (critical, multilingual, OCR, auto-logged, false alarms)
                sample_ids = [
                    "G46", "G47", "G48", "G49", "G50",
                    "G16", "G17", "G18",
                    "G26", "G05",
                    "G36", "G37",
                ]
                by_id = {item["id"]: item for item in golden}
                from app.nlp.extractor import get_extractor

                get_extractor().load()
                logger.info("Pre-populating 12 processed disruption events for Apex Electronics...")
                for gid in sample_ids:
                    item = by_id[gid]
                    await process_disruption_event(
                        session=session,
                        tenant_id=APEX_UUID,
                        raw_text=item["raw_text"],
                        source_type=SourceType(item["source_type"]),
                        force_llm_fallback=True,
                    )

    # Also seed 3 sample events in Nordic MedTech so switching tenants shows data immediately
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
                logger.info("Pre-populated 3 events for Nordic MedTech Systems.")

    await dispose_engine()
    logger.info("ChainGuard chaos seeding complete.")


if __name__ == "__main__":
    asyncio.run(seed_all())

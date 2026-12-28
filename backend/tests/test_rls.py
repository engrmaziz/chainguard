"""Row-Level Security (RLS) tenant isolation tests.

Proves Tenant A (Apex Electronics) cannot read Tenant B's (Nordic MedTech)
suppliers, purchase orders, or disruption events, and cannot insert cross-tenant rows.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from app.config import DEFAULT_DEMO_TENANT_ID, NORDIC_TENANT_ID
from app.db.models import DisruptionEvent, PurchaseOrder, Supplier
from app.db.rls import set_tenant_context
from app.db.session import dispose_engine, get_session_factory

APEX_ID = uuid.UUID(DEFAULT_DEMO_TENANT_ID)
NORDIC_ID = uuid.UUID(NORDIC_TENANT_ID)


@pytest.fixture(autouse=True)
async def _cleanup_engine():
    yield
    await dispose_engine()


async def test_rls_suppliers_isolated_between_tenants():
    factory = get_session_factory()

    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, APEX_ID)
            apex_suppliers = (await session.execute(select(Supplier))).scalars().all()

    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, NORDIC_ID)
            nordic_suppliers = (await session.execute(select(Supplier))).scalars().all()

    assert len(apex_suppliers) >= 20
    assert len(nordic_suppliers) >= 5
    assert all(s.tenant_id == APEX_ID for s in apex_suppliers)
    assert all(s.tenant_id == NORDIC_ID for s in nordic_suppliers)

    apex_codes = {s.erp_code for s in apex_suppliers}
    nordic_codes = {s.erp_code for s in nordic_suppliers}
    assert apex_codes.isdisjoint(nordic_codes)
    assert "SZ-MTECH-09" in apex_codes
    assert "UPP-OPT-01" not in apex_codes
    assert "UPP-OPT-01" in nordic_codes
    assert "SZ-MTECH-09" not in nordic_codes


async def test_rls_purchase_orders_isolated_between_tenants():
    factory = get_session_factory()

    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, APEX_ID)
            apex_pos = (await session.execute(select(PurchaseOrder))).scalars().all()

    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, NORDIC_ID)
            nordic_pos = (await session.execute(select(PurchaseOrder))).scalars().all()

    assert len(apex_pos) >= 100
    assert len(nordic_pos) >= 20
    assert all(po.tenant_id == APEX_ID for po in apex_pos)
    assert all(po.tenant_id == NORDIC_ID for po in nordic_pos)
    assert {po.po_number for po in apex_pos}.isdisjoint({po.po_number for po in nordic_pos})


async def test_rls_disruption_events_isolated_between_tenants():
    factory = get_session_factory()

    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, APEX_ID)
            apex_events = (await session.execute(select(DisruptionEvent))).scalars().all()

    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, NORDIC_ID)
            nordic_events = (await session.execute(select(DisruptionEvent))).scalars().all()

    assert len(apex_events) >= 12
    assert len(nordic_events) >= 1
    assert all(ev.tenant_id == APEX_ID for ev in apex_events)
    assert all(ev.tenant_id == NORDIC_ID for ev in nordic_events)

    # Verify Tenant A cannot fetch Tenant B's event by primary key
    nordic_event_id = nordic_events[0].id
    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, APEX_ID)
            leaked = await session.get(DisruptionEvent, nordic_event_id)
            assert leaked is None


async def test_rls_blocks_cross_tenant_insert():
    factory = get_session_factory()

    with pytest.raises(DBAPIError):
        async with factory() as session:
            async with session.begin():
                await set_tenant_context(session, APEX_ID)
                # Attempt to insert a Supplier belonging to NORDIC_ID while scoped to APEX_ID
                session.add(
                    Supplier(
                        tenant_id=NORDIC_ID,
                        erp_code="ILLEGAL-CROSS-01",
                        name="Cross Tenant Spoof",
                        aliases=[],
                        country="Sweden",
                        primary_port="Port of Gothenburg",
                        lead_time_days=10,
                        reliability_score=0.5,
                    )
                )
                await session.flush()

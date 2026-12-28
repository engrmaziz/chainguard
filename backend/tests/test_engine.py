"""Tests for blast-radius math, backup ranking, confidence routing, and LLM fallback."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.config import DEFAULT_DEMO_TENANT_ID
from app.db.models import RoutingDecision, Severity, Supplier
from app.db.rls import set_tenant_context
from app.db.session import dispose_engine, get_session_factory
from app.engine.blast_radius import calculate_blast_radius
from app.engine.router import decide_routing
from app.llm.mitigation import AsyncTokenBucket, synthesize_mitigation

APEX_ID = uuid.UUID(DEFAULT_DEMO_TENANT_ID)


@pytest.fixture(autouse=True)
async def _cleanup_engine():
    yield
    await dispose_engine()


async def test_blast_radius_calculates_stockout_and_ranks_backups():
    from sqlalchemy import update
    from app.db.models import POStatus, PurchaseOrder

    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, APEX_ID)
            sup = (
                await session.execute(
                    select(Supplier).where(Supplier.erp_code == "SZ-MTECH-09")
                )
            ).scalar_one()

            # Ensure active POs exist even if a prior manual QA run approved SZ-MTECH-09
            await session.execute(
                update(PurchaseOrder)
                .where(
                    PurchaseOrder.tenant_id == APEX_ID,
                    PurchaseOrder.supplier_id == sup.id,
                )
                .values(status=POStatus.IN_TRANSIT)
            )

            br = await calculate_blast_radius(
                session=session,
                supplier=sup,
                delay_days=18,
            )

    assert br.supplier_erp_code == "SZ-MTECH-09"
    assert len(br.affected_pos) >= 1
    assert br.days_to_stockout is not None and br.days_to_stockout > 0
    assert br.revenue_at_risk_usd > 50000.0
    assert len(br.backup_options) >= 2
    # Verify sorted descending by net_savings_usd
    savings = [o.net_savings_usd for o in br.backup_options]
    assert savings == sorted(savings, reverse=True)


def test_confidence_routing_rules():
    # False alarm -> FALSE_ALARM
    assert (
        decide_routing(
            is_false_alarm=True,
            resolution_confidence=0.99,
            revenue_at_risk_usd=0.0,
            severity=Severity.LOW,
        )
        == RoutingDecision.FALSE_ALARM
    )

    # High confidence + low financial risk + non-critical -> AUTO_LOGGED
    assert (
        decide_routing(
            is_false_alarm=False,
            resolution_confidence=0.92,
            revenue_at_risk_usd=4500.0,
            severity=Severity.LOW,
        )
        == RoutingDecision.AUTO_LOGGED
    )

    # High revenue at risk -> HITL_REVIEW even with high confidence
    assert (
        decide_routing(
            is_false_alarm=False,
            resolution_confidence=0.96,
            revenue_at_risk_usd=25000.0,
            severity=Severity.MEDIUM,
        )
        == RoutingDecision.HITL_REVIEW
    )

    # Low confidence -> HITL_REVIEW even with low financial risk
    assert (
        decide_routing(
            is_false_alarm=False,
            resolution_confidence=0.62,
            revenue_at_risk_usd=1000.0,
            severity=Severity.LOW,
        )
        == RoutingDecision.HITL_REVIEW
    )

    # Critical severity -> always HITL_REVIEW
    assert (
        decide_routing(
            is_false_alarm=False,
            resolution_confidence=0.95,
            revenue_at_risk_usd=500.0,
            severity=Severity.CRITICAL,
        )
        == RoutingDecision.HITL_REVIEW
    )


async def test_llm_token_bucket_and_deterministic_fallback():
    bucket = AsyncTokenBucket(max_rpm=2)
    assert await bucket.acquire(timeout_seconds=0.1) is True
    assert await bucket.acquire(timeout_seconds=0.1) is True
    # Third immediate acquire should be rate-limited
    assert await bucket.acquire(timeout_seconds=0.05) is False

    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, APEX_ID)
            sup = (
                await session.execute(
                    select(Supplier).where(Supplier.erp_code == "SZ-MTECH-09")
                )
            ).scalar_one()
            br = await calculate_blast_radius(session=session, supplier=sup, delay_days=14)

    synthesis, used_live = await synthesize_mitigation(
        raw_text="Factory fire at Shenzhen MicroTech delaying PO-8001 by 14 days.",
        blast_radius=br,
        severity="CRITICAL",
        force_fallback=True,
    )
    assert used_live is False
    assert synthesis.executive_summary
    assert synthesis.recommended_option_id
    assert "EXPEDITE" in synthesis.expedite_email_subject.upper()
    assert len(synthesis.expedite_email_body) > 50

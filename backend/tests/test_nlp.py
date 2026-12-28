"""Tests for GLiNER2.5 entity extraction, hybrid RRF resolution, and deterministic triage."""

from __future__ import annotations

import uuid

import pytest

from app.config import DEFAULT_DEMO_TENANT_ID
from app.db.models import Severity
from app.db.rls import set_tenant_context
from app.db.session import dispose_engine, get_session_factory
from app.nlp.extractor import detect_language, get_extractor, parse_delay_days
from app.nlp.resolver import resolve_supplier
from app.nlp.triage import evaluate_triage

APEX_ID = uuid.UUID(DEFAULT_DEMO_TENANT_ID)


@pytest.fixture(autouse=True)
async def _cleanup_engine():
    yield
    await dispose_engine()


def test_extractor_returns_exact_spans_and_regex_entities():
    text = (
        "URGENT: Shenzhen MicroTech reports a factory fire causing a 12 days delay "
        "on PO-8001 and SKU-MCU-400."
    )
    entities = get_extractor().extract(text)
    assert len(entities) >= 3

    for ent in entities:
        assert 0 <= ent["start"] < ent["end"] <= len(text)
        assert text[ent["start"] : ent["end"]] == ent["text"]
        assert 0.0 <= ent["score"] <= 1.0

    labels = {e["label"] for e in entities}
    assert "po_number" in labels
    assert "sku_code" in labels
    assert "delay_days" in labels
    assert "disruption_type" in labels
    assert parse_delay_days(entities, text) == 12


def test_multilingual_language_detection_and_delay_parsing():
    assert detect_language("URGENTE: Envío retenido en aduana con retraso de 9 días.") == "es"
    assert detect_language("紧急通知：深圳工厂遭遇停电，预计延误12天。") == "zh"
    assert detect_language("ACHTUNG: Hafen Hamburg Streik verursacht 10 Tage Verspätung.") == "de"
    assert detect_language("Port congestion at Shenzhen causing 5 days delay.") == "en"

    assert parse_delay_days([], "Retraso confirmado de 2 semanas en aduana") == 14
    assert parse_delay_days([], "预计延误12天") == 12
    assert parse_delay_days([], "Uppsala Precision Optics reports a 14-day production halt") == 14
    assert parse_delay_days([], "Carrier warns of a 2-week vessel delay") == 14

    ents = get_extractor().extract("Uppsala Precision Optics reports a 14-day production halt.")
    delay_ents = [e for e in ents if e["label"] == "delay_days"]
    assert len(delay_ents) == 1
    assert delay_ents[0]["text"] == "14-day"


async def test_hybrid_rrf_resolves_messy_supplier_name():
    factory = get_session_factory()
    raw_text = "Shenzhen MicroTech emailed about a 6 days shipping delay on microcontrollers."
    entities = get_extractor().extract(raw_text)

    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, APEX_ID)
            supplier, confidence, candidates = await resolve_supplier(
                session, entities, raw_text
            )

    assert supplier is not None
    assert supplier.erp_code == "SZ-MTECH-09"
    assert confidence >= 0.70
    assert len(candidates) >= 1


def test_triage_false_alarm_vs_critical():
    benign = (
        "Port of Rotterdam celebrates annual Maritime Festival this weekend; "
        "commercial container terminals remain completely unaffected."
    )
    benign_ents = get_extractor().extract(benign)
    res_benign = evaluate_triage(
        raw_text=benign,
        entities=benign_ents,
        resolution_confidence=0.25,
        has_po_or_sku=False,
    )
    assert res_benign.is_false_alarm is True
    assert res_benign.severity == Severity.LOW

    critical = (
        "CRITICAL FORCE MAJEURE: Factory fire at Shenzhen MicroTech halted production "
        "for 18 days affecting PO-8001."
    )
    crit_ents = get_extractor().extract(critical)
    res_crit = evaluate_triage(
        raw_text=critical,
        entities=crit_ents,
        resolution_confidence=0.95,
        has_po_or_sku=True,
    )
    assert res_crit.is_false_alarm is False
    assert res_crit.severity == Severity.CRITICAL
    assert res_crit.delay_days == 18


def test_neon_url_normalization():
    from app.db.session import normalize_database_url

    neon_url = (
        "postgresql://neondb_owner:secret@ep-cool-leaf-12345-pooler.us-east-2.aws.neon.tech/"
        "neondb?sslmode=require&channel_binding=require"
    )
    clean, kwargs = normalize_database_url(neon_url)
    assert clean.startswith("postgresql+asyncpg://")
    assert "sslmode" not in clean
    assert "channel_binding" not in clean
    assert kwargs["ssl"] is True
    assert kwargs["statement_cache_size"] == 0

    local_clean, local_kwargs = normalize_database_url(
        "postgresql+asyncpg://chainguard:chainguard_dev@localhost:5432/chainguard"
    )
    assert local_clean.startswith("postgresql+asyncpg://")
    assert local_kwargs == {}


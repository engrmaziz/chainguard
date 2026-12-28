"""End-to-end FastAPI API tests covering health, simulation, triage actions, metrics, and RLS."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import DEFAULT_DEMO_TENANT_ID, NORDIC_TENANT_ID
from app.db.session import dispose_engine
from app.main import app


@pytest.fixture(autouse=True)
async def _cleanup_engine():
    yield
    await dispose_engine()


async def test_health_and_tenants_endpoints():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r_health = await client.get("/api/health")
        assert r_health.status_code == 200
        body = r_health.json()
        assert body["status"] == "ok"
        assert body["service"] == "chainguard"

        r_tenants = await client.get("/api/tenants")
        assert r_tenants.status_code == 200
        tenants = r_tenants.json()
        assert len(tenants) >= 2


async def test_incidents_list_and_tenant_header_isolation():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r_apex = await client.get(
            "/api/incidents", headers={"X-Tenant-ID": DEFAULT_DEMO_TENANT_ID}
        )
        assert r_apex.status_code == 200
        apex_items = r_apex.json()
        assert len(apex_items) >= 12
        assert all(i["tenant_id"] == DEFAULT_DEMO_TENANT_ID for i in apex_items)

        r_nordic = await client.get(
            "/api/incidents", headers={"X-Tenant-ID": NORDIC_TENANT_ID}
        )
        assert r_nordic.status_code == 200
        nordic_items = r_nordic.json()
        assert len(nordic_items) >= 1
        assert all(i["tenant_id"] == NORDIC_TENANT_ID for i in nordic_items)


async def test_simulate_edit_approve_dismiss_and_metrics_flow():
    transport = ASGITransport(app=app)
    headers = {"X-Tenant-ID": DEFAULT_DEMO_TENANT_ID}

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Simulate random chaos
        r_sim = await client.post("/api/simulate/random", headers=headers)
        assert r_sim.status_code == 200
        sim_ev = r_sim.json()
        assert sim_ev["id"]
        assert "extracted_entities" in sim_ev
        assert sim_ev["routing_decision"] in ("AUTO_LOGGED", "HITL_REVIEW", "FALSE_ALARM")
        assert sim_ev["processing_latency_ms"] >= 1

        # 2. Fetch suppliers & override entity mapping
        r_sups = await client.get("/api/suppliers", headers=headers)
        assert r_sups.status_code == 200
        sups = r_sups.json()
        assert len(sups) >= 20

        target_sup_id = sups[0]["id"]
        r_edit = await client.post(
            f"/api/incidents/{sim_ev['id']}/edit-mapping",
            json={"supplier_id": target_sup_id},
            headers=headers,
        )
        assert r_edit.status_code == 200
        edited = r_edit.json()
        assert edited["resolved_supplier_id"] == target_sup_id
        assert edited["status"] == "EDITED"

        # 3. Approve incident
        r_app = await client.post(
            f"/api/incidents/{sim_ev['id']}/approve",
            json={"operator_note": "Approved via automated test"},
            headers=headers,
        )
        assert r_app.status_code == 200
        assert r_app.json()["status"] == "APPROVED"

        # 4. Ingest a false alarm & dismiss it
        r_ing = await client.post(
            "/api/incidents/ingest",
            json={
                "raw_text": "Osaka city council approves new riverside park and marathon route; no operational impact.",
                "source_type": "NEWS",
            },
            headers=headers,
        )
        assert r_ing.status_code == 200
        fa_ev = r_ing.json()
        assert fa_ev["routing_decision"] == "FALSE_ALARM"

        r_dis = await client.post(
            f"/api/incidents/{fa_ev['id']}/dismiss",
            json={"reason": "Verified non-operational news"},
            headers=headers,
        )
        assert r_dis.status_code == 200
        assert r_dis.json()["status"] == "DISMISSED"

        # 5. Metrics & Audit Logs
        r_met = await client.get("/api/metrics", headers=headers)
        assert r_met.status_code == 200
        metrics = r_met.json()
        assert metrics["total_processed"] >= 12
        assert "p50_latency_ms" in metrics
        assert "nlp_offload_rate_pct" in metrics
        assert "unit_economics" in metrics

        r_logs = await client.get("/api/audit-logs", headers=headers)
        assert r_logs.status_code == 200
        assert len(r_logs.json()) >= 10

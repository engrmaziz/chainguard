#!/usr/bin/env python3
"""
ChainGuard Automated Loom-Style Product Demo Recorder (v2).

Generates 7 independently synced scenes against https://chainguard.maziz.me:
- Single unified neural voice via edge-tts (en-US-AndrewNeural, +3% rate, strict retry)
- Phonetic TTS text separate from punctuated technical subtitle text
- Punctuated SRT subtitles burned with dark translucent pill above bottom Action Bar
- Pre-flight API checks guaranteeing non-empty AUTO_LOGGED & FALSE_ALARM tabs before Scene 4
  and clean (< 2000ms P50) Economics latency tenant in Scene 7
- Outputs 1920x1080 H.264 + AAC MP4 (-movflags +faststart):
    1. demo/chainguard_full_demo.mp4
    2. demo/chainguard_full_demo_captioned.mp4
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import textwrap
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

import edge_tts
from playwright.async_api import Browser, Page, async_playwright

BASE_URL = os.getenv("DEMO_URL", "https://chainguard.maziz.me")
APEX_TENANT_ID = "11111111-1111-4111-8111-111111111111"
NORDIC_TENANT_ID = "22222222-2222-4222-8222-222222222222"

VOICE = "en-US-AndrewNeural"
RATE = "+3%"
BREATHING_ROOM_SEC = 0.65

REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = REPO_ROOT / "demo"
TMP_DIR = DEMO_DIR / "tmp"

CURSOR_INIT_JS = """
(() => {
  if (window.__cgCursorInstalled) return;
  window.__cgCursorInstalled = true;

  const install = () => {
    if (!document.body || document.getElementById('__cg_cursor')) return;
    const style = document.createElement('style');
    style.textContent = `
      #__cg_cursor {
        position: fixed;
        top: 0; left: 0;
        width: 22px; height: 22px;
        margin-left: -11px; margin-top: -11px;
        border-radius: 9999px;
        background: rgba(46, 230, 214, 0.28);
        border: 2px solid #2ee6d6;
        box-shadow: 0 0 18px rgba(46, 230, 214, 0.75);
        pointer-events: none;
        z-index: 2147483647;
        transform: translate3d(-100px, -100px, 0);
        transition: transform 0.04s linear;
      }
      #__cg_cursor::after {
        content: "";
        position: absolute;
        top: 50%; left: 50%;
        width: 5px; height: 5px;
        margin-left: -2.5px; margin-top: -2.5px;
        border-radius: 9999px;
        background: #e8b86d;
      }
      .__cg_ripple {
        position: fixed;
        width: 16px; height: 16px;
        margin-left: -8px; margin-top: -8px;
        border-radius: 9999px;
        border: 2px solid #e8b86d;
        pointer-events: none;
        z-index: 2147483646;
        animation: __cg_ripple_anim 0.55s cubic-bezier(0.16, 1, 0.3, 1) forwards;
      }
      @keyframes __cg_ripple_anim {
        0% { transform: scale(0.7); opacity: 0.95; }
        100% { transform: scale(2.8); opacity: 0; }
      }
    `;
    document.head.appendChild(style);
    const dot = document.createElement('div');
    dot.id = '__cg_cursor';
    document.body.appendChild(dot);

    window.__cgMoveCursor = (x, y) => {
      dot.style.transform = `translate3d(${x}px, ${y}px, 0)`;
    };
    window.__cgClickRipple = (x, y) => {
      const r = document.createElement('div');
      r.className = '__cg_ripple';
      r.style.left = `${x}px`;
      r.style.top = `${y}px`;
      document.body.appendChild(r);
      setTimeout(() => r.remove(), 600);
    };
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', install);
  } else {
    install();
  }
  setInterval(install, 400);
})();
"""


@dataclass
class SceneSpec:
    index: int
    slug: str
    title: str
    tts_text: str
    subtitle_text: str
    choreograph: Callable[[Page, float], Awaitable[None]]


_cursor_pos = [720.0, 450.0]


# ---------------------------------------------------------------------------
# Live API Helpers (Pre-flight Seeding & Metrics Inspection)
# ---------------------------------------------------------------------------

def _api_request(method: str, path: str, tenant_id: str) -> object:
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        method=method,
        headers={
            "X-Tenant-ID": tenant_id,
            "Content-Type": "application/json",
            "User-Agent": "ChainGuard-Demo-Recorder/2.0",
        },
        data=b"{}" if method == "POST" else None,
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ensure_apex_auto_and_false_alarm() -> None:
    """Guarantee Apex has at least 1 AUTO_LOGGED and 1 FALSE_ALARM before Scene 4."""
    for attempt in range(16):
        incidents = _api_request("GET", "/api/incidents", APEX_TENANT_ID)
        assert isinstance(incidents, list)
        auto_cnt = sum(1 for i in incidents if i.get("routing_decision") == "AUTO_LOGGED")
        fa_cnt = sum(1 for i in incidents if i.get("routing_decision") == "FALSE_ALARM")
        print(f"  [preflight] Apex counts: AUTO_LOGGED={auto_cnt}, FALSE_ALARM={fa_cnt}")
        if auto_cnt >= 1 and fa_cnt >= 1:
            return
        if attempt < 15:
            _api_request("POST", "/api/simulate/random", APEX_TENANT_ID)


def pick_best_economics_tenant() -> str:
    """Choose the tenant with P50 < 2000ms for Scene 7 Economics tab."""
    try:
        apex_m = _api_request("GET", "/api/metrics", APEX_TENANT_ID)
        nordic_m = _api_request("GET", "/api/metrics", NORDIC_TENANT_ID)
        apex_p50 = float(apex_m.get("p50_latency_ms", 9999))  # type: ignore[union-attr]
        nordic_p50 = float(nordic_m.get("p50_latency_ms", 9999))  # type: ignore[union-attr]
        print(f"  [preflight] Economics P50: Apex={apex_p50:.1f}ms, Nordic={nordic_p50:.1f}ms")
        if apex_p50 < 1800:
            return "Apex Electronics Manufacturing"
        if nordic_p50 < 2000:
            return "Nordic MedTech Systems"
        return "Nordic MedTech Systems" if nordic_p50 <= apex_p50 else "Apex Electronics Manufacturing"
    except Exception as exc:
        print(f"  [preflight] Metrics check fallback ({exc}); using Nordic MedTech Systems")
        return "Nordic MedTech Systems"


# ---------------------------------------------------------------------------
# Smooth Mouse & Scroll Choreography Helpers
# ---------------------------------------------------------------------------

async def smooth_move(page: Page, target_x: float, target_y: float, duration: float = 0.65) -> None:
    start_x, start_y = _cursor_pos
    steps = max(12, int(duration * 45))
    for i in range(1, steps + 1):
        t = i / steps
        ease = 3 * t * t - 2 * t * t * t
        nx = start_x + (target_x - start_x) * ease
        ny = start_y + (target_y - start_y) * ease
        await page.mouse.move(nx, ny)
        await page.evaluate("([x, y]) => window.__cgMoveCursor && window.__cgMoveCursor(x, y)", [nx, ny])
        await asyncio.sleep(duration / steps)
    _cursor_pos[0], _cursor_pos[1] = target_x, target_y


async def smooth_click_locator(page: Page, locator, duration: float = 0.6, post_wait: float = 0.6) -> bool:
    try:
        await locator.wait_for(state="visible", timeout=6000)
        box = await locator.bounding_box()
        if not box:
            return False
        cx = box["x"] + box["width"] / 2.0
        cy = box["y"] + box["height"] / 2.0
        await smooth_move(page, cx, cy, duration=duration)
        await page.evaluate("([x, y]) => window.__cgClickRipple && window.__cgClickRipple(x, y)", [cx, cy])
        await page.mouse.click(cx, cy)
        await asyncio.sleep(post_wait)
        return True
    except Exception as exc:
        print(f"  [warn] smooth_click_locator failed: {exc}")
        return False


async def smooth_scroll_container(page: Page, selector: str, target_top: int, duration: float = 1.2) -> None:
    try:
        start_top = await page.evaluate(
            "(sel) => { const el = document.querySelector(sel); return el ? el.scrollTop : 0; }",
            selector,
        )
        steps = max(15, int(duration * 35))
        for i in range(1, steps + 1):
            t = i / steps
            ease = 3 * t * t - 2 * t * t * t
            val = start_top + (target_top - start_top) * ease
            await page.evaluate(
                "([sel, v]) => { const el = document.querySelector(sel); if (el) el.scrollTop = v; }",
                [selector, val],
            )
            await asyncio.sleep(duration / steps)
    except Exception:
        pass


async def wait_for_dashboard_ready(page: Page) -> None:
    await page.wait_for_selector('select[aria-label="Active Tenant"]', timeout=25000)
    try:
        await page.wait_for_selector("aside button.w-full", timeout=20000)
    except Exception:
        pass
    await asyncio.sleep(0.8)


# ---------------------------------------------------------------------------
# Scene Choreographies (1 to 7)
# ---------------------------------------------------------------------------

async def scene_1_overview(page: Page, target_dur: float) -> None:
    t0 = time.monotonic()
    await smooth_move(page, 130, 34, 0.8)
    await asyncio.sleep(0.9)
    await smooth_move(page, 310, 34, 0.9)
    await asyncio.sleep(0.9)
    await smooth_move(page, 720, 34, 0.9)
    await asyncio.sleep(0.9)
    await smooth_move(page, 1280, 34, 0.9)
    await asyncio.sleep(1.0)
    await smooth_move(page, 180, 260, 0.9)
    await asyncio.sleep(1.0)
    await smooth_move(page, 180, 480, 0.9)
    await asyncio.sleep(0.9)
    for x in (480, 740, 1000, 1260):
        await smooth_move(page, x, 245, 0.8)
        await asyncio.sleep(0.7)
    await smooth_move(page, 820, 420, 0.9)
    rem = target_dur - (time.monotonic() - t0)
    if rem > 0:
        await asyncio.sleep(rem)


async def scene_2_simulate_and_nlp(page: Page, target_dur: float) -> None:
    t0 = time.monotonic()
    sim_btn = page.get_by_role("button", name="Simulate Incoming Chaos")
    await smooth_click_locator(page, sim_btn, duration=0.75, post_wait=2.2)
    await smooth_click_locator(page, sim_btn, duration=0.45, post_wait=2.2)

    hitl_pill = page.locator("aside").get_by_role("button", name="HITL Review", exact=True)
    await smooth_click_locator(page, hitl_pill, duration=0.7, post_wait=1.0)
    first_card = page.locator("aside button.w-full").first
    await smooth_click_locator(page, first_card, duration=0.7, post_wait=1.0)

    spans = page.locator("span.cursor-help")
    count = await spans.count()
    for idx in range(min(count, 4)):
        box = await spans.nth(idx).bounding_box()
        if box:
            await smooth_move(page, box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, duration=0.65)
            await asyncio.sleep(1.3)

    rem = target_dur - (time.monotonic() - t0)
    if rem > 0:
        await asyncio.sleep(rem)


async def scene_3_blast_radius_and_approve(page: Page, target_dur: float) -> None:
    t0 = time.monotonic()
    hitl_pill = page.locator("aside").get_by_role("button", name="HITL Review", exact=True)
    await smooth_click_locator(page, hitl_pill, duration=0.55, post_wait=0.8)

    cards = page.locator("aside button.w-full")
    n_cards = await cards.count()
    approve_btn = page.get_by_role("button", name="Approve & Dispatch")
    for idx in range(min(n_cards, 8)):
        await smooth_click_locator(page, cards.nth(idx), duration=0.45, post_wait=0.5)
        if not await approve_btn.is_disabled():
            break

    detail_scroll_sel = "main > div:last-child > div:first-child"
    await smooth_scroll_container(page, detail_scroll_sel, 340, duration=1.3)
    await smooth_move(page, 780, 420, 0.75)
    await asyncio.sleep(1.7)

    await smooth_scroll_container(page, detail_scroll_sel, 680, duration=1.3)
    await smooth_move(page, 780, 480, 0.75)
    await asyncio.sleep(1.5)

    await smooth_scroll_container(page, detail_scroll_sel, 1150, duration=1.3)
    textarea = page.locator("textarea").first
    if await textarea.is_visible():
        await smooth_click_locator(page, textarea, duration=0.6, post_wait=0.4)
        await page.keyboard.press("End")
        await page.keyboard.type("\n\nConfirmed expedited air slot priority. ChainGuard Ops.", delay=26)
        await asyncio.sleep(0.8)

    if not await approve_btn.is_disabled():
        await smooth_click_locator(page, approve_btn, duration=0.8, post_wait=1.8)

    rem = target_dur - (time.monotonic() - t0)
    if rem > 0:
        await asyncio.sleep(rem)


async def scene_4_offloading_filters(page: Page, target_dur: float) -> None:
    t0 = time.monotonic()
    # 1. Click Auto-Logged filter pill and showcase a real Auto-Logged alert
    auto_pill = page.locator("aside").get_by_role("button", name="Auto-Logged", exact=True)
    await smooth_click_locator(page, auto_pill, duration=0.75, post_wait=1.2)
    if await page.locator("aside button.w-full").count() > 0:
        await smooth_click_locator(page, page.locator("aside button.w-full").first, duration=0.65, post_wait=1.8)
        await smooth_move(page, 760, 140, 0.8)
        await asyncio.sleep(2.2)

    # 2. Click False Alarm filter pill and showcase a real rejected regional noise alert
    fa_pill = page.locator("aside").get_by_role("button", name="False Alarm", exact=True)
    await smooth_click_locator(page, fa_pill, duration=0.75, post_wait=1.2)
    if await page.locator("aside button.w-full").count() > 0:
        await smooth_click_locator(page, page.locator("aside button.w-full").first, duration=0.65, post_wait=1.8)
        await smooth_move(page, 760, 380, 0.8)

    rem = target_dur - (time.monotonic() - t0)
    if rem > 0:
        await asyncio.sleep(rem)


async def scene_5_entity_remapping(page: Page, target_dur: float) -> None:
    t0 = time.monotonic()
    hitl_pill = page.locator("aside").get_by_role("button", name="HITL Review", exact=True)
    await smooth_click_locator(page, hitl_pill, duration=0.6, post_wait=0.8)
    first_card = page.locator("aside button.w-full").first
    await smooth_click_locator(page, first_card, duration=0.6, post_wait=0.8)

    edit_btn = page.get_by_role("button", name="Edit Entity Mapping")
    await smooth_click_locator(page, edit_btn, duration=0.75, post_wait=1.0)

    override_select = page.locator("main select").first
    if await override_select.is_visible():
        box = await override_select.bounding_box()
        if box:
            await smooth_move(page, box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, 0.65)
            await asyncio.sleep(0.7)
        options = await override_select.locator("option").all_text_contents()
        if len(options) > 3:
            val = await override_select.locator("option").nth(3).get_attribute("value")
            if val:
                await override_select.select_option(val)
                await asyncio.sleep(0.8)

        recalc_btn = page.get_by_role("button", name="Recalculate Blast Radius")
        await smooth_click_locator(page, recalc_btn, duration=0.7, post_wait=1.6)
        await smooth_move(page, 680, 175, 0.8)

    rem = target_dur - (time.monotonic() - t0)
    if rem > 0:
        await asyncio.sleep(rem)


async def scene_6_multi_tenant(page: Page, target_dur: float) -> None:
    t0 = time.monotonic()
    tenant_sel = page.locator('select[aria-label="Active Tenant"]')
    box = await tenant_sel.bounding_box()
    if box:
        await smooth_move(page, box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, 0.8)
        await asyncio.sleep(0.9)
        await page.evaluate(
            "([x, y]) => window.__cgClickRipple && window.__cgClickRipple(x, y)",
            [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2],
        )

    await tenant_sel.select_option(label="Nordic MedTech Systems")
    await asyncio.sleep(2.2)

    first_card = page.locator("aside button.w-full").first
    if await first_card.is_visible():
        await smooth_click_locator(page, first_card, duration=0.8, post_wait=1.5)

    await smooth_move(page, 720, 240, 0.9)
    await asyncio.sleep(1.2)
    await smooth_move(page, 720, 420, 0.9)

    rem = target_dur - (time.monotonic() - t0)
    if rem > 0:
        await asyncio.sleep(rem)


async def scene_7_economics_and_audit(page: Page, target_dur: float) -> None:
    t0 = time.monotonic()
    # Click Economics tab (~12.5s total on Economics, then ~10s on Audit Log)
    econ_btn = page.locator("header nav").get_by_role("button", name="Economics")
    await smooth_click_locator(page, econ_btn, duration=0.65, post_wait=1.1)

    for x in (300, 620, 960):
        await smooth_move(page, x, 240, 0.45)
        await asyncio.sleep(0.3)

    await smooth_scroll_container(page, "main > div", 280, duration=1.1)
    await smooth_move(page, 720, 380, 0.55)
    await asyncio.sleep(1.5)

    await smooth_scroll_container(page, "main > div", 620, duration=1.1)
    await smooth_move(page, 720, 520, 0.6)
    await asyncio.sleep(2.0)

    # Click Audit Log ~4.5s earlier right as narration mentions immutable compliance ledger
    audit_btn = page.locator("header nav").get_by_role("button", name="Audit Log")
    await smooth_click_locator(page, audit_btn, duration=0.7, post_wait=1.5)

    # Smoothly scroll Audit Log and showcase SYSTEM & OPERATOR entries for 6+ seconds
    await smooth_scroll_container(page, "main > div", 180, duration=1.3)
    await smooth_move(page, 520, 380, 0.8)
    await asyncio.sleep(1.6)
    await smooth_move(page, 760, 480, 0.8)

    rem = target_dur - (time.monotonic() - t0)
    if rem > 0:
        await asyncio.sleep(rem)


SCENES: list[SceneSpec] = [
    SceneSpec(
        index=1,
        slug="01_overview",
        title="The Problem & ChainGuard Overview",
        tts_text=(
            "Global supply chains run on unstructured chaos: urgent emails, OCR bills of lading, "
            "and port notices in multiple languages. Sending every alert to a frontier LLM is slow, "
            "expensive, and prone to hallucination. This is ChainGuard: a multi-tenant, human-in-the-loop "
            "supply chain exception resolution engine built for sub-second triage and deterministic financial accuracy."
        ),
        subtitle_text=(
            "Global supply chains run on unstructured chaos: urgent emails, OCR bills of lading, "
            "and port notices in multiple languages. Sending every alert to a frontier LLM is slow, "
            "expensive, and prone to hallucination. This is ChainGuard: a multi-tenant, human-in-the-loop "
            "supply chain exception resolution engine built for sub-second triage and deterministic financial accuracy."
        ),
        choreograph=scene_1_overview,
    ),
    SceneSpec(
        index=2,
        slug="02_simulate_nlp",
        title="Live Chaos Simulation & NLP Extraction",
        tts_text=(
            "When a disruption arrives, ChainGuard runs a hybrid CPU-local NLP pipeline to extract suppliers, "
            "PO numbers, ports, and delay durations with exact character spans and confidence scores, "
            "then resolves messy aliases against the ERP catalog using PostgreSQL trigram and P-G-vector Reciprocal Rank Fusion."
        ),
        subtitle_text=(
            "When a disruption arrives, ChainGuard runs a hybrid CPU-local NLP pipeline to extract suppliers, "
            "PO numbers, ports, and delay durations with exact character spans and confidence scores, "
            "then resolves messy aliases against the ERP catalog using PostgreSQL pg_trgm and pgvector Reciprocal Rank Fusion."
        ),
        choreograph=scene_2_simulate_and_nlp,
    ),
    SceneSpec(
        index=3,
        slug="03_blast_radius_approve",
        title="Blast-Radius Math, Air vs. Sea Trade-Off & Approve/Dispatch",
        tts_text=(
            "Next, our deterministic blast-radius engine joins the affected supplier against active purchase orders "
            "and SKU daily burn rates to calculate exact days-to-stockout and revenue at risk. "
            "It ranks backup suppliers across Air and Sea freight by net margin saved, drafts an editable expedite email, "
            "and lets an operator approve and dispatch in one click."
        ),
        subtitle_text=(
            "Next, our deterministic blast-radius engine joins the affected supplier against active purchase orders "
            "and SKU daily burn rates to calculate exact days-to-stockout and revenue at risk. "
            "It ranks backup suppliers across Air and Sea freight by net margin saved, drafts an editable expedite email, "
            "and lets an operator approve and dispatch in one click."
        ),
        choreograph=scene_3_blast_radius_and_approve,
    ),
    SceneSpec(
        index=4,
        slug="04_offloading",
        title="Auto-Logged & False Alarm Offloading",
        tts_text=(
            "Not every alert needs human intervention or an LLM call. "
            "High-confidence minor delays under ten thousand dollars are auto-logged, "
            "and regional noise that doesn't impact our active suppliers is rejected as a false alarm, "
            "offloading routine traffic at zero LLM cost."
        ),
        subtitle_text=(
            "Not every alert needs human intervention or an LLM call. "
            "High-confidence minor delays under $10,000 are auto-logged, "
            "and regional noise that doesn't impact our active suppliers is rejected as a false alarm, "
            "offloading routine traffic at zero LLM cost."
        ),
        choreograph=scene_4_offloading_filters,
    ),
    SceneSpec(
        index=5,
        slug="05_entity_remapping",
        title="Human-in-the-Loop Entity Remapping",
        tts_text=(
            "If an incoming message is ambiguous or maps to the wrong vendor, "
            "operators can override the entity mapping directly in the UI, "
            "triggering an instant blast-radius recalculation."
        ),
        subtitle_text=(
            "If an incoming message is ambiguous or maps to the wrong vendor, "
            "operators can override the entity mapping directly in the UI, "
            "triggering an instant blast-radius recalculation."
        ),
        choreograph=scene_5_entity_remapping,
    ),
    SceneSpec(
        index=6,
        slug="06_multi_tenant",
        title="Strict Multi-Tenant Isolation",
        tts_text=(
            "ChainGuard is built for enterprise multi-tenancy from day one. "
            "Switching from Apex Electronics to Nordic MedTech enforces strict tenant isolation "
            "across PostgreSQL Row-Level Security and application-level guards, "
            "ensuring zero cross-tenant data leakage."
        ),
        subtitle_text=(
            "ChainGuard is built for enterprise multi-tenancy from day one. "
            "Switching from Apex Electronics to Nordic MedTech enforces strict tenant isolation "
            "across PostgreSQL Row-Level Security and application-level guards, "
            "ensuring zero cross-tenant data leakage."
        ),
        choreograph=scene_6_multi_tenant,
    ),
    SceneSpec(
        index=7,
        slug="07_economics_audit",
        title="Eval Telemetry, Unit Economics & Immutable Audit Log",
        tts_text=(
            "Finally, every decision is measurable and auditable. "
            "On our 50-case multilingual golden dataset, ChainGuard achieves 100% top-one entity resolution, "
            "100% false-alarm rejection, and over 95% cost savings compared to a naive LLM-only pipeline, "
            "backed by an immutable compliance ledger recording every automated route and operator approval. "
            "Thanks for watching."
        ),
        subtitle_text=(
            "Finally, every decision is measurable and auditable. "
            "On our 50-case multilingual golden dataset, ChainGuard achieves 100% top-1 entity resolution, "
            "100% false-alarm rejection, and over 95% cost savings compared to a naive LLM-only pipeline, "
            "backed by an immutable compliance ledger recording every automated route and operator approval. "
            "Thanks for watching."
        ),
        choreograph=scene_7_economics_and_audit,
    ),
]


# ---------------------------------------------------------------------------
# Unified AndrewNeural TTS, Punctuated SRT Builder & ffmpeg Muxing
# ---------------------------------------------------------------------------

def _fmt_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hrs = ms_total // 3600000
    mins = (ms_total % 3600000) // 60000
    secs = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def probe_duration(media_path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        text=True,
    ).strip()
    return float(out)


def build_punctuated_cues(subtitle_text: str, audio_dur: float) -> list[tuple[float, float, str]]:
    """
    Build crisp, properly punctuated subtitle cues (commas, periods, hyphens preserved)
    distributed proportionally by character/pause weight across the exact audio duration.
    """
    # First split by sentence boundaries while preserving punctuation
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", subtitle_text.strip()) if s.strip()]
    lines: list[str] = []
    for sent in sentences:
        # Wrap long sentences into clean <=58-char clauses, preferring breaks after commas/colons
        if len(sent) <= 58:
            lines.append(sent)
        else:
            wrapped = textwrap.wrap(sent, width=58, break_long_words=False, break_on_hyphens=False)
            lines.extend(wrapped)

    # Weight each line by character length + natural punctuation pause
    weights: list[float] = []
    for line in lines:
        pause = 0.0
        if line.endswith((".", "!", "?")):
            pause = 7.0
        elif line.endswith((",", ":", ";")):
            pause = 3.5
        weights.append(len(line) + pause)

    total_w = sum(weights) or 1.0
    cues: list[tuple[float, float, str]] = []
    cursor = 0.0
    for line, w in zip(lines, weights):
        seg_dur = audio_dur * (w / total_w)
        end = min(audio_dur, cursor + seg_dur)
        cues.append((cursor, end, line))
        cursor = end
    return cues


async def generate_tts_and_subtitles(
    tts_text: str, subtitle_text: str, mp3_path: Path, srt_path: Path
) -> tuple[float, list[tuple[float, float, str]]]:
    """Generate MP3 strictly using en-US-AndrewNeural (+3%) with retries; never switch voices."""
    last_exc: Exception | None = None
    for attempt in range(1, 9):
        try:
            comm = edge_tts.Communicate(tts_text, voice=VOICE, rate=RATE)
            with open(mp3_path, "wb") as f:
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
            if mp3_path.exists() and mp3_path.stat().st_size > 1000:
                last_exc = None
                break
        except Exception as exc:
            last_exc = exc
            wait_s = min(10, attempt * 2)
            print(f"  [retry {attempt}/8] edge-tts ({VOICE}) error: {exc}; waiting {wait_s}s...")
            await asyncio.sleep(wait_s)

    if last_exc is not None:
        raise last_exc

    audio_dur = probe_duration(mp3_path)
    cues = build_punctuated_cues(subtitle_text, audio_dur)

    srt_lines = [
        f"{i}\n{_fmt_srt_time(st)} --> {_fmt_srt_time(en)}\n{txt}\n"
        for i, (st, en, txt) in enumerate(cues, start=1)
    ]
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
    return audio_dur, cues


def run_ffmpeg(cmd: list[str]) -> None:
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed:\n{' '.join(cmd)}\n{res.stderr[-1200:]}")


async def record_scene(
    browser: Browser,
    scene: SceneSpec,
    initial_tenant_label: str | None = None,
) -> tuple[Path, float, list[tuple[float, float, str]]]:
    print(f"\n[Scene {scene.index}/7] {scene.title}")
    mp3_path = TMP_DIR / f"{scene.slug}.mp3"
    srt_path = TMP_DIR / f"{scene.slug}.srt"
    raw_dir = TMP_DIR / f"{scene.slug}_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    # 1. Generate unified AndrewNeural voiceover & punctuated subtitles
    audio_dur, cues = await generate_tts_and_subtitles(
        scene.tts_text, scene.subtitle_text, mp3_path, srt_path
    )
    target_dur = audio_dur + BREATHING_ROOM_SEC
    print(f"  Audio ({VOICE} {RATE}): {audio_dur:.2f}s -> target clip: {target_dur:.2f}s ({len(cues)} punctuated cues)")

    # 2. Record Playwright 1440x900 live browser session
    context = await browser.new_context(
        viewport={"width": 1440, "height": 900},
        record_video_dir=str(raw_dir),
        record_video_size={"width": 1440, "height": 900},
        color_scheme="dark",
    )
    ctx_t0 = time.monotonic()
    page = await context.new_page()
    await page.add_init_script(CURSOR_INIT_JS)

    await page.goto(BASE_URL, wait_until="domcontentloaded", timeout=30000)
    await wait_for_dashboard_ready(page)

    # Pre-switch tenant before trim_start if requested (e.g., clean telemetry tenant for Scene 7)
    if initial_tenant_label:
        tenant_sel = page.locator('select[aria-label="Active Tenant"]')
        await tenant_sel.select_option(label=initial_tenant_label)
        await asyncio.sleep(1.8)

    # Mark exact timestamp after hydration so we trim out any loading frames
    trim_start = max(0.0, time.monotonic() - ctx_t0)
    await smooth_move(page, 720, 450, duration=0.15)

    # Run scene choreography
    await scene.choreograph(page, target_dur)
    await asyncio.sleep(0.5)

    video = page.video
    await context.close()
    raw_webm = Path(await video.path())

    # 3. Mux scene video (1920x1080) + audio (silence-padded to exact target_dur)
    scene_mp4 = TMP_DIR / f"{scene.slug}.mp4"
    vf = (
        "scale=1920:1080:force_original_aspect_ratio=decrease:flags=lanczos,"
        "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=#06090f,"
        "fps=30,format=yuv420p"
    )
    run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{trim_start:.3f}",
            "-i",
            str(raw_webm),
            "-i",
            str(mp3_path),
            "-t",
            f"{target_dur:.3f}",
            "-vf",
            vf,
            "-af",
            f"apad=whole_dur={target_dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-shortest",
            str(scene_mp4),
        ]
    )
    actual_dur = probe_duration(scene_mp4)
    print(f"  Muxed {scene_mp4.name}: {actual_dur:.2f}s")
    return scene_mp4, actual_dur, cues


def _fmt_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    hrs = cs_total // 360000
    mins = (cs_total % 360000) // 6000
    secs = (cs_total % 6000) // 100
    cs = cs_total % 100
    return f"{hrs}:{mins:02d}:{secs:02d}.{cs:02d}"


def write_ass_subtitles(cues: list[tuple[float, float, str]], ass_path: Path) -> None:
    """Write pixel-exact 1920x1080 ASS subtitles sitting cleanly above the bottom Action Bar."""
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,30,&H00FFFFFF,&H00FFFFFF,&H9906090F,&H9906090F,0,0,0,0,100,100,0,0,3,8,0,2,80,80,78,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for st, en, txt in cues:
        clean = txt.replace("\n", "\\N")
        events.append(f"Dialogue: 0,{_fmt_ass_time(st)},{_fmt_ass_time(en)},Default,,0,0,0,,{clean}")
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def _parse_srt_file(srt_path: Path) -> list[tuple[float, float, str]]:
    """Parse an existing scene .srt file back into (start_s, end_s, text) cues."""
    cues: list[tuple[float, float, str]] = []
    content = srt_path.read_text(encoding="utf-8").strip()
    if not content:
        return cues

    def _to_sec(ts: str) -> float:
        h, m, rest = ts.split(":")
        s, ms = rest.split(",")
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

    for block in re.split(r"\n\s*\n", content):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) >= 3 and "-->" in lines[1]:
            st_str, en_str = [x.strip() for x in lines[1].split("-->")]
            cues.append((_to_sec(st_str), _to_sec(en_str), " ".join(lines[2:])))
    return cues


async def main() -> None:
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    reuse_cached = os.getenv("REUSE_CACHED_SCENES", "0") == "1"
    only_rerecord = {
        int(x) for x in os.getenv("RERECORD_SCENES", "").split(",") if x.strip().isdigit()
    }

    print(f"Recording ChainGuard Loom-style demo v2 from: {BASE_URL}")
    scene_files: list[Path] = []
    scene_timestamps: dict[str, tuple[float, float]] = {}
    combined_cues: list[tuple[float, float, str]] = []
    cumulative_offset = 0.0

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--disable-gpu-sandbox", "--no-sandbox"],
        )
        try:
            for scene in SCENES:
                cached_mp4 = TMP_DIR / f"{scene.slug}.mp4"
                cached_srt = TMP_DIR / f"{scene.slug}.srt"
                if (
                    reuse_cached
                    and scene.index not in only_rerecord
                    and cached_mp4.exists()
                    and cached_srt.exists()
                ):
                    dur = probe_duration(cached_mp4)
                    cues = _parse_srt_file(cached_srt)
                    print(f"\n[Scene {scene.index}/7] Reusing cached {cached_mp4.name} ({dur:.2f}s, {len(cues)} cues)")
                    mp4_path = cached_mp4
                else:
                    initial_tenant: str | None = None
                    if scene.index == 4:
                        ensure_apex_auto_and_false_alarm()
                    elif scene.index == 7:
                        initial_tenant = pick_best_economics_tenant()
                        print(f"  [scene 7] Selected tenant for Economics/Audit: {initial_tenant}")

                    mp4_path, dur, cues = await record_scene(
                        browser, scene, initial_tenant_label=initial_tenant
                    )

                scene_files.append(mp4_path)
                scene_timestamps[scene.slug] = (cumulative_offset, cumulative_offset + dur)
                for st, en, txt in cues:
                    combined_cues.append(
                        (cumulative_offset + st, cumulative_offset + en, txt)
                    )
                cumulative_offset += dur
        finally:
            await browser.close()

    (TMP_DIR / "scene_timestamps.json").write_text(
        json.dumps(scene_timestamps, indent=2), encoding="utf-8"
    )

    # Write combined punctuated SRT + pixel-exact 1920x1080 ASS
    combined_srt = TMP_DIR / "combined.srt"
    srt_blocks = [
        f"{i}\n{_fmt_srt_time(st)} --> {_fmt_srt_time(en)}\n{txt}\n"
        for i, (st, en, txt) in enumerate(combined_cues, start=1)
    ]
    combined_srt.write_text("\n".join(srt_blocks), encoding="utf-8")

    combined_ass = TMP_DIR / "combined.ass"
    write_ass_subtitles(combined_cues, combined_ass)

    # Concatenate all 7 scenes
    concat_list = TMP_DIR / "concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{f.resolve()}'" for f in scene_files) + "\n",
        encoding="utf-8",
    )

    out_clean = DEMO_DIR / "chainguard_full_demo.mp4"
    print(f"\nConcatenating 7 scenes -> {out_clean}")
    run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(out_clean),
        ]
    )

    # Burn in pixel-exact 1920x1080 ASS subtitles above the bottom Action Bar
    out_captioned = DEMO_DIR / "chainguard_full_demo_captioned.mp4"
    print(f"Burning 1080p ASS subtitles -> {out_captioned}")
    ass_escaped = str(combined_ass.resolve()).replace(":", "\\:")
    run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(out_clean),
            "-vf",
            f"ass='{ass_escaped}'",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out_captioned),
        ]
    )

    clean_dur = probe_duration(out_clean)
    cap_dur = probe_duration(out_captioned)
    print(
        f"\nDONE!\n"
        f"  1. {out_clean} ({clean_dur:.1f}s, {out_clean.stat().st_size / (1024*1024):.2f} MB)\n"
        f"  2. {out_captioned} ({cap_dur:.1f}s, {out_captioned.stat().st_size / (1024*1024):.2f} MB)"
    )


if __name__ == "__main__":
    asyncio.run(main())

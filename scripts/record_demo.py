#!/usr/bin/env python3
"""
ChainGuard Automated Loom-Style Product Demo Recorder.

Generates 7 independently synced scenes against https://chainguard.maziz.me:
- Neural voiceover via edge-tts (en-US-AndrewNeural, +4% rate)
- Exact audio-duration probing via ffprobe
- Playwright 1440x900 recording with smooth animated cyan cursor & click ripples
- Zero blank loading frames (precise -ss trim after UI hydration)
- Concatenated 1920x1080 H.264 + AAC MP4 (-movflags +faststart):
    1. demo/chainguard_full_demo.mp4
    2. demo/chainguard_full_demo_captioned.mp4 (burned-in subtitles)
"""

from __future__ import annotations

import asyncio
import math
import os
import re
import subprocess
import sys
import textwrap
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

import edge_tts
from playwright.async_api import Browser, Page, async_playwright

BASE_URL = os.getenv("DEMO_URL", "https://chainguard.maziz.me")
VOICE = "en-US-AndrewNeural"
RATE = "+4%"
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
        transition: transform 0.04s linear, width 0.12s ease, height 0.12s ease;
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
    narration: str
    choreograph: Callable[[Page, float], Awaitable[None]]


# Track cursor position across smooth moves
_cursor_pos = [720.0, 450.0]


async def smooth_move(page: Page, target_x: float, target_y: float, duration: float = 0.65) -> None:
    """Move mouse smoothly with ease-in-out cubic interpolation and update custom cursor."""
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
    """Smoothly glide to a Playwright locator, trigger click ripple, and click."""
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
    """Smoothly scroll an overflow container to target_top."""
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
    """Wait until ChainGuard navbar and at least one incident card have hydrated."""
    await page.wait_for_selector('select[aria-label="Active Tenant"]', timeout=25000)
    # Wait for incidents to load (aside queue buttons)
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
    # Slowly pan across brand, tenant switcher, tabs, Simulate CTA, Queue, and KPI cards
    await smooth_move(page, 130, 34, 0.8)
    await asyncio.sleep(1.0)
    await smooth_move(page, 310, 34, 0.9)
    await asyncio.sleep(1.0)
    await smooth_move(page, 720, 34, 1.0)
    await asyncio.sleep(1.0)
    await smooth_move(page, 1280, 34, 1.0)
    await asyncio.sleep(1.2)
    # Glide down to QueueSidebar
    await smooth_move(page, 180, 260, 1.0)
    await asyncio.sleep(1.2)
    await smooth_move(page, 180, 480, 1.0)
    await asyncio.sleep(1.0)
    # Glide across the 4 Blast-Radius KPI cards
    for x in (480, 740, 1000, 1260):
        await smooth_move(page, x, 245, 0.85)
        await asyncio.sleep(0.8)
    # Rest calmly on Source Evidence
    await smooth_move(page, 820, 420, 0.9)
    rem = target_dur - (time.monotonic() - t0)
    if rem > 0:
        await asyncio.sleep(rem)


async def scene_2_simulate_and_nlp(page: Page, target_dur: float) -> None:
    t0 = time.monotonic()
    sim_btn = page.get_by_role("button", name="Simulate Incoming Chaos")
    # Click Simulate twice
    await smooth_click_locator(page, sim_btn, duration=0.75, post_wait=2.2)
    await smooth_click_locator(page, sim_btn, duration=0.45, post_wait=2.2)

    # Filter to HITL Review and click the top high-risk incident
    hitl_pill = page.locator("aside").get_by_role("button", name="HITL Review", exact=True)
    await smooth_click_locator(page, hitl_pill, duration=0.7, post_wait=1.0)
    first_card = page.locator("aside button.w-full").first
    await smooth_click_locator(page, first_card, duration=0.7, post_wait=1.0)

    # Hover over highlighted entity spans so tooltips appear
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
    # Select an OPEN HITL incident
    hitl_pill = page.locator("aside").get_by_role("button", name="HITL Review", exact=True)
    await smooth_click_locator(page, hitl_pill, duration=0.5, post_wait=0.8)

    # Find first incident where Approve & Dispatch is enabled
    cards = page.locator("aside button.w-full")
    n_cards = await cards.count()
    approve_btn = page.get_by_role("button", name="Approve & Dispatch")
    for idx in range(min(n_cards, 8)):
        await smooth_click_locator(page, cards.nth(idx), duration=0.45, post_wait=0.5)
        if not await approve_btn.is_disabled():
            break

    detail_scroll_sel = "main > div:last-child > div:first-child"
    # Smoothly scroll to Backup Supplier Comparison table
    await smooth_scroll_container(page, detail_scroll_sel, 340, duration=1.4)
    await smooth_move(page, 780, 420, 0.8)
    await asyncio.sleep(1.8)

    # Scroll to Affected POs table
    await smooth_scroll_container(page, detail_scroll_sel, 680, duration=1.4)
    await smooth_move(page, 780, 480, 0.8)
    await asyncio.sleep(1.6)

    # Scroll to Drafted Expedite Email textarea
    await smooth_scroll_container(page, detail_scroll_sel, 1150, duration=1.4)
    textarea = page.locator("textarea").first
    if await textarea.is_visible():
        await smooth_click_locator(page, textarea, duration=0.6, post_wait=0.4)
        await page.keyboard.press("End")
        await page.keyboard.type("\n\nConfirmed expedited air slot priority — ChainGuard Ops.", delay=28)
        await asyncio.sleep(0.8)

    # Click Approve & Dispatch on pinned bottom ActionBar
    if not await approve_btn.is_disabled():
        await smooth_click_locator(page, approve_btn, duration=0.8, post_wait=1.8)

    rem = target_dur - (time.monotonic() - t0)
    if rem > 0:
        await asyncio.sleep(rem)


async def scene_4_offloading_filters(page: Page, target_dur: float) -> None:
    t0 = time.monotonic()
    auto_pill = page.locator("aside").get_by_role("button", name="Auto-Logged", exact=True)
    await smooth_click_locator(page, auto_pill, duration=0.7, post_wait=1.2)

    # Ensure at least 1 Auto-Logged item exists (simulate if empty)
    if await page.locator("aside button.w-full").count() == 0:
        sim_btn = page.get_by_role("button", name="Simulate Incoming Chaos")
        for _ in range(4):
            await smooth_click_locator(page, sim_btn, duration=0.4, post_wait=1.4)
            await smooth_click_locator(page, auto_pill, duration=0.4, post_wait=0.6)
            if await page.locator("aside button.w-full").count() > 0:
                break

    if await page.locator("aside button.w-full").count() > 0:
        await smooth_click_locator(page, page.locator("aside button.w-full").first, duration=0.6, post_wait=1.8)
        await smooth_move(page, 760, 140, 0.8)  # Point at Zero-LLM Local NLP badge
        await asyncio.sleep(1.5)

    # Click False Alarm filter pill
    fa_pill = page.locator("aside").get_by_role("button", name="False Alarm", exact=True)
    await smooth_click_locator(page, fa_pill, duration=0.75, post_wait=1.2)
    if await page.locator("aside button.w-full").count() > 0:
        await smooth_click_locator(page, page.locator("aside button.w-full").first, duration=0.6, post_wait=1.5)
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

    # Click Edit Entity Mapping on pinned ActionBar
    edit_btn = page.get_by_role("button", name="Edit Entity Mapping")
    await smooth_click_locator(page, edit_btn, duration=0.75, post_wait=1.0)

    # Select a different supplier in the inline override dropdown
    override_select = page.locator("main select").first
    if await override_select.is_visible():
        box = await override_select.bounding_box()
        if box:
            await smooth_move(page, box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, 0.65)
            await asyncio.sleep(0.8)
        options = await override_select.locator("option").all_text_contents()
        if len(options) > 3:
            val = await override_select.locator("option").nth(3).get_attribute("value")
            if val:
                await override_select.select_option(val)
                await asyncio.sleep(0.9)

        recalc_btn = page.get_by_role("button", name="Recalculate Blast Radius")
        await smooth_click_locator(page, recalc_btn, duration=0.7, post_wait=1.8)
        # Glide up to show updated supplier heading and recalculated KPIs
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
        await asyncio.sleep(1.0)
        await page.evaluate("([x, y]) => window.__cgClickRipple && window.__cgClickRipple(x, y)", [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2])

    # Switch to Nordic MedTech Systems
    await tenant_sel.select_option(label="Nordic MedTech Systems")
    await asyncio.sleep(2.2)

    # Glide over Nordic queue and click top Nordic incident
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
    # Click Economics tab
    econ_btn = page.locator("header nav").get_by_role("button", name="Economics")
    await smooth_click_locator(page, econ_btn, duration=0.75, post_wait=1.5)

    # Glide over top 4 KPI cards
    for x in (280, 560, 860, 1140):
        await smooth_move(page, x, 240, 0.6)
        await asyncio.sleep(0.5)

    # Smoothly scroll Economics tab down to show Cost/Latency bars & 50-Case Golden Benchmark table
    await smooth_scroll_container(page, "main > div", 260, duration=1.4)
    await smooth_move(page, 720, 380, 0.7)
    await asyncio.sleep(2.2)

    await smooth_scroll_container(page, "main > div", 620, duration=1.5)
    await smooth_move(page, 720, 540, 0.8)
    await asyncio.sleep(3.0)

    # Click Audit Log tab
    audit_btn = page.locator("header nav").get_by_role("button", name="Audit Log")
    await smooth_click_locator(page, audit_btn, duration=0.8, post_wait=1.8)

    # Smoothly scroll Audit Log to show SYSTEM & OPERATOR entries
    await smooth_scroll_container(page, "main > div", 240, duration=1.4)
    await smooth_move(page, 720, 420, 0.9)

    rem = target_dur - (time.monotonic() - t0)
    if rem > 0:
        await asyncio.sleep(rem)


SCENES: list[SceneSpec] = [
    SceneSpec(
        index=1,
        slug="01_overview",
        title="The Problem & ChainGuard Overview",
        narration=(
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
        narration=(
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
        narration=(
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
        narration=(
            "Not every alert needs human intervention or an LLM call. "
            "High-confidence minor delays under ten thousand dollars are auto-logged, "
            "and regional noise that doesn't impact our active suppliers is rejected as a false alarm, "
            "offloading routine traffic at zero LLM cost."
        ),
        choreograph=scene_4_offloading_filters,
    ),
    SceneSpec(
        index=5,
        slug="05_entity_remapping",
        title="Human-in-the-Loop Entity Remapping",
        narration=(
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
        narration=(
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
        narration=(
            "Finally, every decision is measurable and auditable. "
            "On our 50-case multilingual golden dataset, ChainGuard achieves 100% top-one entity resolution, "
            "100% false-alarm rejection, and over 95% cost savings compared to a naive LLM-only pipeline, "
            "backed by an immutable compliance ledger recording every automated route and operator approval. "
            "Thanks for watching."
        ),
        choreograph=scene_7_economics_and_audit,
    ),
]


# ---------------------------------------------------------------------------
# TTS, ffprobe, SRT offset helpers & ffmpeg rendering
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


async def generate_tts_and_subtitles(
    text: str, mp3_path: Path, srt_path: Path
) -> tuple[float, list[tuple[float, float, str]]]:
    """Generate neural MP3 via edge-tts with retries and clean <=62-char subtitle cues."""
    voices_to_try = [VOICE, VOICE, VOICE, "en-US-GuyNeural", "en-US-ChristopherNeural"]
    words: list[tuple[float, float, str]] = []
    last_exc: Exception | None = None

    for attempt, voice_name in enumerate(voices_to_try, start=1):
        words = []
        try:
            comm = edge_tts.Communicate(
                text, voice=voice_name, rate=RATE, boundary="WordBoundary"
            )
            with open(mp3_path, "wb") as f:
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
                    elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                        offset_s = chunk["offset"] / 10_000_000.0
                        dur_s = chunk["duration"] / 10_000_000.0
                        words.append((offset_s, offset_s + dur_s, chunk["text"]))
            if mp3_path.exists() and mp3_path.stat().st_size > 1000:
                last_exc = None
                break
        except Exception as exc:
            last_exc = exc
            wait_s = min(8, attempt * 2)
            print(f"  [retry {attempt}/{len(voices_to_try)}] edge-tts ({voice_name}) error: {exc}; waiting {wait_s}s...")
            await asyncio.sleep(wait_s)

    if last_exc is not None:
        raise last_exc

    audio_dur = probe_duration(mp3_path)

    # Group word timings into crisp ~9-word / <=62-char subtitle segments
    cues: list[tuple[float, float, str]] = []
    if words and all(len(w[2].split()) <= 3 for w in words):
        buf: list[tuple[float, float, str]] = []
        for w in words:
            buf.append(w)
            joined = " ".join(x[2] for x in buf)
            ends_punct = bool(re.search(r"[.,;:!?]$", w[2]))
            if len(buf) >= 10 or len(joined) >= 62 or (ends_punct and len(buf) >= 5):
                cues.append((buf[0][0], buf[-1][1], joined))
                buf = []
        if buf:
            cues.append((buf[0][0], buf[-1][1], " ".join(x[2] for x in buf)))
    else:
        # Split sentences cleanly across audio_dur into <=62-char readable lines
        chunks = textwrap.wrap(text, width=62)
        total_chars = sum(len(c) for c in chunks) or 1
        cursor = 0.0
        for line in chunks:
            seg_dur = audio_dur * (len(line) / total_chars)
            cues.append((cursor, cursor + seg_dur, line))
            cursor += seg_dur

    lines: list[str] = []
    for i, (st, en, txt) in enumerate(cues, start=1):
        lines.append(f"{i}\n{_fmt_srt_time(st)} --> {_fmt_srt_time(en)}\n{txt}\n")
    srt_path.write_text("\n".join(lines), encoding="utf-8")
    return audio_dur, cues


def run_ffmpeg(cmd: list[str]) -> None:
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed:\n{' '.join(cmd)}\n{res.stderr[-1200:]}")


async def record_scene(
    browser: Browser,
    scene: SceneSpec,
) -> tuple[Path, float, list[tuple[float, float, str]]]:
    print(f"\n[Scene {scene.index}/7] {scene.title}")
    mp3_path = TMP_DIR / f"{scene.slug}.mp3"
    srt_path = TMP_DIR / f"{scene.slug}.srt"
    raw_dir = TMP_DIR / f"{scene.slug}_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    # 1. Generate neural voiceover & probe exact duration
    audio_dur, cues = await generate_tts_and_subtitles(scene.narration, mp3_path, srt_path)
    target_dur = audio_dur + BREATHING_ROOM_SEC
    print(f"  Audio: {audio_dur:.2f}s -> target clip: {target_dur:.2f}s ({len(cues)} caption cues)")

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

    # Mark exact timestamp after hydration so we trim out any initial loading frames
    trim_start = max(0.0, time.monotonic() - ctx_t0)
    await smooth_move(page, 720, 450, duration=0.15)

    # Run scene choreography
    await scene.choreograph(page, target_dur)

    # Small tail buffer so ffmpeg has plenty of frames
    await asyncio.sleep(0.5)

    video = page.video
    await context.close()
    raw_webm = Path(await video.path())

    # 3. Mux scene video (scaled/padded to 1920x1080) + audio (padded with silence to match)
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


async def main() -> None:
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Recording ChainGuard Loom-style demo from: {BASE_URL}")
    scene_files: list[Path] = []
    combined_cues: list[tuple[float, float, str]] = []
    cumulative_offset = 0.0

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--disable-gpu-sandbox", "--no-sandbox"],
        )
        try:
            for scene in SCENES:
                mp4_path, dur, cues = await record_scene(browser, scene)
                scene_files.append(mp4_path)
                for st, en, txt in cues:
                    combined_cues.append(
                        (cumulative_offset + st, cumulative_offset + en, txt)
                    )
                cumulative_offset += dur
        finally:
            await browser.close()

    # Write combined SRT with exact cumulative scene offsets
    combined_srt = TMP_DIR / "combined.srt"
    srt_blocks = [
        f"{i}\n{_fmt_srt_time(st)} --> {_fmt_srt_time(en)}\n{txt}\n"
        for i, (st, en, txt) in enumerate(combined_cues, start=1)
    ]
    combined_srt.write_text("\n".join(srt_blocks), encoding="utf-8")

    # Concatenate all scenes losslessly into final web-optimized 1080p MP4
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

    # Burn in clean bottom captions matching maziz.me obsidian/ice-white palette
    out_captioned = DEMO_DIR / "chainguard_full_demo_captioned.mp4"
    print(f"Burning subtitles -> {out_captioned}")
    srt_escaped = str(combined_srt.resolve()).replace(":", "\\:")
    sub_style = (
        "FontName=DejaVu Sans,FontSize=12,"
        "PrimaryColour=&H00F7EEE8,OutlineColour=&H000F0906,"
        "BackColour=&HC806090F,BorderStyle=4,Outline=1,Shadow=0,"
        "MarginV=14,Alignment=2"
    )
    run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(out_clean),
            "-vf",
            f"subtitles='{srt_escaped}':force_style='{sub_style}'",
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

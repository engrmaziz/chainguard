"""Dual-mode supply chain entity extractor:
- NLP_MODE=serverless: Zero-PyTorch fast regex + multilingual disruption matcher + rapidfuzz/difflib gazetteer (+ optional Gemini fallback).
- NLP_MODE=local_ml: CPU-optimized GLiNER + regex post-processing.
"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

EXTRACTION_LABELS: list[str] = [
    "supplier_name",
    "location_port",
    "po_number",
    "sku_code",
    "delay_days",
    "disruption_type",
]

# Regex patterns for high-precision structured supply-chain entities
PO_REGEX = re.compile(r"\bPO[-\s]?\d{4,8}\b", re.IGNORECASE)
SKU_REGEX = re.compile(r"\bSKU[-\s]?[A-Z0-9]{2,6}(?:-[A-Z0-9]{2,6})?\b", re.IGNORECASE)
DELAY_REGEX = re.compile(
    r"\b(\d{1,3})(?:\s*-\s*\d{1,3})?[\s-]*(?:(?:calendar|business|working)[\s-]+)?(days?|weeks?|wks?|d[ií]as?|semanas?|Tage?n?|Wochen?)\b"
    r"|(\d{1,3})\s*(天|周|星期)",
    re.IGNORECASE,
)

# Curated global ports & logistics hubs for serverless location_port extraction
KNOWN_PORTS_REGEX = re.compile(
    r"\b(?:"
    r"Port\s+of\s+[A-Z][a-z]+|"
    r"Puerto\s+de\s+[A-Z][a-z]+|"
    r"Hafen\s+[A-Z][a-z]+|"
    r"Shenzhen|Kaohsiung|Busan|Osaka|Penang|Manzanillo|Hamburg|Haiphong|"
    r"Shanghai|Houston|Chennai|Rotterdam|Laredo|Singapore|Kobe|Yantian|"
    r"Bremerhaven|Ensenada|Incheon|Gothenburg|Aarhus|Bergen|Helsinki|"
    r"Long\s+Beach|Los\s+Angeles|Antwerp|Felixstowe|Ningbo|Qingdao|Tianjin"
    r")\b",
    re.IGNORECASE,
)

DISRUPTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:factory\s+fire|plant\s+fire|warehouse\s+fire|fire\s+outbreak|incendio|Brand)\b|火灾", re.IGNORECASE), "factory fire"),
    (re.compile(r"\b(?:port\s+strike|labor\s+strike|dockworkers?\s+strike|union\s+strike|strike|Streik|huelga)\b|罢工", re.IGNORECASE), "port strike"),
    (re.compile(r"\b(?:customs\s+hold|customs\s+inspection|retenci[oó]n\s+aduanera|retenido\s+en\s+aduana|aduana|Zoll)\b|海关扣留", re.IGNORECASE), "customs hold"),
    (re.compile(r"\b(?:power\s+outage|blackout|grid\s+failure|electricity\s+rationing|Stromausfall|apag[oó]n)\b|停电|限电", re.IGNORECASE), "power outage"),
    (re.compile(r"\b(?:insolvency|bankruptcy|chapter\s+11|receivership|Insolvenz|quiebra)\b|破产", re.IGNORECASE), "insolvency"),
    (re.compile(r"\b(?:typhoon|hurricane|cyclone|flooding|flood|earthquake|severe\s+weather|storm|Sturm)\b|台风|洪水", re.IGNORECASE), "severe weather"),
    (re.compile(r"\b(?:port\s+congestion|vessel\s+congestion|container\s+backlog|berth\s+delay|congestion|Stau|congesti[oó]n)\b|拥堵", re.IGNORECASE), "port congestion"),
    (re.compile(r"\b(?:equipment\s+failure|machine\s+breakdown|line\s+shutdown|production\s+halt|halt|Ausfall)\b|停产", re.IGNORECASE), "production halt"),
    (re.compile(r"\b(?:cyber\s*attack|ransomware|erp\s+outage|system\s+breach)\b", re.IGNORECASE), "cyberattack"),
    (re.compile(r"\b(?:quality\s+hold|quarantine|recall|defect|batch\s+failure)\b", re.IGNORECASE), "quality hold"),
    (re.compile(r"\b(?:shipping\s+delay|transit\s+delay|vessel\s+delay|carrier\s+delay|delayed|retraso|Versp[aä]tung)\b|延迟|延误", re.IGNORECASE), "shipping delay"),
]


@dataclass
class ExtractedEntity:
    text: str
    label: str
    start: int
    end: int
    score: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def detect_language(text: str) -> str:
    """Lightweight deterministic language detector for en, es, zh, de."""
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh"
    lower = text.lower()
    es_hits = sum(
        1
        for w in ("aduana", "retraso", "días", "envío", "puerto", "retenido", "proveedor", "huelga", "semana")
        if w in lower
    )
    de_hits = sum(
        1
        for w in ("hafen", "streik", "verspätung", "tage", "lieferung", "zoll", "ausfall", "wochen", "werk")
        if w in lower
    )
    if es_hits >= 2:
        return "es"
    if de_hits >= 2:
        return "de"
    return "en"


def parse_delay_days(entities: list[dict[str, Any]], raw_text: str) -> int:
    """Extract numeric delay in days from entities or raw text."""
    candidates: list[int] = []

    def _extract_from_str(s: str) -> None:
        for m in DELAY_REGEX.finditer(s):
            if m.group(1) and m.group(2):
                val = int(m.group(1))
                unit = m.group(2).lower()
                if unit.startswith(("week", "wk", "semana", "woche")):
                    val *= 7
                candidates.append(val)
            elif m.group(3) and m.group(4):
                val = int(m.group(3))
                unit = m.group(4)
                if unit in ("周", "星期"):
                    val *= 7
                candidates.append(val)

    for ent in entities:
        if ent.get("label") == "delay_days":
            _extract_from_str(str(ent.get("text", "")))

    if not candidates:
        _extract_from_str(raw_text)

    if not candidates:
        return 0
    return min(max(candidates), 120)


def _fuzzy_ratio(a: str, b: str) -> float:
    """Fast normalized similarity ratio in [0.0, 1.0] using rapidfuzz or difflib."""
    try:
        from rapidfuzz import fuzz  # type: ignore

        return float(fuzz.ratio(a, b)) / 100.0
    except Exception:
        return SequenceMatcher(None, a, b).ratio()


def _match_supplier_gazetteer(
    text: str,
    gazetteer: list[str],
) -> list[ExtractedEntity]:
    """
    Match tenant supplier names & aliases against text using exact substring
    and rapidfuzz/difflib sliding-window matching for typos/OCR noise.
    """
    if not gazetteer or not text:
        return []

    found: list[ExtractedEntity] = []
    lower_text = text.lower()

    # Sort longest terms first so full company names win over short abbreviations
    unique_terms = sorted(
        {t.strip() for t in gazetteer if t and len(t.strip()) >= 3},
        key=len,
        reverse=True,
    )

    # 1. Exact case-insensitive substring match
    for term in unique_terms:
        t_low = term.lower()
        # Require word boundaries for short acronyms (<=4 chars) to avoid false matches
        if len(t_low) <= 4:
            for m in re.finditer(rf"\b{re.escape(t_low)}\b", lower_text):
                found.append(
                    ExtractedEntity(
                        text=text[m.start() : m.end()],
                        label="supplier_name",
                        start=m.start(),
                        end=m.end(),
                        score=0.94,
                    )
                )
        else:
            start_idx = 0
            while True:
                idx = lower_text.find(t_low, start_idx)
                if idx == -1:
                    break
                found.append(
                    ExtractedEntity(
                        text=text[idx : idx + len(term)],
                        label="supplier_name",
                        start=idx,
                        end=idx + len(term),
                        score=0.95,
                    )
                )
                start_idx = idx + len(term)

    if found:
        return found

    # 2. Fuzzy token-window match for typos/OCR noise (e.g. "Busan Displayz")
    tokens = list(re.finditer(r"[A-Za-z0-9&\.\-]+", text))
    if not tokens:
        return []

    best_match: ExtractedEntity | None = None
    for term in unique_terms:
        if len(term) < 6:
            continue
        t_low = term.lower()
        word_count = len(t_low.split())
        for win_len in (word_count, max(1, word_count - 1), word_count + 1):
            if win_len > len(tokens):
                continue
            for i in range(0, len(tokens) - win_len + 1):
                span_start = tokens[i].start()
                span_end = tokens[i + win_len - 1].end()
                cand_str = text[span_start:span_end]
                score = _fuzzy_ratio(t_low, cand_str.lower())
                if score >= 0.80:
                    if best_match is None or score > best_match.score:
                        best_match = ExtractedEntity(
                            text=cand_str,
                            label="supplier_name",
                            start=span_start,
                            end=span_end,
                            score=round(min(0.93, score), 4),
                        )

    return [best_match] if best_match is not None else []


class ChainGuardExtractor:
    """Dual-mode entity extractor supporting serverless (zero-PyTorch) and local_ml (GLiNER)."""

    def __init__(self) -> None:
        self._model: Any = None
        self._model_name: str = "serverless-regex-gazetteer"
        self._loaded: bool = False

    def load(self) -> None:
        """Load GLiNER model only when NLP_MODE=local_ml; no-op in serverless mode."""
        if self._loaded:
            return
        self._loaded = True
        settings = get_settings()

        if settings.effective_nlp_mode != "local_ml":
            self._model = None
            self._model_name = "serverless-regex-gazetteer"
            logger.info("Extractor running in NLP_MODE=serverless (zero PyTorch)")
            return

        candidates = [
            settings.gliner_model,
            settings.gliner_fallback_model,
            "urchade/gliner_multi-v2.1",
            "urchade/gliner_small-v2.1",
        ]
        seen: set[str] = set()
        ordered_candidates = [m for m in candidates if m and not (m in seen or seen.add(m))]

        try:
            from gliner import GLiNER  # type: ignore
        except Exception as exc:
            logger.warning("GLiNER package unavailable (%s); using serverless extractor", exc)
            self._model_name = "serverless-regex-gazetteer"
            return

        for model_id in ordered_candidates:
            try:
                logger.info("Loading GLiNER model: %s (CPU)", model_id)
                self._model = GLiNER.from_pretrained(model_id)
                self._model_name = model_id
                logger.info("Successfully loaded GLiNER model: %s", model_id)
                return
            except Exception as exc:
                logger.warning("Failed to load GLiNER model %s: %s", model_id, exc)

        self._model_name = "serverless-regex-gazetteer"
        logger.warning("All GLiNER models failed to load; using serverless extractor")

    @property
    def model_name(self) -> str:
        return self._model_name

    def extract(
        self,
        text: str,
        threshold: float = 0.35,
        supplier_gazetteer: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Extract supply-chain entities with exact character spans and scores."""
        self.load()
        raw_entities: list[ExtractedEntity] = []

        # 1. Local ML pass (GLiNER) when active
        if self._model is not None and text.strip():
            try:
                preds = self._model.predict_entities(
                    text, EXTRACTION_LABELS, threshold=threshold
                )
                for p in preds:
                    start = int(p.get("start", 0))
                    end = int(p.get("end", 0))
                    if 0 <= start < end <= len(text):
                        raw_entities.append(
                            ExtractedEntity(
                                text=text[start:end],
                                label=str(p["label"]),
                                start=start,
                                end=end,
                                score=round(float(p.get("score", 0.5)), 4),
                            )
                        )
            except Exception as exc:
                logger.warning("GLiNER inference error: %s", exc)
        else:
            # Serverless fast supplier gazetteer + port extraction
            if supplier_gazetteer:
                raw_entities.extend(_match_supplier_gazetteer(text, supplier_gazetteer))
            for m in KNOWN_PORTS_REGEX.finditer(text):
                raw_entities.append(
                    ExtractedEntity(
                        text=m.group(0),
                        label="location_port",
                        start=m.start(),
                        end=m.end(),
                        score=0.82,
                    )
                )

        # 2. Deterministic regex post-processing for PO numbers, SKUs, delay days, disruption types
        for m in PO_REGEX.finditer(text):
            raw_entities.append(
                ExtractedEntity(
                    text=m.group(0),
                    label="po_number",
                    start=m.start(),
                    end=m.end(),
                    score=0.99,
                )
            )

        for m in SKU_REGEX.finditer(text):
            raw_entities.append(
                ExtractedEntity(
                    text=m.group(0),
                    label="sku_code",
                    start=m.start(),
                    end=m.end(),
                    score=0.99,
                )
            )

        for m in DELAY_REGEX.finditer(text):
            raw_entities.append(
                ExtractedEntity(
                    text=m.group(0),
                    label="delay_days",
                    start=m.start(),
                    end=m.end(),
                    score=0.96,
                )
            )

        for pattern, _canonical in DISRUPTION_PATTERNS:
            for m in pattern.finditer(text):
                raw_entities.append(
                    ExtractedEntity(
                        text=m.group(0),
                        label="disruption_type",
                        start=m.start(),
                        end=m.end(),
                        score=0.92,
                    )
                )

        deduped = self._deduplicate_spans(raw_entities)
        return [e.to_dict() for e in deduped]

    @staticmethod
    def _deduplicate_spans(entities: list[ExtractedEntity]) -> list[ExtractedEntity]:
        """Resolve overlapping spans while keeping highest-confidence non-overlapping spans."""
        sorted_ents = sorted(
            entities,
            key=lambda e: (-e.score, -(e.end - e.start), e.start),
        )
        accepted: list[ExtractedEntity] = []
        for ent in sorted_ents:
            overlaps = any(
                not (ent.end <= a.start or ent.start >= a.end) for a in accepted
            )
            if not overlaps:
                accepted.append(ent)
        accepted.sort(key=lambda e: e.start)
        return accepted


_extractor_singleton: ChainGuardExtractor | None = None


def get_extractor() -> ChainGuardExtractor:
    """Return global singleton extractor."""
    global _extractor_singleton
    if _extractor_singleton is None:
        _extractor_singleton = ChainGuardExtractor()
    return _extractor_singleton

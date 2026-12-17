"""
app/services/relevance_engine.py
==================================
NEW modular pre-processing layer (additive — does not alter existing flow).

Provides four cheap, LLM-free capabilities used to filter out irrelevant
NSE announcements *before* they consume bandwidth, CPU or LLM tokens:

  1. Subject scoring        — keyword score on the announcement subject line
                              (used by the scraper before a PDF is downloaded).
  2. First-page gate        — quick relevance check on page-1 text
                              (used by the extractor before full extraction/OCR).
  3. Event classification   — maps content to a coarse event_type.
  4. Newsworthiness scoring — 0-100 score gating LLM article generation.
  5. Structured summary     — compact extract sent to the LLM instead of the
                              full raw PDF text (the main token-reduction lever).

Design rules (production-safe):
  * FAIL-OPEN: any error or uncertainty results in *keeping* the item, so no
    genuine news is ever lost because of this layer. Token/PDF savings come
    only from confidently-irrelevant items.
  * All thresholds / toggles / keyword lists are runtime-configurable through
    `scraper_settings` (settings_service) with the code defaults below. No DB
    migration is required — missing keys fall back to defaults.
  * Zero new heavy dependencies; pure-Python regex + string ops. Negligible
    memory/CPU footprint (HF free-tier safe).
"""

import re
from typing import Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)

# Safe import — never let a settings failure break the pipeline.
try:
    from app.services.settings_service import settings_service
except Exception as exc:  # pragma: no cover - defensive
    logger.error(f"RelevanceEngine: settings_service import failed: {exc}")
    settings_service = None


# ──────────────────────────────────────────────────────────────────────
# Default keyword lists (overridable via settings_service)
# ──────────────────────────────────────────────────────────────────────

# Ordered list of (event_type, [keywords]). Order matters for classification:
# the first matching group wins.
_HIGH_PRIORITY_GROUPS: list[tuple[str, list[str]]] = [
    ("earnings", [
        "financial results", "quarterly results", "audited results",
        "unaudited results", "standalone results", "consolidated results",
        "earnings", "net profit", "profit after tax", "revenue from operations",
    ]),
    ("dividend", ["dividend", "interim dividend", "final dividend"]),
    ("bonus", ["bonus issue", "bonus share"]),
    ("split", ["stock split", "sub-division", "subdivision", "split of share"]),
    ("buyback", ["buyback", "buy back", "buy-back"]),
    ("acquisition", ["acquisition", "acquires", "acquire", "stake acquisition"]),
    ("merger", ["merger", "amalgamation", "scheme of arrangement", "demerger"]),
    ("order_win", [
        "large order", "order win", "contract win", "bags order", "bags contract",
        "secures order", "wins order", "wins contract", "awarded contract",
        "work order", "letter of intent", "letter of award", "purchase order",
        "bagging", "receiving of order", "receipt of order", "orders/contracts",
        "order/contract", "new order", "order book",
    ]),
    ("fundraising", [
        "fund raising", "fundraising", "fund raise", "raising of funds",
        "rights issue", "preferential issue", "preferential allotment",
        "qip", "qualified institutional placement", "issue of equity",
        "issuance of", "debenture", "ncd", "bonds",
    ]),
    ("promoter_activity", [
        "promoter stake", "promoter holding", "promoter group", "pledge",
        "encumbrance", "stake change", "acquisition of shares",
    ]),
    ("management_change", [
        "management change", "change in management", "resignation", "appointment",
        "cessation", "change in directorate", "reconstitution of board",
        "managing director", "chief executive", "chief financial",
        "key managerial", " ceo", " cfo", " md ",
    ]),
    ("regulatory", [
        "credit rating", "rating action", "board meeting outcome",
        "outcome of board meeting", "outcome of the board meeting",
        "corporate insolvency resolution", "insolvency resolution process",
        "nclt", "resolution plan", "liquidation",
    ]),
]

_DEFAULT_IGNORE_KEYWORDS: list[str] = [
    "agm notice", "annual general meeting", "egm", "extraordinary general meeting",
    "newspaper advertisement", "newspaper publication", "paper publication",
    "advertisement", "voting results", "e-voting", "evoting", "remote e-voting",
    "postal ballot", "share certificate", "duplicate share", "loss of share",
    "compliance certificate", "compliance report", "certificate under regulation",
    "regulation 7", "regulation 40", "regulation 74", "regulation 57",
    "trading window", "closure of trading window", "scrutinizer report",
    "scrutinizer", "record date intimation", "change in registrar",
    "registrar and share transfer", "rta", "sub-broker", "dematerialization",
    "transfer of shares", "investor presentation schedule", "scrutiniser",
    # Procedural meeting / conference-call notices (scheduling, not news).
    "institutional investor meet", "investor meet", "analyst meet", "analysts meet",
    "investor/analyst meet", "con. call", "conference call", "earnings call",
    "analyst call", "schedule of analyst", "intimation of meeting",
]

# Exact low-value subject categories that are never worth processing when the
# event is classified as 'other'. Hard-skipped by the scraper before download /
# extraction / AI. Does NOT affect scoring or high-priority events.
_DEFAULT_LOW_VALUE_SUBJECTS: set[str] = {
    "general updates",
    "updates",
    "shareholders meeting",
    "esop/esos/esps",
}

# Tokens that indicate financial materiality inside the body text.
_FIGURE_PATTERNS = [
    r"₹\s?[\d,]+(\.\d+)?",
    r"\brs\.?\s?[\d,]+(\.\d+)?",
    r"[\d,]+(\.\d+)?\s?(crore|cr\.?|lakh|lakhs|million|billion)\b",
    r"[\d]+(\.\d+)?\s?%",
    r"\beps\b",
    r"\bebitda\b",
    r"\bturnover\b",
    r"\brevenue\b",
    r"\bnet profit\b",
    r"\bprofit after tax\b",
    r"\bprofit before tax\b",
]

_ADMIN_PATTERNS = [
    r"\bcompliance\b", r"\bpostal ballot\b", r"\bagm\b", r"\btrading window\b",
    r"\bscrutin", r"\bnewspaper\b", r"\badvertisement\b", r"\be-?voting\b",
]


# ──────────────────────────────────────────────────────────────────────


class RelevanceEngine:
    """Cheap, fail-open relevance/filtering helpers. No LLM, no network."""

    # ── config helpers ──────────────────────────────────────

    @staticmethod
    def _enabled(key: str, default: bool) -> bool:
        if not settings_service:
            return default
        try:
            return settings_service.get_bool(key, default)
        except Exception:
            return default

    @staticmethod
    def _int(key: str, default: int) -> int:
        if not settings_service:
            return default
        try:
            return settings_service.get_int(key, default)
        except Exception:
            return default

    def _ignore_keywords(self) -> list[str]:
        if settings_service:
            try:
                raw = settings_service.get("relevance_ignore_keywords")
                if raw:
                    return [k.strip().lower() for k in raw.split(",") if k.strip()]
            except Exception:
                pass
        return _DEFAULT_IGNORE_KEYWORDS

    # ── 1. Subject scoring (pre-download) ───────────────────

    def score_subject(self, subject: str) -> tuple[int, str, str]:
        """
        Score an announcement subject 0-100 and infer event_type.
        Returns (score, event_type, reason). FAIL-OPEN: errors return a
        neutral keep-score.
        """
        try:
            text = (subject or "").lower().strip()
            if not text:
                return 40, "other", "empty_subject_neutral"

            event_type = self._match_event(text)
            ignore_hits = [k for k in self._ignore_keywords() if k in text]

            if event_type != "other":
                # A high-priority signal always wins over ignore keywords.
                return 80, event_type, f"high_priority:{event_type}"
            if ignore_hits:
                return 10, "other", f"ignore:{ignore_hits[0]}"
            # Unknown subject — keep (fail-open); revalidated downstream.
            return 40, "other", "neutral_unknown"
        except Exception as exc:
            logger.warning(f"score_subject failed (fail-open keep): {exc}")
            return 100, "other", "error_fail_open"

    # ── company-level dedup priority (additive; no effect on scoring) ──

    # Event-type → priority (higher wins). Subject overrides handle the cases
    # that share an event_type but differ in importance.
    _EVENT_PRIORITY: dict[str, int] = {
        "buyback": 95,
        "merger": 95,
        "acquisition": 95,
        "order_win": 90,
        "regulatory": 90,
        "dividend": 85,
        "earnings": 85,
        "bonus": 80,
        "split": 80,
        "fundraising": 80,
        "management_change": 75,
        "promoter_activity": 70,
        "sector_news": 50,
        "other": 40,
    }

    def event_priority(self, event_type: str, subject: str = "") -> int:
        """
        Priority for company-level consolidation (higher = keep as primary).
        Subject-aware so it can rank, e.g., a Board Meeting Outcome (100) above
        a CIRP (90) even though both classify as 'regulatory'. Purely additive —
        does NOT read or modify any scoring/classification state. FAIL-OPEN: any
        error returns a neutral 40.
        """
        try:
            subj = (subject or "").lower()
            et = (event_type or "other").lower()

            # Subject-specific overrides (checked first).
            if "board meeting" in subj:
                return 100
            if "appointment" in subj or "resignation" in subj or "cessation" in subj:
                return 80
            if "change in management" in subj or "change in directorate" in subj:
                return 75
            if "general updates" in subj or subj.strip() == "updates":
                return 20

            return self._EVENT_PRIORITY.get(et, 40)
        except Exception:
            return 40

    def _low_value_subjects(self) -> set:
        if settings_service:
            try:
                raw = settings_service.get("low_value_subjects")
                if raw:
                    return {s.strip().lower() for s in raw.split(",") if s.strip()}
            except Exception:
                pass
        return _DEFAULT_LOW_VALUE_SUBJECTS

    def is_low_value_subject(self, subject: str) -> bool:
        """
        Exact-match a routine low-value subject category (e.g. 'General Updates',
        'Updates', 'Shareholders meeting', 'ESOP/ESOS/ESPS').

        Used by the scraper as an early HARD skip — but ONLY when the event has
        already been classified as 'other'. Never affects scoring or any
        high-priority event type. FAIL-OPEN: any error returns False (keep).
        """
        try:
            text = (subject or "").strip().lower()
            return bool(text) and text in self._low_value_subjects()
        except Exception:
            return False

    def should_download(self, subject: str) -> tuple[bool, int, str, str]:
        """Decision used by the scraper before persisting/downloading a PDF."""
        if not self._enabled("relevance_filter_enabled", True):
            return True, 100, "other", "filter_disabled"
        threshold = self._int("relevance_subject_threshold", 30)
        score, event_type, reason = self.score_subject(subject)
        return score >= threshold, score, event_type, reason

    # ── 2. First-page relevance gate (pre-full-extraction) ──

    def is_first_page_relevant(self, page_text: str, subject: str = "") -> bool:
        """
        Quick gate on page-1 text before committing to full extraction + OCR.
        FAIL-OPEN: returns True on any doubt.
        """
        if not self._enabled("relevance_first_page_gate_enabled", True):
            return True
        try:
            # A strong subject signal alone is enough to proceed.
            subj_score, subj_event, _ = self.score_subject(subject)
            if subj_event != "other" or subj_score >= 60:
                return True

            text = (page_text or "").lower()
            if len(text.strip()) < 80:
                return True  # too little to judge — keep

            if self._match_event(text) != "other":
                return True
            if self._count_patterns(text, _FIGURE_PATTERNS) >= 2:
                return True

            ignore_hits = [k for k in self._ignore_keywords() if k in text]
            if ignore_hits:
                logger.info(f"First-page gate: irrelevant (ignore='{ignore_hits[0]}')")
                return False
            # Unknown — keep (fail-open).
            return True
        except Exception as exc:
            logger.warning(f"is_first_page_relevant failed (fail-open keep): {exc}")
            return True

    # ── 3 & 4. Classification + newsworthiness (pre-LLM) ────

    def classify(self, text: str, subject: str = "") -> str:
        """Return a coarse event_type from the supported list, else 'other'."""
        try:
            combined = f"{subject}\n{text}".lower()
            return self._match_event(combined)
        except Exception as exc:
            logger.warning(f"classify failed: {exc}")
            return "other"

    def newsworthiness(self, text: str, subject: str = "") -> int:
        """Score 0-100 based on financial materiality. FAIL-OPEN -> 100."""
        try:
            body = (text or "").lower()
            subj = (subject or "").lower()
            score = 0

            subj_event = self._match_event(subj)
            if subj_event != "other":
                score += 40
            elif any(k in subj for k in self._ignore_keywords()):
                score -= 20
            else:
                score += 20

            figures = self._count_patterns(body, _FIGURE_PATTERNS)
            score += min(40, figures * 8)

            if self._match_event(body) != "other":
                score += 20

            admin = self._count_patterns(body, _ADMIN_PATTERNS)
            score -= min(20, admin * 8)

            return max(0, min(100, score))
        except Exception as exc:
            logger.warning(f"newsworthiness failed (fail-open 100): {exc}")
            return 100

    def should_generate(self, text: str, subject: str = "") -> tuple[bool, str, int, str]:
        """
        Gate before LLM article generation.
        Returns (generate, event_type, score, reason). FAIL-OPEN.
        """
        if not self._enabled("newsworthiness_enabled", True):
            return True, self.classify(text, subject), 100, "gate_disabled"
        try:
            event_type = self.classify(text, subject)
            score = self.newsworthiness(text, subject)
            threshold = self._int("newsworthiness_threshold", 60)

            # A recognised high-priority event is inherently relevant stock news
            # (results, dividend, M&A, insolvency, board change, fundraising,
            # order win, etc.). Generate it regardless of figure density — many
            # material filings are qualitative (an acquisition or a CEO exit may
            # carry no ₹ figures) and were being wrongly dropped by the numeric
            # newsworthiness gate. Only 'other' is screened on figures/score.
            if event_type != "other":
                return True, event_type, max(score, threshold), f"event:{event_type}"

            if score >= threshold:
                return True, event_type, score, f"score>=threshold({threshold})"

            # 'other' with low score is the clear skip case.
            skip_other = self._enabled("skip_event_type_other", True)
            if skip_other:
                return False, event_type, score, f"other&low_score(<{threshold})"
            return False, event_type, score, f"low_score(<{threshold})"
        except Exception as exc:
            logger.warning(f"should_generate failed (fail-open keep): {exc}")
            return True, "other", 100, "error_fail_open"

    # ── 5. Structured summary (token reduction) ─────────────

    def build_structured_summary(
        self,
        text: str,
        company_name: str = "",
        symbol: str = "",
        subject: str = "",
        event_type: str = "",
    ) -> Optional[str]:
        """
        Build a compact, LLM-ready structured summary from raw extracted text.
        Returns None if the summary would be too sparse to be useful (caller
        then falls back to truncated raw text). FAIL-OPEN -> None.
        """
        if not self._enabled("structured_summary_enabled", True):
            return None
        try:
            max_chars = self._int("structured_summary_max_chars", 2500)
            body = text or ""
            if len(body.strip()) < 200:
                return None

            event_type = event_type or self.classify(body, subject)

            # Collect lines/sentences carrying figures or event keywords.
            sentences = re.split(r"(?<=[.!?])\s+|\n+", body)
            figures: list[str] = []
            key_points: list[str] = []
            seen: set[str] = set()

            fig_re = re.compile("|".join(_FIGURE_PATTERNS), re.IGNORECASE)
            for raw_sent in sentences:
                sent = raw_sent.strip()
                if len(sent) < 12 or len(sent) > 400:
                    continue
                low = sent.lower()
                key = low[:80]
                if key in seen:
                    continue

                has_figure = bool(fig_re.search(sent))
                has_event = self._match_event(low) != "other"
                if has_figure:
                    seen.add(key)
                    figures.append(sent)
                elif has_event and len(key_points) < 12:
                    seen.add(key)
                    key_points.append(sent)

                if len(figures) >= 18:
                    break

            if not figures and not key_points:
                return None

            parts: list[str] = []
            header = []
            if company_name:
                header.append(f"Company: {company_name}")
            if symbol:
                header.append(f"NSE Symbol: {symbol}")
            if subject:
                header.append(f"Announcement: {subject}")
            header.append(f"Event Type: {event_type}")
            parts.append("\n".join(header))

            if figures:
                parts.append("Financial Figures / Key Numbers:\n- " + "\n- ".join(figures[:18]))
            if key_points:
                parts.append("Key Announcement Points:\n- " + "\n- ".join(key_points[:12]))

            summary = "\n\n".join(parts).strip()
            if len(summary) < 200:
                return None
            if len(summary) > max_chars:
                summary = summary[:max_chars].rsplit("\n", 1)[0]
            return summary
        except Exception as exc:
            logger.warning(f"build_structured_summary failed (fall back to raw): {exc}")
            return None

    # ── internals ───────────────────────────────────────────

    @staticmethod
    def _match_event(text: str) -> str:
        for event_type, keywords in _HIGH_PRIORITY_GROUPS:
            for kw in keywords:
                if kw in text:
                    return event_type
        return "other"

    @staticmethod
    def _count_patterns(text: str, patterns: list[str]) -> int:
        count = 0
        for pat in patterns:
            try:
                if re.search(pat, text, re.IGNORECASE):
                    count += 1
            except re.error:
                continue
        return count


# Module-level singleton (mirrors the project's existing service pattern).
relevance_engine = RelevanceEngine()

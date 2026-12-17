"""
app/services/market_impact_scorer.py
======================================
NEW: Market News Quality/Impact Scoring Gate.

Evaluates NSE announcement content and assigns a 0-100 market-impact score
BEFORE full AI article generation.  Only announcements that score at or above
the configured threshold proceed to the article-generation step.

Design rules (production-safe):
  * ISOLATED: zero changes to any existing module. Integration is a single
    try/except block in news_service.py.
  * FAIL-CONFIGURABLE: scoring failure applies the configured failure policy
    ('skip' default, or 'generate').  The outer guard in news_service.py
    always falls through to generation if this module itself cannot be imported.
  * IDEMPOTENT: if scraped_pdfs.market_impact_score is already set, the cached
    score is reused - no redundant API call.
  * STRICT OUTPUT: AI must return {"score": N} only.  Any other output is
    treated as a scoring failure.
  * NO SENSITIVE DATA LOGGED: API keys and full PDF text are never logged.

Thresholds / grades
--------------------
  80-100 -> A   (very high market/stock impact)
  60-79  -> B   (significant company-specific impact)
  50-59  -> C   (informative, moderate/limited trading value)
  40-49  -> D   (low impact)
  0-39   -> NOISE (no meaningful practical market value)

  score >= threshold (default 50) -> generate
  score <  threshold              -> skip
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)

# Safe imports - never let a dependency failure break the pipeline.
try:
    from app.config import get_settings as _get_settings
    _settings = _get_settings()
except Exception as _exc:  # pragma: no cover
    logger.error(f"MarketImpactScorer: Failed to import settings: {_exc}")
    _settings = None  # type: ignore[assignment]

try:
    from app.services.settings_service import settings_service
except Exception as _exc:  # pragma: no cover
    logger.error(f"MarketImpactScorer: Failed to import settings_service: {_exc}")
    settings_service = None  # type: ignore[assignment]

try:
    from openai import OpenAI, OpenAIError
    _OPENAI_AVAILABLE = True
except Exception as _exc:  # pragma: no cover
    logger.error(f"MarketImpactScorer: openai package not available: {_exc}")
    OpenAI = None  # type: ignore[assignment,misc]
    OpenAIError = Exception  # type: ignore[assignment,misc]
    _OPENAI_AVAILABLE = False


# == Constants =================================================================

_DEFAULT_THRESHOLD: int = 50
_DEFAULT_FAILURE_POLICY: str = "generate"   # "generate" default so transient AI errors don't discard news
_DEFAULT_TIMEOUT: int = 30              # seconds
_MAX_TEXT_CHARS: int = 3000             # hard cap on text sent to scorer

_SYSTEM_PROMPT = (
    "You are a market impact evaluator for Indian stock market (NSE/BSE) announcements. "
    "Evaluate the provided announcement content and return ONLY a JSON object with a single "
    'integer field "score" between 0 and 100 representing the announcement\'s market impact. '
    "Do NOT include any explanation, markdown, code fences, or extra text. "
    'Respond with exactly this format: {"score": 75}'
)

_USER_PROMPT_TEMPLATE = """\
Company: {company_name}
NSE Symbol: {symbol}
Announcement Type: {announcement_type}

Announcement Content:
{content}

Rate the market impact on a 0-100 scale where:
- 80-100: Very high impact - earnings results, M&A, insolvency/NCLT, major fundraising, large order wins, dividend declarations, bonus/split
- 60-79: Significant company-specific impact - management changes, credit rating actions, board decisions with financial consequences, fundraising
- 50-59: Moderate informational value - material regulatory filings, significant operational updates with financial implications
- 40-49: Low impact - routine compliance with some content, minor operational updates
- 0-39: Noise - AGM/EGM notices, trading window closure, voting results, newspaper advertisements, share certificate issues, compliance-only certificates, administrative notices

Evaluate the ACTUAL CONTENT and its materiality for investors/traders, not just surface keywords.
Return ONLY: {{"score": N}}"""


# == Grade mapping =============================================================

def score_to_grade(score: int) -> str:
    """Deterministically convert a 0-100 score to a grade string.

    This is the single source of truth for grade determination.
    The AI is NEVER allowed to determine the grade independently.

    Ranges:
        80-100 -> A
        60-79  -> B
        50-59  -> C
        40-49  -> D
        0-39   -> NOISE
    """
    if score >= 80:
        return "A"
    if score >= 60:
        return "B"
    if score >= 50:
        return "C"
    if score >= 40:
        return "D"
    return "NOISE"


# == Result dataclass ==========================================================

@dataclass
class ScoringResult:
    """Outcome of one market-impact scoring attempt."""
    score: Optional[int] = None         # None on failure
    grade: str = ""                     # empty on failure
    should_generate: bool = True        # True = proceed to article generation
    was_cached: bool = False            # True = reused existing DB score (no API call)
    failure_reason: str = ""            # non-empty on failure
    api_error: bool = False             # True if the AI API itself failed


# == Client factory ============================================================

def _build_client():
    """Build an OpenAI-compatible client for the active provider (Groq or Gemini).
    Returns None if unavailable."""
    if not _OPENAI_AVAILABLE:
        return None
    try:
        from app.ai.provider import build_ai_client
        client = build_ai_client()
        if client is not None:
            return client
    except Exception as exc:
        logger.debug(f"MarketImpactScorer: provider builder notice: {exc}")

    # Fallback to direct resolution
    if _settings is None:
        return None
    try:
        provider = "groq"
        if settings_service:
            provider = settings_service.get("ai_provider", "groq")
        provider = str(provider).strip().lower()

        if provider == "gemini":
            api_key = getattr(_settings, "gemini_api_key", None)
            if settings_service:
                override = settings_service.get("gemini_api_key_override")
                if override:
                    api_key = override
            base_url = getattr(_settings, "gemini_base_url", "https://generativelanguage.googleapis.com/v1beta/openai/")
        else:
            api_key = getattr(_settings, "groq_api_key", None) or getattr(_settings, "grok_api_key", None)
            if settings_service:
                for k in ("groq_api_key_override", "grok_api_key_override"):
                    override = settings_service.get(k)
                    if override:
                        api_key = override
                        break
            base_url = getattr(_settings, "groq_base_url", None) or getattr(_settings, "grok_base_url", "https://api.groq.com/openai/v1")

        if not api_key:
            return None
        c = OpenAI(api_key=api_key, base_url=base_url)
        c._provider_name = provider
        c._custom_base_url = base_url
        return c
    except Exception as exc:
        logger.error(f"MarketImpactScorer: Failed to build client: {exc}")
        return None


# == Config helpers ============================================================

def _cfg_int(key: str, default: int) -> int:
    if settings_service:
        try:
            return settings_service.get_int(key, default)
        except Exception:
            pass
    return default


def _cfg_str(key: str, default: str) -> str:
    if settings_service:
        try:
            val = settings_service.get(key, default)
            return str(val) if val is not None else default
        except Exception:
            pass
    return default


def _cfg_bool(key: str, default: bool) -> bool:
    if settings_service:
        try:
            return settings_service.get_bool(key, default)
        except Exception:
            pass
    return default


# == Core scorer ===============================================================

class MarketImpactScorer:
    """
    Production-grade market impact scorer.

    Call `score_announcement(record)` from news_service.py.
    All other methods are internal helpers.
    """

    def score_announcement(self, record: object) -> ScoringResult:
        """
        Score an NSE announcement for market impact.

        Parameters
        ----------
        record : ScrapedPDF ORM instance (typed as object to avoid circular import)

        Returns
        -------
        ScoringResult
            Always returns a ScoringResult - never raises.
        """
        pdf_id = getattr(record, "id", None)
        symbol = getattr(record, "symbol", "") or ""
        company_name = getattr(record, "company_name", "") or ""
        announcement_type = getattr(record, "announcement_type", "") or ""
        extracted_text = getattr(record, "extracted_text", "") or ""

        # -- Feature kill-switch ------------------------------------------------
        if not _cfg_bool("market_impact_scoring_enabled", True):
            logger.debug(f"[PDF {pdf_id}] Market impact scoring disabled - proceeding")
            return ScoringResult(should_generate=True, failure_reason="scoring_disabled")

        # -- Idempotency: reuse cached score ------------------------------------
        cached_score = getattr(record, "market_impact_score", None)
        if cached_score is not None:
            try:
                cached_int = int(cached_score)
                grade = score_to_grade(cached_int)
                threshold = _cfg_int("market_impact_threshold", _DEFAULT_THRESHOLD)
                should_gen = cached_int >= threshold
                logger.info(
                    f"NSE announcement [PDF#{pdf_id}] {symbol} -> "
                    f"score={cached_int} -> grade={grade} -> "
                    f"{'GENERATE' if should_gen else 'SKIP'} (cached, no API call)"
                )
                return ScoringResult(
                    score=cached_int,
                    grade=grade,
                    should_generate=should_gen,
                    was_cached=True,
                )
            except (ValueError, TypeError):
                # Malformed cached value - fall through to fresh scoring.
                logger.warning(
                    f"[PDF {pdf_id}] Malformed cached score '{cached_score}' - re-scoring"
                )

        # -- Call AI scoring ----------------------------------------------------
        result = self._call_scoring_api(
            pdf_id=pdf_id,
            symbol=symbol,
            company_name=company_name,
            announcement_type=announcement_type,
            extracted_text=extracted_text,
        )

        # -- Persist score + grade to DB (non-fatal) ----------------------------
        if result.score is not None:
            self._persist_score(pdf_id, result.score, result.grade)

        return result

    # -- Internal: AI call -----------------------------------------------------

    def _call_scoring_api(
        self,
        *,
        pdf_id: Optional[int],
        symbol: str,
        company_name: str,
        announcement_type: str,
        extracted_text: str,
    ) -> ScoringResult:
        """Call the AI API and return a validated ScoringResult."""
        threshold = _cfg_int("market_impact_threshold", _DEFAULT_THRESHOLD)
        failure_policy = _cfg_str("market_impact_failure_policy", _DEFAULT_FAILURE_POLICY)
        timeout = _cfg_int("market_impact_timeout", _DEFAULT_TIMEOUT)

        # Hard-cap extracted text - never send the full PDF to the scorer.
        safe_content = (extracted_text or "").strip()[:_MAX_TEXT_CHARS]

        client = _build_client()
        if client is None:
            reason = "client_unavailable"
            logger.error(
                f"Market impact scoring failed -> announcement_id={pdf_id} -> "
                f"reason=CLIENT_UNAVAILABLE -> "
                f"{'SKIP' if failure_policy == 'skip' else 'GENERATE'}"
            )
            return self._failure_result(failure_policy, reason)

        active_provider = getattr(client, "_provider_name", None) or _cfg_str("ai_provider", "groq")
        configured_impact_model = _cfg_str("market_impact_model", "")
        if configured_impact_model:
            model = configured_impact_model
        elif str(active_provider).lower() == "gemini":
            model = _cfg_str("gemini_model", "") or (
                getattr(_settings, "gemini_model", None) or "gemini-3.8-flash"
            )
        else:
            model = _cfg_str("groq_model", "") or _cfg_str("grok_model", "") or (
                getattr(_settings, "groq_model", None) or getattr(_settings, "grok_model", None) or "qwen/qwen3.8-27b"
            )

        max_tokens = _cfg_int("market_impact_max_tokens", 1000)

        user_prompt = _USER_PROMPT_TEMPLATE.format(
            company_name=company_name or "Unknown",
            symbol=symbol or "Unknown",
            announcement_type=announcement_type or "Corporate Filing",
            content=safe_content if safe_content else "(no text extracted)",
        )

        try:
            from app.ai.provider import token_limit_kwargs, temperature_kwargs
            start_ms = int(time.time() * 1000)
            response = client.chat.completions.create(
                model=model,
                **token_limit_kwargs(model, max_tokens, client=client),  # accommodates reasoning tokens + JSON score
                **temperature_kwargs(model, 0.0, client=client),        # Deterministic scoring
                messages=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={"type": "json_object"},
                timeout=timeout,
            )
            elapsed_ms = int(time.time() * 1000) - start_ms
            raw = response.choices[0].message.content or ""
            logger.debug(
                f"[PDF {pdf_id}] Scorer raw response ({elapsed_ms}ms): {raw[:120]}"
            )

            return self._parse_and_validate(raw, pdf_id, threshold, failure_policy)

        except Exception as exc:
            err_str = str(exc)
            exc_type = type(exc).__name__
            status_code = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)

            try:
                from app.ai.provider import sanitize_error
                sanitized_msg = sanitize_error(exc)
            except Exception:
                sanitized_msg = err_str

            # Classify the error type for logging (without leaking API keys)
            is_timeout = any(k in err_str.lower() for k in ("timeout", "timed out"))
            is_rate_limit = any(
                k in err_str.lower() for k in ("rate_limit", "rate limit", "429")
            )
            reason = (
                "TIMEOUT" if is_timeout else
                ("RATE_LIMIT" if is_rate_limit else "API_ERROR")
            )
            status_info = f" HTTP {status_code}" if status_code else ""
            logger.error(
                f"Market impact scoring failed -> announcement_id={pdf_id} -> "
                f"reason={reason} [{exc_type}{status_info}]: {sanitized_msg} -> "
                f"{'SKIP' if failure_policy == 'skip' else 'GENERATE'}"
            )
            return self._failure_result(failure_policy, f"{reason.lower()}:{exc_type}", api_error=True)

    # -- Internal: parse & validate --------------------------------------------

    def _parse_and_validate(
        self,
        raw: str,
        pdf_id: Optional[int],
        threshold: int,
        failure_policy: str,
    ) -> ScoringResult:
        """Parse the AI's JSON response and validate the score strictly."""
        # Parse JSON
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.error(
                f"Market impact scoring failed -> announcement_id={pdf_id} -> "
                f"reason=MALFORMED_JSON ({exc}) -> "
                f"{'SKIP' if failure_policy == 'skip' else 'GENERATE'}"
            )
            return self._failure_result(failure_policy, "malformed_json")

        # Validate presence of 'score' key
        if "score" not in data:
            logger.error(
                f"Market impact scoring failed -> announcement_id={pdf_id} -> "
                f"reason=MISSING_SCORE_KEY -> "
                f"{'SKIP' if failure_policy == 'skip' else 'GENERATE'}"
            )
            return self._failure_result(failure_policy, "missing_score_key")

        raw_score = data["score"]

        # Must be an integer (not a bool, not a float, not a string)
        if not isinstance(raw_score, int) or isinstance(raw_score, bool):
            logger.error(
                f"Market impact scoring failed -> announcement_id={pdf_id} -> "
                f"reason=NON_INTEGER_SCORE "
                f"(type={type(raw_score).__name__} value={raw_score!r}) -> "
                f"{'SKIP' if failure_policy == 'skip' else 'GENERATE'}"
            )
            return self._failure_result(failure_policy, "non_integer_score")

        # Must be in valid range [0, 100]
        if raw_score < 0 or raw_score > 100:
            logger.error(
                f"Market impact scoring failed -> announcement_id={pdf_id} -> "
                f"reason=SCORE_OUT_OF_RANGE ({raw_score}) -> "
                f"{'SKIP' if failure_policy == 'skip' else 'GENERATE'}"
            )
            return self._failure_result(
                failure_policy, f"score_out_of_range:{raw_score}"
            )

        # Valid score - determine grade and decision deterministically
        grade = score_to_grade(raw_score)
        should_gen = raw_score >= threshold

        logger.info(
            f"NSE announcement [PDF#{pdf_id}] -> "
            f"score={raw_score} -> grade={grade} -> "
            f"{'GENERATE' if should_gen else 'SKIP'}"
        )

        return ScoringResult(
            score=raw_score,
            grade=grade,
            should_generate=should_gen,
        )

    # -- Internal: failure result ----------------------------------------------

    @staticmethod
    def _failure_result(
        policy: str, reason: str, api_error: bool = False
    ) -> ScoringResult:
        """Build a ScoringResult for a scoring failure according to policy."""
        should_gen = policy.lower() != "skip"
        return ScoringResult(
            score=None,
            grade="",
            should_generate=should_gen,
            failure_reason=reason,
            api_error=api_error,
        )

    # -- Internal: persist score to DB -----------------------------------------

    @staticmethod
    def _persist_score(pdf_id: Optional[int], score: int, grade: str) -> None:
        """Write market_impact_score and market_impact_grade to scraped_pdfs.

        Non-fatal: any DB error is logged and swallowed. The pipeline must
        never fail because of a score-persistence failure.
        """
        if pdf_id is None:
            return
        try:
            from app.database import get_db_session
            from app.database.models import ScrapedPDF
            with get_db_session() as session:
                record = session.get(ScrapedPDF, pdf_id)
                if record is not None:
                    record.market_impact_score = score
                    record.market_impact_grade = grade
        except Exception as exc:
            logger.warning(
                f"[PDF {pdf_id}] Failed to persist market impact score (non-fatal): {exc}"
            )


# == Module-level singleton (mirrors existing service pattern) =================
market_impact_scorer = MarketImpactScorer()

"""
app/services/subject_impact_scorer.py
========================================
Market Impact Scoring Gate #1 — "by Subject" (pre-scrape).

Scores an NSE announcement using ONLY its subject line + company/symbol,
BEFORE the PDF is ever downloaded or extracted. This is the first red box
of the production flow diagram:

    Scheduler -> Market Impact Scoring (by Subject) -> NSE Announcement Scraper -> ...

Running this gate here (instead of after download/extraction) is what
actually reduces token/compute use: announcements that score below the
threshold never consume a PDF download, OCR/extraction, or any later LLM
call at all.

Design rules (mirrors the project's existing scoring-gate conventions):
  * ISOLATED: does not alter any other module. Integration is a single
    try/except block in nse_scraper.py.
  * FAIL-OPEN BY DEFAULT: a scoring failure uses the configured failure
    policy ('generate' default -> proceed to scrape, so transient AI
    errors never silently discard real news).
  * STRICT OUTPUT: the AI must return {"score": N} only.
  * Shares its settings keys with the (now-superseded) pre-generation
    gate so the existing dashboard "Market Impact Scorer Model" field
    keeps working: market_impact_scoring_enabled, market_impact_threshold,
    market_impact_failure_policy, market_impact_timeout, market_impact_model,
    market_impact_max_tokens.

Prompt criteria (as supplied):
  80-100 -> significant impact on the overall stock market
  60-79  -> significant impact on the specific stock only
  40-59  -> informative, but lacks direct trading use/impact
  0-39   -> noise, no practical value or influence
  score >= threshold (default 40) -> proceed to scrape
  score <  threshold              -> skip (never download the PDF)
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)

try:
    from app.services.settings_service import settings_service
except Exception as _exc:  # pragma: no cover
    logger.error(f"SubjectImpactScorer: Failed to import settings_service: {_exc}")
    settings_service = None  # type: ignore[assignment]

try:
    from openai import OpenAIError
    _OPENAI_AVAILABLE = True
except Exception as _exc:  # pragma: no cover
    logger.error(f"SubjectImpactScorer: openai package not available: {_exc}")
    OpenAIError = Exception  # type: ignore[assignment,misc]
    _OPENAI_AVAILABLE = False


_DEFAULT_THRESHOLD: int = 40
_DEFAULT_FAILURE_POLICY: str = "generate"   # fail-open -> proceed to scrape
_DEFAULT_TIMEOUT: int = 20                   # seconds (subject-only call: should be fast)
_MAX_SUBJECT_CHARS: int = 300

_SYSTEM_PROMPT = (
    "You are a financial market expert. You will be given the subject of the news and "
    "the name of a company. You must analyze the potential impact of the news on the "
    "stock market and the specific stock's price, considering its relevance and "
    "usefulness for stock market traders and investors. Assign a score between 0 and 100 "
    "based on the following criteria:\n"
    "Scores of 80 to 100 are for news that significantly impacts the overall stock market.\n"
    "Scores of 60 to 80 are for news that significantly impacts the specific stock only.\n"
    "Scores of 40 to 60 are for news that is informative but lacks direct use or "
    "significant impact.\n"
    "Scores 0 to 40 are for news noise that has no practical value or influence.\n"
    "Assign a rating below 40 to any information that has no clear financial value, is "
    "irrelevant to traders, investors, or shareholders, or has no identifiable impact on "
    "the market. Ensure that all information rated 40 or above is actionable and useful "
    "for making financial decisions.\n"
    "Your output should only be the numeric score. "
    'Respond with ONLY a JSON object in exactly this format, no explanation, no markdown: {"score": 75}'
)

_USER_PROMPT_TEMPLATE = """\
Company: {company_name}
NSE Symbol: {symbol}

Subject of the news: {subject}

Rate the market impact of this subject on a 0-100 scale as instructed.
Return ONLY: {{"score": N}}"""


def score_to_grade(score: int) -> str:
    """Deterministic 0-100 -> grade mapping. The AI never decides the grade."""
    if score >= 80:
        return "A"
    if score >= 60:
        return "B"
    if score >= 40:
        return "C"
    return "NOISE"


@dataclass
class SubjectScoringResult:
    score: Optional[int] = None
    grade: str = ""
    should_proceed: bool = True     # True = proceed to download/scrape the PDF
    failure_reason: str = ""
    api_error: bool = False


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


def _build_client():
    """Build an OpenAI-compatible client for the active provider. None if unavailable."""
    if not _OPENAI_AVAILABLE:
        return None
    try:
        from app.ai.provider import build_ai_client
        return build_ai_client()
    except Exception as exc:
        logger.error(f"SubjectImpactScorer: Failed to build client: {exc}")
        return None


class SubjectImpactScorer:
    """
    Scores an NSE announcement subject line (pre-download) for market impact.
    Call `score_subject(...)` from nse_scraper.py. Never raises.
    """

    def score_subject(self, symbol: str, company_name: str, subject: str) -> SubjectScoringResult:
        if not _cfg_bool("market_impact_scoring_enabled", True):
            return SubjectScoringResult(should_proceed=True, failure_reason="scoring_disabled")

        threshold = _cfg_int("market_impact_threshold", _DEFAULT_THRESHOLD)
        failure_policy = _cfg_str("market_impact_failure_policy", _DEFAULT_FAILURE_POLICY)
        timeout = _cfg_int("market_impact_timeout", _DEFAULT_TIMEOUT)

        safe_subject = (subject or "").strip()[:_MAX_SUBJECT_CHARS]
        if not safe_subject:
            # Nothing to score — fail-open, never block an announcement on an
            # empty subject line (should not normally happen).
            return SubjectScoringResult(should_proceed=True, failure_reason="empty_subject")

        client = _build_client()
        if client is None:
            logger.error(
                f"Subject impact scoring failed -> symbol={symbol} -> reason=CLIENT_UNAVAILABLE -> "
                f"{'SKIP' if failure_policy == 'skip' else 'PROCEED'}"
            )
            return self._failure_result(failure_policy, "client_unavailable")

        try:
            from app.ai.provider import get_provider_model
            model = get_provider_model(for_market_impact=True)
        except Exception:
            model = "qwen/qwen3.8-27b"
        max_tokens = _cfg_int("market_impact_max_tokens", 1000)

        user_prompt = _USER_PROMPT_TEMPLATE.format(
            company_name=company_name or "Unknown",
            symbol=symbol or "Unknown",
            subject=safe_subject,
        )

        try:
            from app.ai.provider import token_limit_kwargs, temperature_kwargs
            start_ms = int(time.time() * 1000)
            response = client.chat.completions.create(
                model=model,
                **token_limit_kwargs(model, max_tokens, client=client),
                **temperature_kwargs(model, 0.0, client=client),
                messages=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={"type": "json_object"},
                timeout=timeout,
            )
            elapsed_ms = int(time.time() * 1000) - start_ms
            raw = response.choices[0].message.content or ""
            logger.debug(f"Subject scorer raw response ({elapsed_ms}ms) [{symbol}]: {raw[:120]}")
            return self._parse_and_validate(raw, symbol, threshold, failure_policy)
        except Exception as exc:
            err_str = str(exc)
            exc_type = type(exc).__name__
            try:
                from app.ai.provider import sanitize_error
                sanitized_msg = sanitize_error(exc)
            except Exception:
                sanitized_msg = err_str
            is_timeout = any(k in err_str.lower() for k in ("timeout", "timed out"))
            is_rate_limit = any(k in err_str.lower() for k in ("rate_limit", "rate limit", "429"))
            reason = "TIMEOUT" if is_timeout else ("RATE_LIMIT" if is_rate_limit else "API_ERROR")
            logger.error(
                f"Subject impact scoring failed -> symbol={symbol} -> reason={reason} "
                f"[{exc_type}]: {sanitized_msg} -> {'SKIP' if failure_policy == 'skip' else 'PROCEED'}"
            )
            return self._failure_result(failure_policy, f"{reason.lower()}:{exc_type}", api_error=True)

    def _parse_and_validate(
        self, raw: str, symbol: str, threshold: int, failure_policy: str
    ) -> SubjectScoringResult:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.error(f"Subject impact scoring failed -> symbol={symbol} -> reason=MALFORMED_JSON ({exc})")
            return self._failure_result(failure_policy, "malformed_json")

        if "score" not in data:
            logger.error(f"Subject impact scoring failed -> symbol={symbol} -> reason=MISSING_SCORE_KEY")
            return self._failure_result(failure_policy, "missing_score_key")

        raw_score = data["score"]
        if not isinstance(raw_score, int) or isinstance(raw_score, bool):
            logger.error(f"Subject impact scoring failed -> symbol={symbol} -> reason=NON_INTEGER_SCORE")
            return self._failure_result(failure_policy, "non_integer_score")

        if raw_score < 0 or raw_score > 100:
            logger.error(f"Subject impact scoring failed -> symbol={symbol} -> reason=SCORE_OUT_OF_RANGE ({raw_score})")
            return self._failure_result(failure_policy, f"score_out_of_range:{raw_score}")

        grade = score_to_grade(raw_score)
        should_proceed = raw_score >= threshold
        logger.info(
            f"Subject impact [{symbol}] -> score={raw_score} -> grade={grade} -> "
            f"{'SCRAPE' if should_proceed else 'SKIP'}"
        )
        return SubjectScoringResult(score=raw_score, grade=grade, should_proceed=should_proceed)

    @staticmethod
    def _failure_result(policy: str, reason: str, api_error: bool = False) -> SubjectScoringResult:
        should_proceed = policy.lower() != "skip"
        return SubjectScoringResult(
            score=None, grade="", should_proceed=should_proceed,
            failure_reason=reason, api_error=api_error,
        )


subject_impact_scorer = SubjectImpactScorer()

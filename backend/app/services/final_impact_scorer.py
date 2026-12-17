"""
app/services/final_impact_scorer.py
======================================
Market Impact Scoring Gate #2 — "by Title, Summary, Full News" (final).

Scores the AI-GENERATED article (title + ~60-word summary + full body),
AFTER AI News Generation and BEFORE the article is checked for duplicates
or saved. This is the second red box of the production flow diagram:

    AI News Generation -> Market Impact Scoring (final) -> Article Duplicate
    Check -> SEO Metadata Generation -> MySQL Database

Running this gate on the GENERATED content (not the raw PDF text) is the
final quality gate: even a source filing that looked promising can produce
an article that, on review, has no real trading/investment utility — this
catches that before it is ever saved or gets SEO metadata generated for it
(saving further tokens on content that will be discarded anyway).

Design rules (mirrors the project's existing scoring-gate conventions):
  * ISOLATED: does not alter any other module. Integration is a single
    try/except block in news_service.py.
  * FAIL-OPEN BY DEFAULT: a scoring failure uses the configured failure
    policy ('generate' default -> proceed to publish).
  * STRICT OUTPUT: the AI must return {"score": N} only.
  * Settings: final_scoring_enabled, final_scoring_threshold,
    final_scoring_failure_policy, final_scoring_timeout, final_scoring_model,
    final_scoring_max_tokens.

Prompt criteria (as supplied — distinct grading scale from the subject gate):
  Category A: 90-100 - major impact on the company AND the broader market/sector/index.
  Category B: 80-89  - major impact on the specific company only.
  Category C: 70-79  - important, normal/moderate impact; essential awareness.
  Category D: 60-69  - relevant for awareness, not directly tradeable.
  score >= threshold (default 60) -> publish
  score <  threshold              -> skip (never saved to the database)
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
    logger.error(f"FinalImpactScorer: Failed to import settings_service: {_exc}")
    settings_service = None  # type: ignore[assignment]

try:
    from openai import OpenAIError
    _OPENAI_AVAILABLE = True
except Exception as _exc:  # pragma: no cover
    logger.error(f"FinalImpactScorer: openai package not available: {_exc}")
    OpenAIError = Exception  # type: ignore[assignment,misc]
    _OPENAI_AVAILABLE = False


_DEFAULT_THRESHOLD: int = 60
_DEFAULT_FAILURE_POLICY: str = "generate"   # fail-open -> proceed to publish
_DEFAULT_TIMEOUT: int = 30
_MAX_BODY_CHARS: int = 4000

_SYSTEM_PROMPT = (
    "Act as a Financial Head specializing in news evaluation for traders and investors. "
    "Evaluate each news item—consisting of a title, a sixty-word summary, and the full "
    "article—based on its decision-making utility for market participants.\n"
    "Categorize the news into one of four distinct classes:\n"
    "Category A: 90-100. Confirm the news causes a major impact on the specific company "
    "as well as the overall stock market, sector, index, or economy, evaluated from a "
    "trader or investor perspective.\n"
    "Category B: 80-89. Confirm the news causes a major impact on the specific company "
    "from a trader or investor perspective.\n"
    "Category C: (70-79) - Represents important news for traders, investors, or "
    "shareholders related to finance. This information is significant and may have a "
    "normal or moderate impact on the stock market, specific company, or stock prices, "
    "making it essential for market participants to be aware of, even if it doesn't "
    "cause a major shift.\n"
    "Category D: (60-69) - Covers information that is relevant for a company, trader, or "
    "investor to know, but cannot be directly used for trading. This news is important "
    "for general awareness but won't drive significant movement in the financial markets "
    "or stock prices.\n"
    "Exclude any information that lacks clear financial utility or market impact, "
    "ensuring everything rated 60 or above is actionable.\n"
    "Provide a clear rating and exact score for each piece of news. Your output should "
    "only contain the numerical score. "
    'Respond with ONLY a JSON object in exactly this format, no explanation, no markdown: {"score": 85}'
)

_USER_PROMPT_TEMPLATE = """\
Company: {company_name}
NSE Symbol: {symbol}

Title: {title}

Summary: {summary}

Full Article: {body}

Rate this news item's decision-making utility for traders/investors as instructed.
Return ONLY: {{"score": N}}"""


def score_to_grade(score: int) -> str:
    """Deterministic 0-100 -> grade mapping. The AI never decides the grade."""
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "NOISE"


@dataclass
class FinalScoringResult:
    score: Optional[int] = None
    grade: str = ""
    should_publish: bool = True     # True = proceed to duplicate-check/save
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
    if not _OPENAI_AVAILABLE:
        return None
    try:
        from app.ai.provider import build_ai_client
        return build_ai_client()
    except Exception as exc:
        logger.error(f"FinalImpactScorer: Failed to build client: {exc}")
        return None


class FinalImpactScorer:
    """
    Scores the AI-GENERATED article (title/summary/body) after generation,
    before it is checked for duplicates, given SEO metadata, or saved.
    Call `score_final(...)` from news_service.py. Never raises.
    """

    def score_final(
        self, pdf_id: Optional[int], symbol: str, company_name: str,
        title: str, summary: str, body: str,
    ) -> FinalScoringResult:
        if not _cfg_bool("final_scoring_enabled", True):
            return FinalScoringResult(should_publish=True, failure_reason="scoring_disabled")

        threshold = _cfg_int("final_scoring_threshold", _DEFAULT_THRESHOLD)
        failure_policy = _cfg_str("final_scoring_failure_policy", _DEFAULT_FAILURE_POLICY)
        timeout = _cfg_int("final_scoring_timeout", _DEFAULT_TIMEOUT)

        client = _build_client()
        if client is None:
            logger.error(
                f"Final impact scoring failed -> pdf_id={pdf_id} -> reason=CLIENT_UNAVAILABLE -> "
                f"{'SKIP' if failure_policy == 'skip' else 'PUBLISH'}"
            )
            return self._failure_result(failure_policy, "client_unavailable")

        model = _cfg_str("final_scoring_model", "")
        if not model:
            try:
                from app.ai.provider import get_provider_model
                model = get_provider_model()
            except Exception:
                model = "qwen/qwen3.8-27b"
        max_tokens = _cfg_int("final_scoring_max_tokens", 1000)

        user_prompt = _USER_PROMPT_TEMPLATE.format(
            company_name=company_name or "Unknown",
            symbol=symbol or "Unknown",
            title=(title or "").strip(),
            summary=(summary or "").strip(),
            body=(body or "").strip()[:_MAX_BODY_CHARS],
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
            logger.debug(f"Final scorer raw response ({elapsed_ms}ms) [pdf={pdf_id}]: {raw[:120]}")
            result = self._parse_and_validate(raw, pdf_id, threshold, failure_policy)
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
                f"Final impact scoring failed -> pdf_id={pdf_id} -> reason={reason} "
                f"[{exc_type}]: {sanitized_msg} -> {'SKIP' if failure_policy == 'skip' else 'PUBLISH'}"
            )
            result = self._failure_result(failure_policy, f"{reason.lower()}:{exc_type}", api_error=True)

        if result.score is not None:
            self._persist_score(pdf_id, result.score, result.grade)
        return result

    def _parse_and_validate(
        self, raw: str, pdf_id: Optional[int], threshold: int, failure_policy: str
    ) -> FinalScoringResult:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.error(f"Final impact scoring failed -> pdf_id={pdf_id} -> reason=MALFORMED_JSON ({exc})")
            return self._failure_result(failure_policy, "malformed_json")

        if "score" not in data:
            logger.error(f"Final impact scoring failed -> pdf_id={pdf_id} -> reason=MISSING_SCORE_KEY")
            return self._failure_result(failure_policy, "missing_score_key")

        raw_score = data["score"]
        if not isinstance(raw_score, int) or isinstance(raw_score, bool):
            logger.error(f"Final impact scoring failed -> pdf_id={pdf_id} -> reason=NON_INTEGER_SCORE")
            return self._failure_result(failure_policy, "non_integer_score")

        if raw_score < 0 or raw_score > 100:
            logger.error(f"Final impact scoring failed -> pdf_id={pdf_id} -> reason=SCORE_OUT_OF_RANGE ({raw_score})")
            return self._failure_result(failure_policy, f"score_out_of_range:{raw_score}")

        grade = score_to_grade(raw_score)
        should_publish = raw_score >= threshold
        logger.info(
            f"Final impact [pdf={pdf_id}] -> score={raw_score} -> grade={grade} -> "
            f"{'PUBLISH' if should_publish else 'SKIP'}"
        )
        return FinalScoringResult(score=raw_score, grade=grade, should_publish=should_publish)

    @staticmethod
    def _failure_result(policy: str, reason: str, api_error: bool = False) -> FinalScoringResult:
        should_publish = policy.lower() != "skip"
        return FinalScoringResult(
            score=None, grade="", should_publish=should_publish,
            failure_reason=reason, api_error=api_error,
        )

    @staticmethod
    def _persist_score(pdf_id: Optional[int], score: int, grade: str) -> None:
        """Write final_impact_score/grade to scraped_pdfs. Non-fatal."""
        if pdf_id is None:
            return
        try:
            from app.database import get_db_session
            from app.database.models import ScrapedPDF
            with get_db_session() as session:
                record = session.get(ScrapedPDF, pdf_id)
                if record is not None:
                    record.final_impact_score = score
                    record.final_impact_grade = grade
        except Exception as exc:
            logger.warning(f"[PDF {pdf_id}] Failed to persist final impact score (non-fatal): {exc}")


final_impact_scorer = FinalImpactScorer()

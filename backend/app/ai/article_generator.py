"""
app/ai/article_generator.py — preserved from original.
Uses settings_service for runtime API key override support (Upgrade 5).
"""

import html
import json
import re
import time
from dataclasses import dataclass
from typing import Optional

from app.config import get_settings
from app.utils.helpers import chunk_text, truncate
from app.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()

try:
    from openai import OpenAI, OpenAIError
except Exception as exc:
    logger.error(f"AI Generation: Failed to import openai: {exc}")
    OpenAI = None
    OpenAIError = Exception

# UPGRADE: Safe import of settings_service to prevent NameError
try:
    from app.services.settings_service import settings_service
except Exception as exc:
    logger.error(f"AI Generation: Critical - Failed to import settings_service: {exc}")
    settings_service = None

# UPGRADE: Safe import of relevance_engine for token-reducing structured summary
try:
    from app.services.relevance_engine import relevance_engine
except Exception as exc:
    logger.error(f"AI Generation: Failed to import relevance_engine: {exc}")
    relevance_engine = None

_client: Optional[OpenAI] = None


def _get_client() -> OpenAI:
    global _client
    try:
        from app.ai.provider import build_ai_client, get_active_provider, get_provider_api_key, get_provider_base_url
        provider = get_active_provider()
        api_key = get_provider_api_key(provider)
        base_url = get_provider_base_url(provider)
        if (
            _client is None
            or getattr(_client, '_provider_name', None) != provider
            or getattr(_client, '_api_key', None) != api_key
            or getattr(_client, '_custom_base_url', None) != base_url
        ):
            c = build_ai_client(provider)
            if c is not None:
                _client = c
                return _client
    except Exception as exc:
        logger.warning(f"AI Generation: Failed to build client via provider: {exc}")

    # Fallback to direct resolution
    api_key = getattr(settings, "groq_api_key", None) or getattr(settings, "grok_api_key", None)
    if settings_service:
        try:
            override_key = settings_service.get("groq_api_key_override") or settings_service.get("grok_api_key_override")
            if override_key:
                api_key = override_key
        except Exception as exc:
            logger.warning(f"AI Generation: Failed to read API key override: {exc}")

    base_url = getattr(settings, "groq_base_url", None) or getattr(settings, "grok_base_url", "https://api.groq.com/openai/v1")
    if _client is None or getattr(_client, '_api_key', None) != api_key:
        _client = OpenAI(api_key=api_key, base_url=base_url)
        _client._api_key = api_key
        _client._custom_base_url = base_url
        _client._provider_name = "groq"
    return _client


@dataclass
class ArticleResult:
    article_title: str = ""
    article_summary: str = ""
    article_body: str = ""
    seo_title: str = ""
    seo_description: str = ""
    seo_keywords: str = ""
    suggested_category: str = ""
    tokens_used: int = 0
    generation_time_ms: int = 0
    model_used: str = ""
    success: bool = False
    error: str = ""
    transient_error: bool = False


@dataclass
class SeoResult:
    seo_title: str = ""
    seo_description: str = ""
    seo_keywords: str = ""
    tokens_used: int = 0
    generation_time_ms: int = 0
    model_used: str = ""
    success: bool = False
    error: str = ""


_SYSTEM_PROMPT = """Act as a professional financial news writer covering Indian stock markets (NSE/BSE).
Using the provided text or PDF, generate a news article written entirely in simple Indian English for better understanding.

CONTENT RULES — follow every rule strictly:

1. Language & Tone: Use simple Indian English for better understanding. Professional, objective, factual. NO speculation, NO generic filler, NO repetition, NO clickbait, NO sensationalism.

2. Source discipline: Use ONLY the provided announcement/PDF text and available source information. Do NOT invent or assume any facts, figures, dates, quotes, financial results, market reactions, or future expectations. Preserve all company names, figures, dates, and percentages exactly as stated. Do NOT calculate or derive any figure (percentages, growth, margins, totals) not explicitly stated in the source. Do NOT provide unsupported stock-price predictions or investment advice. Ensure 100% of all information from the source is covered.

3. article_title — create a title of 50 to 100 characters (including spaces) that is highly meaningful and fully summarizes the news. Must be specific, factual, and representative of the main news (no clickbait, no exaggeration). Before returning the JSON, you must internally count the title characters. If the title exceeds 100 characters, you MUST rewrite and shorten it. Repeat this internally until the title is 50–100 characters. Never return a title longer than 100 characters.

4. article_summary — write a short summary of 50 to 60 words (count every word), ensuring the first 160 characters contain the complete gist of the news to make it self-contained and attractive.

5. article_body — write a full news body of at least 250 words to 300 words, using the inverted-pyramid structure, starting with the most important information to keep readers engaged. Ensure 100% of all information from the source is covered, keeping the length up to 300 words. Write as PLAIN TEXT in 2 to 4 flowing paragraphs separated by a single blank line. DO NOT use ANY HTML or markdown tags — no <p>, <h2>, <strong>, <ul>, <li>, <br>, no **bold**, no ## headings, no bullet characters (-, *, •). DO NOT use headings, sub-headings, labels (e.g. "Key Highlights:" or "Market Impact:"), or lists. Write natural newspaper prose only.

6. Strip all legal disclaimers, address headers, "Yours faithfully", and boilerplate from the output.

7. Self-verification (internal, before generating the JSON): confirm that —
   - article_title is 50–100 characters (count characters including spaces; if >100 characters, rewrite and shorten until ≤100)
   - article_summary is 50–60 words
   - the first 160 characters of article_summary contain the complete gist of the news
   - article_body is at least 250 words to 300 words
   - no facts, figures, or quotes are invented
   - the inverted-pyramid structure is followed and 100% of all source information is covered
   If any check fails, revise before responding.

Output Requirements:
- Respond ONLY with a valid JSON object. NO markdown code fences (```), NO preamble.
- Fields: article_title, article_summary, article_body, suggested_category.
  (Do NOT generate SEO metadata here — it is produced separately, later in the pipeline.)
- EVERY field value must be plain text with NO HTML/markdown tags.

Categories: Corporate Announcements, Financial Results, Dividends, Board Decisions, Mergers & Acquisitions, Regulatory, IPO & Listings, Other."""


_SEO_SYSTEM_PROMPT = """You are an SEO specialist for an Indian financial news website.
Given a published news article's title, summary, and body, produce concise SEO metadata.

Rules:
1. seo_title — at most 60 characters, factual, includes the company/stock name where natural, no clickbait.
2. seo_description — at most 160 characters, a compelling factual summary suitable as a search-result snippet.
3. seo_keywords — 5 to 8 comma-separated keywords/phrases relevant to the article (company name, symbol, event type, sector), no hashtags.
4. Use ONLY information present in the supplied article. Do NOT invent facts.

Output Requirements:
- Respond ONLY with a valid JSON object, no markdown code fences, no preamble.
- Fields: seo_title, seo_description, seo_keywords.
- Every field value must be plain text."""


def _build_user_prompt(text: str, company_name: str, symbol: str,
                       announcement_type: str, is_structured: bool = False) -> str:
    context = []
    if company_name: context.append(f"Company: {company_name}")
    if symbol: context.append(f"NSE Symbol: {symbol}")
    if announcement_type: context.append(f"Announcement Type: {announcement_type}")
    context_block = "\n".join(context)

    if is_structured:
        # Token-reduced path: `text` is already a compact structured summary.
        return f"""CORPORATE FILING CONTEXT:
{context_block}

STRUCTURED FILING SUMMARY (pre-extracted key facts & figures):
---
{text}
---

Generate a production-grade, investor-focused financial news article based ONLY on the facts above. Write article_body as plain-text paragraphs with NO tags, headings, or bullets."""

    # Fallback path: raw extracted text (truncated as before).
    truncated_text = truncate(text, max_chars=10000)
    return f"""RAW CORPORATE FILING DATA:
{context_block}

TEXT EXTRACTED FROM PDF:
---
{truncated_text}
---

Generate a production-grade financial news article based ONLY on the data above. Write article_body as plain-text paragraphs with NO tags, headings, or bullets."""


class ArticleGenerator:

    def generate(self, extracted_text: str, company_name: str = "", symbol: str = "",
                 announcement_type: str = "", event_type: str = "", pdf_id: int = 0) -> ArticleResult:
        # Strict quality filter
        min_chars = 200
        if settings_service:
            try:
                min_chars = settings_service.get_int("ai_min_input_chars", 200)
            except Exception as exc:
                logger.warning(f"AI Generation: Settings read failed (ai_min_input_chars): {exc}")
        if not extracted_text or len(extracted_text.strip()) < min_chars:
            return ArticleResult(success=False, error="Source text too sparse for quality generation", transient_error=False)

        # Noise/Garbage detection: check alphanumeric density
        alnum_count = sum(1 for c in extracted_text if c.isalnum())
        density = alnum_count / len(extracted_text)
        if density < 0.4:
             return ArticleResult(success=False, error=f"Text quality too low (density={density:.2f}). Skipping generation.", transient_error=False)

        # UPGRADE: AI input optimization — measure content, detect long documents,
        # and HARD-CAP the text sent to the model so excessively long PDFs cannot
        # exhaust the completion-token budget (the json_validate_failed / "max
        # completion tokens reached" failure). Input-size only — no change to
        # classification, scoring, filters, prompts or generation workflow.
        raw_chars = len(extracted_text)
        raw_words = len(extracted_text.split())
        logger.info(f"AI Input Analysis [PDF#{pdf_id}] chars={raw_chars} words={raw_words}")
        is_long = raw_chars > self._long_chars() or raw_words > self._long_words()
        if is_long:
            logger.info(f"Long document detected [PDF#{pdf_id}] chars={raw_chars} words={raw_words}")

        # UPGRADE: Token reduction — send a compact structured summary instead of
        # full raw PDF text whenever possible. Falls back to raw text if the
        # summary is too sparse or the engine is unavailable (backward compatible).
        structured = None
        if relevance_engine is not None:
            try:
                structured = relevance_engine.build_structured_summary(
                    extracted_text, company_name, symbol, announcement_type, event_type
                )
            except Exception as exc:
                logger.warning(f"AI Generation: structured summary failed (using raw): {exc}")

        if structured:
            ai_input = self._limit_input(structured)
            logger.info(
                f"AI Generation: using structured summary "
                f"({len(ai_input)} chars vs {raw_chars} raw)"
            )
            logger.info(f"AI input optimized successfully [PDF#{pdf_id}]")
            result = self._call_api(ai_input, company_name, symbol, announcement_type, is_structured=True)
            # If the compact summary yielded an empty/invalid article (and it is
            # not a transient API issue), retry once on the (capped) raw text
            # before giving up — recovers PDFs the summary stripped too hard.
            if result.success or result.transient_error:
                return result
            logger.warning(
                f"AI Generation: structured path failed ({result.error}); "
                f"retrying on capped raw text"
            )

        # Fallback / failsafe: structured summary unavailable or failed. Use the
        # cleaned raw text, hard-capped so it can never overflow the model.
        text_to_use = self._failsafe_input(extracted_text)
        logger.info(
            f"AI Generation: using capped raw text "
            f"({len(text_to_use)} chars vs {raw_chars} raw) [PDF#{pdf_id}]"
        )
        return self._call_api(text_to_use, company_name, symbol, announcement_type)

    # ── AI input optimization helpers (size only; runtime-configurable) ──

    @staticmethod
    def _cfg_int(key: str, default: int) -> int:
        if settings_service:
            try:
                return settings_service.get_int(key, default)
            except Exception:
                return default
        return default

    @staticmethod
    def _cfg_str(key: str, default: str = "") -> str:
        if settings_service:
            try:
                v = settings_service.get(key, default)
                return str(v) if v is not None else default
            except Exception:
                return default
        return default

    @classmethod
    def _long_chars(cls) -> int:
        return cls._cfg_int("ai_long_chars", 4000)

    @classmethod
    def _long_words(cls) -> int:
        return cls._cfg_int("ai_long_words", 700)

    @classmethod
    def _limit_input(cls, text: str) -> str:
        """Hard-cap text to the AI input budget (default 2000 chars / 350 words),
        truncating on a word boundary."""
        max_chars = cls._cfg_int("ai_max_input_chars", 2000)
        max_words = cls._cfg_int("ai_max_input_words", 350)
        s = (text or "").strip()
        words = s.split()
        if len(words) > max_words:
            s = " ".join(words[:max_words])
        if len(s) > max_chars:
            s = s[:max_chars].rsplit(" ", 1)[0].strip()
        return s

    @classmethod
    def _failsafe_input(cls, text: str) -> str:
        """Step-5 failsafe: cleaned first N chars (default 1500), then hard-cap."""
        failsafe_chars = cls._cfg_int("ai_failsafe_chars", 1500)
        cleaned = re.sub(r"\s+", " ", text or "").strip()
        return cls._limit_input(cleaned[:failsafe_chars])

    @classmethod
    def _get_active_model_and_tokens(cls) -> tuple[str, int]:
        """Resolve active AI model and max_tokens for generation."""
        try:
            prov = cls._cfg_str("ai_provider", "").strip().lower()
            if not prov:
                try:
                    from app.ai.provider import get_active_provider
                    prov = get_active_provider()
                except Exception:
                    prov = "groq"

            if prov in ("gemini", "google"):
                model = cls._cfg_str("gemini_model", "") or getattr(settings, "gemini_model", "gemini-3.8-flash")
                max_tokens = cls._cfg_int("gemini_max_tokens", getattr(settings, "gemini_max_tokens", 2048))
            elif prov in ("openai", "chatgpt", "gpt"):
                model = cls._cfg_str("openai_model", "") or getattr(settings, "openai_model", "gpt-4o-mini")
                max_tokens = cls._cfg_int("openai_max_tokens", getattr(settings, "openai_max_tokens", 2000))
            else:
                model = (
                    cls._cfg_str("groq_model", "")
                    or cls._cfg_str("grok_model", "")
                    or getattr(settings, "groq_model", None)
                    or getattr(settings, "grok_model", None)
                    or "qwen/qwen3.8-27b"
                )
                max_tokens = cls._cfg_int(
                    "groq_max_tokens",
                    cls._cfg_int("grok_max_tokens", getattr(settings, "groq_max_tokens", getattr(settings, "grok_max_tokens", 2000)))
                )
            return model, max_tokens
        except Exception:
            return getattr(settings, "groq_model", getattr(settings, "grok_model", "qwen/qwen3.8-27b")), 2000

    def _call_api(self, text: str, company_name: str, symbol: str,
                  announcement_type: str, is_structured: bool = False) -> ArticleResult:
        start_ms = int(time.time() * 1000)
        try:
            client = _get_client()
            model, max_tokens = self._get_active_model_and_tokens()
            from app.ai.provider import token_limit_kwargs, temperature_kwargs
            response = client.chat.completions.create(
                model=model,
                **token_limit_kwargs(model, max_tokens, client=client),
                **temperature_kwargs(model, 0.3, client=client), # Lower temperature for factual accuracy
                messages=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": _build_user_prompt(text, company_name, symbol, announcement_type, is_structured)},
                ],
                response_format={"type": "json_object"},
                timeout=45, # Production-safe timeout
            )
            elapsed_ms = int(time.time() * 1000) - start_ms
            raw_content = response.choices[0].message.content or "{}"
            tokens_used = response.usage.total_tokens if response.usage else 0
            
            logger.info(f"AI Generation successful in {elapsed_ms}ms (tokens={tokens_used}, model={model})")
            return self._parse_response(raw_content, tokens_used, elapsed_ms, model, company_name=company_name, symbol=symbol, source_text=text)
            
        except OpenAIError as exc:
            err_str = str(exc).lower()
            try:
                from app.ai.provider import sanitize_error
                sanitized_err = sanitize_error(exc)
            except Exception:
                sanitized_err = str(exc)
            logger.error(f"AI API error: {sanitized_err}")
            # Smarter transient classification
            is_transient = any(msg in err_str for msg in [
                "timeout", "connection", "rate_limit", "500", "502", "503", "504", "overloaded"
            ])
            return ArticleResult(success=False, error=sanitized_err, transient_error=is_transient)
        except Exception as exc:
            try:
                from app.ai.provider import sanitize_error
                sanitized_err = sanitize_error(exc)
            except Exception:
                sanitized_err = str(exc)
            logger.error(f"Unexpected AI generation error: {sanitized_err}", exc_info=True)
            return ArticleResult(success=False, error=sanitized_err, transient_error=True)

    # ── SEO metadata (separate, later-stage AI call) ───────────────────────
    #
    # Runs AFTER the final market-impact scoring gate and the article
    # duplicate check (see news_service.py), so SEO tokens are never spent on
    # an article that ends up skipped or deduplicated. Deliberately a small,
    # separate call rather than bundled into the main generation prompt.

    def generate_seo_metadata(
        self, article_title: str, article_summary: str, article_body: str,
        company_name: str = "", symbol: str = "",
    ) -> SeoResult:
        start_ms = int(time.time() * 1000)
        try:
            client = _get_client()
            model, _ = self._get_active_model_and_tokens()
            user_prompt = (
                f"Company: {company_name or 'Unknown'}\n"
                f"NSE Symbol: {symbol or 'Unknown'}\n\n"
                f"Article Title: {article_title}\n\n"
                f"Article Summary: {article_summary}\n\n"
                f"Article Body:\n{article_body}\n\n"
                "Generate SEO metadata for this article as instructed."
            )
            from app.ai.provider import token_limit_kwargs, temperature_kwargs
            response = client.chat.completions.create(
                model=model,
                **token_limit_kwargs(model, 300, client=client),
                **temperature_kwargs(model, 0.3, client=client),
                messages=[
                    {"role": "system", "content": _SEO_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={"type": "json_object"},
                timeout=25,
            )
            elapsed_ms = int(time.time() * 1000) - start_ms
            raw_content = response.choices[0].message.content or "{}"
            tokens_used = response.usage.total_tokens if response.usage else 0
            data = json.loads(raw_content)
            return SeoResult(
                seo_title=self._clean_text(data.get("seo_title", ""), single_line=True),
                seo_description=self._clean_text(data.get("seo_description", ""), single_line=True),
                seo_keywords=self._clean_text(data.get("seo_keywords", ""), single_line=True),
                tokens_used=tokens_used,
                generation_time_ms=elapsed_ms,
                model_used=model,
                success=True,
            )
        except Exception as exc:
            try:
                from app.ai.provider import sanitize_error
                sanitized_err = sanitize_error(exc)
            except Exception:
                sanitized_err = str(exc)
            logger.warning(f"SEO metadata generation failed: {sanitized_err}")
            return SeoResult(success=False, error=sanitized_err)

    # Matches any HTML/XML tag.
    _TAG_RE = re.compile(r"<[^>]+>")

    @classmethod
    def _clean_text(cls, s: str, single_line: bool = False) -> str:
        """Strip all HTML/markdown markup so content is clean plain text."""
        if not s:
            return ""
        s = cls._TAG_RE.sub("", s)                       # remove HTML tags
        s = html.unescape(s)                             # decode all entities (incl. &#8377; ₹)
        s = re.sub(r"\*\*(.*?)\*\*", r"\1", s)           # **bold** -> bold
        s = re.sub(r"__(.*?)__", r"\1", s)               # __bold__ -> bold
        s = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", s)      # markdown headings
        s = re.sub(r"(?m)^\s*[\-\*•]\s+", "", s)    # leading bullets
        s = re.sub(r"[ \t]+\n", "\n", s)                 # trailing spaces
        if single_line:
            s = re.sub(r"\s+", " ", s)
        else:
            s = re.sub(r"\n{3,}", "\n\n", s)             # collapse blank runs
        return s.strip()

    @classmethod
    def _validate_article(cls, result: ArticleResult, company_name: str = "", symbol: str = "") -> Optional[str]:
        """
        Production-safe application-level validation.
        Returns an error string if validation fails, or None if valid.
        """
        # 1. Title validation: exists, non-empty, <= 100 characters
        if not result.article_title or not result.article_title.strip():
            return "Article title is missing or empty"
        if len(result.article_title) > 100:
            return f"Article title exceeds 100 characters ({len(result.article_title)} chars)"

        # 2. Summary validation: exists, non-empty, 50-60 words
        if not result.article_summary or not result.article_summary.strip():
            return "Article summary is missing or empty"
        summary_words = len(result.article_summary.split())
        if summary_words < 50:
            return f"Article summary too short ({summary_words} words, 50-60 target)"
        if summary_words > 60:
            return f"Article summary too long ({summary_words} words, 50-60 target)"

        # 3. Body validation: exists, non-empty, >= 250 words
        if not result.article_body or not result.article_body.strip():
            return "Article body is missing or empty"
        body_words = len(result.article_body.split())
        if body_words < 250:
            return f"Article body too short ({body_words} words, minimum 250 required)"

        # 4. Source consistency check (lightweight anti-hallucination)
        c_name = (company_name or "").strip().lower()
        sym = (symbol or "").strip().lower()
        if c_name or sym:
            combined = f"{result.article_title} {result.article_summary} {result.article_body}".lower()
            matched = False
            if sym and sym in combined:
                matched = True
            elif c_name:
                if c_name in combined:
                    matched = True
                else:
                    # Clean suffixes like Limited, Ltd, Pvt, Private, Corporation
                    clean_cname = re.sub(r"\b(limited|ltd|pvt|private|corporation|corp|inc|co)\b\.?", "", c_name).strip()
                    if clean_cname and (clean_cname in combined or any(word in combined for word in clean_cname.split() if len(word) >= 4)):
                        matched = True
            if not matched:
                return f"Source consistency failed: neither company '{company_name}' nor symbol '{symbol}' appears in article"

        return None

    @classmethod
    def _check_if_only_length_invalid(cls, result: ArticleResult, company_name: str, symbol: str) -> dict:
        """
        Checks if the article is invalid *only* due to title/summary length issues.
        Returns a dict indicating what needs repair.
        """
        # If any of the main fields are missing/empty, it's not a simple length issue.
        if not result.article_title or not result.article_title.strip():
            return {"needs_repair": False}
        if not result.article_summary or not result.article_summary.strip():
            return {"needs_repair": False}
        if not result.article_body or not result.article_body.strip():
            return {"needs_repair": False}

        # If body is too short, we cannot repair it via field repair.
        body_words = len(result.article_body.split())
        if body_words < 250:
            return {"needs_repair": False}

        # Check source consistency
        c_name = (company_name or "").strip().lower()
        sym = (symbol or "").strip().lower()
        if c_name or sym:
            combined = f"{result.article_title} {result.article_summary} {result.article_body}".lower()
            matched = False
            if sym and sym in combined:
                matched = True
            elif c_name:
                if c_name in combined:
                    matched = True
                else:
                    clean_cname = re.sub(r"\b(limited|ltd|pvt|private|corporation|corp|inc|co)\b\.?", "", c_name).strip()
                    if clean_cname and (clean_cname in combined or any(word in combined for word in clean_cname.split() if len(word) >= 4)):
                        matched = True
            if not matched:
                return {"needs_repair": False}

        # Now check if there are actual length violations in title or summary
        title_too_long = len(result.article_title) > 100
        summary_words = len(result.article_summary.split())
        summary_too_short = summary_words < 50
        summary_too_long = summary_words > 60

        if title_too_long or summary_too_short or summary_too_long:
            return {
                "needs_repair": True,
                "title_too_long": title_too_long,
                "summary_too_short": summary_too_short,
                "summary_too_long": summary_too_long
            }

        return {"needs_repair": False}

    @classmethod
    def _call_repair_title(cls, current_title: str, body: str, source_text: str) -> tuple[str, int, int]:
        start_ms = int(time.time() * 1000)
        system_prompt = (
            "You are a professional financial news editor covering Indian stock markets (NSE/BSE).\n"
            "Your task is to shorten the given article title to be between 50 and 100 characters (including spaces).\n"
            "Strictly follow these rules:\n"
            "1. The final title MUST be 100 characters or less (aim for 50 to 100 characters).\n"
            "2. Preserve the core meaning, company name, and key factual information from the original title.\n"
            "3. Do not invent any new facts or use clickbait/sensationalism.\n"
            "4. Return ONLY a valid JSON object with a single field: \"article_title\".\n"
            "Example output format:\n"
            "{\n"
            "  \"article_title\": \"Shortened title here\"\n"
            "}"
        )
        user_content = (
            f"Original Title (exceeds 100 characters):\n{current_title}\n\n"
            f"Article Body (for context):\n{body}\n\n"
            "Please shorten the title to be 100 characters or less, and return it in JSON format."
        )

        from app.ai.provider import token_limit_kwargs, temperature_kwargs
        client = _get_client()
        model, max_tokens = cls._get_active_model_and_tokens()
        response = client.chat.completions.create(
            model=model,
            **token_limit_kwargs(model, max_tokens, client=client),
            **temperature_kwargs(model, 0.2, client=client),
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            response_format={"type": "json_object"},
            timeout=25,
        )
        elapsed_ms = int(time.time() * 1000) - start_ms
        raw_content = response.choices[0].message.content or "{}"
        tokens_used = response.usage.total_tokens if response.usage else 0
        data = json.loads(raw_content)
        title = data.get("article_title", "").strip()
        cleaned_title = cls._clean_text(title, single_line=True)
        return cleaned_title, tokens_used, elapsed_ms

    @classmethod
    def _call_repair_summary(cls, current_summary: str, body: str, source_text: str, mode: str) -> tuple[str, int, int]:
        start_ms = int(time.time() * 1000)
        system_prompt = (
            "You are a professional financial news editor covering Indian stock markets (NSE/BSE).\n"
            "Your task is to rewrite the given article summary to be exactly 50 to 60 words (count every word carefully).\n"
            "Strictly follow these rules:\n"
            "1. The final summary MUST be between 50 and 60 words (inclusive).\n"
            "2. The first 160 characters of the summary must contain the complete core gist of the news and be independently understandable.\n"
            "3. Keep it factual and based only on the provided article body/source content.\n"
            "4. Do not invent any new facts or use clickbait.\n"
            "5. Return ONLY a valid JSON object with a single field: \"article_summary\".\n"
            "Example output format:\n"
            "{\n"
            "  \"article_summary\": \"Your 50-60 word summary here\"\n"
            "}"
        )
        if mode == "expand":
            instruction = "Expand and rewrite the summary to be between 50 and 60 words. Add more specific factual details from the article body if needed."
        else:
            instruction = "Shorten and rewrite the summary to be between 50 and 60 words. Remove redundant phrasing while keeping the core facts."

        user_content = (
            f"Original Summary:\n{current_summary}\n\n"
            f"Article Body:\n{body}\n\n"
            f"Instruction: {instruction}\n\n"
            "Please return the rewritten summary in JSON format."
        )

        from app.ai.provider import token_limit_kwargs, temperature_kwargs
        client = _get_client()
        model, max_tokens = cls._get_active_model_and_tokens()
        response = client.chat.completions.create(
            model=model,
            **token_limit_kwargs(model, max_tokens, client=client),
            **temperature_kwargs(model, 0.2, client=client),
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            response_format={"type": "json_object"},
            timeout=25,
        )
        elapsed_ms = int(time.time() * 1000) - start_ms
        raw_content = response.choices[0].message.content or "{}"
        tokens_used = response.usage.total_tokens if response.usage else 0
        data = json.loads(raw_content)
        summary = data.get("article_summary", "").strip()
        cleaned_summary = cls._clean_text(summary, single_line=True)
        return cleaned_summary, tokens_used, elapsed_ms

    @classmethod
    def _parse_response(cls, raw: str, tokens_used: int, elapsed_ms: int, model: str,
                        company_name: str = "", symbol: str = "", source_text: str = "") -> ArticleResult:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            return ArticleResult(success=False, error=f"JSON parse error: {exc}", transient_error=True)

        result = ArticleResult(
            article_title=cls._clean_text(data.get("article_title", ""), single_line=True),
            article_summary=cls._clean_text(data.get("article_summary", ""), single_line=True),
            article_body=cls._clean_text(data.get("article_body", "")),
            seo_title=cls._clean_text(data.get("seo_title", ""), single_line=True),
            seo_description=cls._clean_text(data.get("seo_description", ""), single_line=True),
            seo_keywords=cls._clean_text(data.get("seo_keywords", ""), single_line=True),
            suggested_category=(data.get("suggested_category", "Other") or "Other").strip(),
            tokens_used=tokens_used,
            generation_time_ms=elapsed_ms,
            model_used=model,
            success=True,
        )

        repair_info = cls._check_if_only_length_invalid(result, company_name, symbol)
        if repair_info.get("needs_repair"):
            repair_failed = False

            # 1. Repair title
            if repair_info.get("title_too_long") and not repair_failed:
                logger.info("AI validation failed: title too long -> repairing title")
                try:
                    repaired_title, tokens, elapsed = cls._call_repair_title(
                        result.article_title, result.article_body, source_text
                    )
                    if repaired_title:
                        result.article_title = repaired_title
                        result.tokens_used += tokens
                        result.generation_time_ms += elapsed
                    else:
                        logger.warning("AI title repair returned empty result")
                        repair_failed = True
                except Exception as exc:
                    logger.error(f"AI title repair failed with exception: {exc}")
                    repair_failed = True

            # 2. Repair summary (short/long)
            if not repair_failed:
                if repair_info.get("summary_too_short"):
                    logger.info("AI validation failed: summary too short -> repairing summary")
                    try:
                        repaired_summary, tokens, elapsed = cls._call_repair_summary(
                            result.article_summary, result.article_body, source_text, mode="expand"
                        )
                        if repaired_summary:
                            result.article_summary = repaired_summary
                            result.tokens_used += tokens
                            result.generation_time_ms += elapsed
                        else:
                            logger.warning("AI summary repair returned empty result")
                            repair_failed = True
                    except Exception as exc:
                        logger.error(f"AI summary repair failed with exception: {exc}")
                        repair_failed = True
                elif repair_info.get("summary_too_long"):
                    logger.info("AI validation failed: summary too long -> repairing summary")
                    try:
                        repaired_summary, tokens, elapsed = cls._call_repair_summary(
                            result.article_summary, result.article_body, source_text, mode="shorten"
                        )
                        if repaired_summary:
                            result.article_summary = repaired_summary
                            result.tokens_used += tokens
                            result.generation_time_ms += elapsed
                        else:
                            logger.warning("AI summary repair returned empty result")
                            repair_failed = True
                    except Exception as exc:
                        logger.error(f"AI summary repair failed with exception: {exc}")
                        repair_failed = True

            validation_error = cls._validate_article(result, company_name=company_name, symbol=symbol)
            if not repair_failed and validation_error is None:
                logger.info("AI field repair successful")
                result.success = True
                result.error = ""
                result.transient_error = False
                return result
            else:
                logger.warning("AI field repair failed -> existing retry mechanism")
                return ArticleResult(
                    article_title=result.article_title,
                    article_summary=result.article_summary,
                    article_body=result.article_body,
                    seo_title=result.seo_title,
                    seo_description=result.seo_description,
                    seo_keywords=result.seo_keywords,
                    suggested_category=result.suggested_category,
                    tokens_used=result.tokens_used,
                    generation_time_ms=result.generation_time_ms,
                    model_used=model,
                    success=False,
                    error=f"Validation failed after repair: {validation_error}" if validation_error else "Repair failed",
                    transient_error=True,
                )

        validation_error = cls._validate_article(result, company_name=company_name, symbol=symbol)
        if validation_error:
            logger.warning(f"AI Generation validation failed: {validation_error}")
            return ArticleResult(
                article_title=result.article_title,
                article_summary=result.article_summary,
                article_body=result.article_body,
                seo_title=result.seo_title,
                seo_description=result.seo_description,
                seo_keywords=result.seo_keywords,
                suggested_category=result.suggested_category,
                tokens_used=tokens_used,
                generation_time_ms=elapsed_ms,
                model_used=model,
                success=False,
                error=f"Validation failed: {validation_error}",
                transient_error=True,
            )

        return result

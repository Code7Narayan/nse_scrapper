"""
app/ai/provider.py
==================
Multi-provider AI abstraction supporting Groq, Google Gemini, and OpenAI (ChatGPT).
Resolves endpoints, credentials, models, and request parameters with full backward compatibility.
"""

import os
import re
from typing import Optional, Tuple

try:
    from openai import OpenAI
    _OPENAI_AVAILABLE = True
except ImportError:
    OpenAI = None  # type: ignore
    _OPENAI_AVAILABLE = False

from app.utils.logger import get_logger
from app.utils.security import mask_credential

logger = get_logger(__name__)

PROVIDER_GROQ = "groq"
PROVIDER_GEMINI = "gemini"
PROVIDER_OPENAI = "openai"
SUPPORTED_PROVIDERS = (PROVIDER_GROQ, PROVIDER_GEMINI, PROVIDER_OPENAI)

# Standard endpoints
DEFAULT_GROQ_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"

# Standard default models
DEFAULT_GROQ_MODEL = "qwen/qwen3.8-27b"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"


def _get_settings():
    try:
        from app.config.settings import get_settings
        return get_settings()
    except Exception:
        return None


def _get_settings_service():
    try:
        from app.services.settings_service import settings_service
        return settings_service
    except Exception:
        return None


def normalize_provider(name: Optional[str]) -> str:
    """Normalize provider name to 'groq', 'gemini', or 'openai'."""
    p = (name or "").strip().lower()
    if p in ("gemini", "google", "google-gemini", "google_gemini"):
        return PROVIDER_GEMINI
    if p in ("openai", "chatgpt", "gpt", "open-ai", "open_ai"):
        return PROVIDER_OPENAI
    return PROVIDER_GROQ


def get_active_provider() -> str:
    """Get the currently configured AI provider ('groq', 'gemini', or 'openai')."""
    ss = _get_settings_service()
    if ss:
        val = ss.get("ai_provider")
        if val:
            return normalize_provider(str(val))
    settings = _get_settings()
    if settings and getattr(settings, "ai_provider", None):
        return normalize_provider(settings.ai_provider)
    return PROVIDER_GROQ


def get_provider_api_key(provider: Optional[str] = None) -> str:
    """Resolve API key for the requested or active provider."""
    prov = normalize_provider(provider or get_active_provider())
    ss = _get_settings_service()
    settings = _get_settings()

    if prov == PROVIDER_GEMINI:
        if ss:
            key = ss.get("gemini_api_key_override")
            if key and str(key).strip():
                return str(key).strip()
        if settings and getattr(settings, "gemini_api_key", None):
            return str(settings.gemini_api_key).strip()
        env_key = os.getenv("GEMINI_API_KEY", "")
        if env_key:
            return env_key.strip()
        return ""

    if prov == PROVIDER_OPENAI:
        if ss:
            key = ss.get("openai_api_key_override")
            if key and str(key).strip():
                return str(key).strip()
        if settings and getattr(settings, "openai_api_key", None):
            return str(settings.openai_api_key).strip()
        env_key = os.getenv("OPENAI_API_KEY", "")
        if env_key:
            return env_key.strip()
        return ""

    # Groq provider (with backward-compatible Grok fallbacks)
    if ss:
        for k in ("groq_api_key_override", "grok_api_key_override"):
            key = ss.get(k)
            if key and str(key).strip():
                return str(key).strip()

    if settings:
        for attr in ("groq_api_key", "grok_api_key"):
            key = getattr(settings, attr, None)
            if key and str(key).strip():
                return str(key).strip()

    for env_var in ("GROQ_API_KEY", "GROK_API_KEY"):
        env_key = os.getenv(env_var, "")
        if env_key:
            return env_key.strip()
    return ""


def get_provider_base_url(provider: Optional[str] = None) -> str:
    """Resolve endpoint base URL for the requested or active provider."""
    prov = normalize_provider(provider or get_active_provider())
    ss = _get_settings_service()
    settings = _get_settings()

    if prov == PROVIDER_GEMINI:
        if ss:
            url = ss.get("gemini_base_url")
            if url and str(url).strip():
                return str(url).strip()
        if settings and getattr(settings, "gemini_base_url", None):
            return str(settings.gemini_base_url).strip()
        return DEFAULT_GEMINI_BASE_URL

    if prov == PROVIDER_OPENAI:
        if ss:
            url = ss.get("openai_base_url")
            if url and str(url).strip():
                return str(url).strip()
        if settings and getattr(settings, "openai_base_url", None):
            return str(settings.openai_base_url).strip()
        return DEFAULT_OPENAI_BASE_URL

    if ss:
        for k in ("groq_base_url", "grok_base_url"):
            url = ss.get(k)
            if url and str(url).strip():
                return str(url).strip()
    if settings:
        for attr in ("groq_base_url", "grok_base_url"):
            url = getattr(settings, attr, None)
            if url and str(url).strip():
                return str(url).strip()
    return DEFAULT_GROQ_BASE_URL


def get_provider_model(provider: Optional[str] = None, for_market_impact: bool = False) -> str:
    """Resolve model name for the requested or active provider."""
    prov = normalize_provider(provider or get_active_provider())
    ss = _get_settings_service()
    settings = _get_settings()

    if for_market_impact and ss:
        impact_model = ss.get("market_impact_model")
        if impact_model and str(impact_model).strip():
            return str(impact_model).strip()

    if prov == PROVIDER_GEMINI:
        if ss:
            m = ss.get("gemini_model")
            if m and str(m).strip():
                return str(m).strip()
        if settings and getattr(settings, "gemini_model", None):
            return str(settings.gemini_model).strip()
        return DEFAULT_GEMINI_MODEL

    if prov == PROVIDER_OPENAI:
        if ss:
            m = ss.get("openai_model")
            if m and str(m).strip():
                return str(m).strip()
        if settings and getattr(settings, "openai_model", None):
            return str(settings.openai_model).strip()
        return DEFAULT_OPENAI_MODEL

    if ss:
        for k in ("groq_model", "grok_model"):
            m = ss.get(k)
            if m and str(m).strip():
                return str(m).strip()
    if settings:
        for attr in ("groq_model", "grok_model"):
            m = getattr(settings, attr, None)
            if m and str(m).strip():
                return str(m).strip()
    return DEFAULT_GROQ_MODEL


def build_ai_client(provider: Optional[str] = None) -> Optional[OpenAI]:
    """Build an OpenAI-compatible client for the specified (or active) provider."""
    if not _OPENAI_AVAILABLE:
        logger.error("AI Provider: openai package is not installed/available")
        return None

    prov = normalize_provider(provider or get_active_provider())
    api_key = get_provider_api_key(prov)
    base_url = get_provider_base_url(prov)

    if not api_key:
        logger.warning(f"AI Provider ({prov}): No API key configured")
        return None

    try:
        client = OpenAI(api_key=api_key, base_url=base_url)
        # Store metadata on client for caching/identity checks
        client._provider_name = prov
        client._api_key = api_key
        client._custom_base_url = base_url
        return client
    except Exception as exc:
        logger.error(f"AI Provider ({prov}): Failed to build client: {sanitize_error(exc)}")
        return None


def sanitize_error(exc: Exception) -> str:
    """Format exception message without leaking any API keys."""
    raw = str(exc)
    # Redact common key patterns: gsk_..., AIza...
    cleaned = re.sub(r"gsk_[a-zA-Z0-9_-]+", "gsk_••••••••", raw)
    cleaned = re.sub(r"AIza[a-zA-Z0-9_-]+", "AIza••••••••", cleaned)
    cleaned = re.sub(r"sk-[a-zA-Z0-9_-]{10,}", "sk-••••••••", cleaned)
    # Redact Authorization header if present
    cleaned = re.sub(r"(Bearer\s+)[a-zA-Z0-9_\-\.]+", r"\1••••••••", cleaned, flags=re.IGNORECASE)
    return cleaned


def token_limit_kwargs(
    model: str,
    max_tokens: int,
    provider: Optional[str] = None,
    client: object = None,
) -> dict:
    """Return `max_completion_tokens` for OpenAI / reasoning models, else `max_tokens`.

    Newer OpenAI models (e.g. gpt-5*, o1*, o3*, o4*) reject `max_tokens` with
    400 unsupported_parameter and require `max_completion_tokens`.
    Falls back to `extra_body` if an older `openai` SDK (<1.45) is installed.
    """
    raw_prov = provider or (getattr(client, "_provider_name", None) if client is not None else None)
    prov = normalize_provider(raw_prov) if raw_prov else ""
    m = (model or "").strip().lower()
    if prov == PROVIDER_OPENAI or re.match(r"^(gpt-5|gpt-6|o1|o3|o4)\b", m):
        try:
            import inspect
            from openai.resources.chat.completions import Completions
            if "max_completion_tokens" in inspect.signature(Completions.create).parameters:
                return {"max_completion_tokens": max_tokens}
        except Exception:
            pass
        return {"extra_body": {"max_completion_tokens": max_tokens}}
    return {"max_tokens": max_tokens}


def temperature_kwargs(
    model: str,
    temperature: float,
    provider: Optional[str] = None,
    client: object = None,
) -> dict:
    """Omit `temperature` for OpenAI / reasoning models that only allow default (1)."""
    raw_prov = provider or (getattr(client, "_provider_name", None) if client is not None else None)
    prov = normalize_provider(raw_prov) if raw_prov else ""
    m = (model or "").strip().lower()
    if prov == PROVIDER_OPENAI or re.match(r"^(gpt-5|gpt-6|o1|o3|o4)\b", m):
        return {}
    return {"temperature": temperature}

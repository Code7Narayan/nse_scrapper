"""
app/services/settings_service.py
==================================
UPGRADE 5 & 8: Dynamic settings manager.

All scheduler timing and AI configuration is stored in the
`scraper_settings` table and can be updated at runtime
without a server restart.
"""

import time
from typing import Any, Optional

from app.database import ScraperSettings, get_db_session
from app.utils.logger import get_logger
from app.utils.security import (
    decrypt_credential,
    encrypt_credential,
    is_sensitive_key,
    mask_credential,
)

logger = get_logger(__name__)

_CACHE: dict[str, str] = {}
_CACHE_ENCRYPTED: dict[str, bool] = {}
_CACHE_DIRTY = True
_CACHE_LOADED_AT = 0.0
_CACHE_TTL_SEC = 30.0


class SettingsService:
    """Read/write scraper settings from DB with in-memory cache and security."""

    def get(self, key: str, default: Any = None) -> Any:
        """Get a setting value, falling back to default and decrypting if encrypted."""
        self._load_cache()
        val = _CACHE.get(key)
        # Fallback between Groq and Grok aliases for backward compatibility
        if val is None or val == "":
            if key == "groq_api_key_override":
                val = _CACHE.get("grok_api_key_override")
            elif key == "grok_api_key_override":
                val = _CACHE.get("groq_api_key_override")
            elif key == "groq_model":
                val = _CACHE.get("grok_model")
            elif key == "grok_model":
                val = _CACHE.get("groq_model")

        if val is None:
            return default

        # Decrypt if key is sensitive or marked encrypted
        if is_sensitive_key(key) or _CACHE_ENCRYPTED.get(key):
            try:
                return decrypt_credential(val)
            except Exception as exc:
                logger.warning(f"Failed to decrypt setting {key}: {exc}")
                return val
        return val

    def get_bool(self, key: str, default: bool = False) -> bool:
        val = self.get(key, str(default))
        return str(val).lower() in ("true", "1", "yes", "on")

    def get_int(self, key: str, default: int = 0) -> int:
        try:
            return int(self.get(key, default))
        except (ValueError, TypeError):
            return default

    def get_float(self, key: str, default: float = 0.0) -> float:
        try:
            return float(self.get(key, default))
        except (ValueError, TypeError):
            return default

    def set(self, key: str, value: str, description: Optional[str] = None, updated_by: Optional[int] = None) -> bool:
        """Update or insert a setting. Automatically encrypts sensitive keys and invalidates cache."""
        global _CACHE_DIRTY
        try:
            val_str = str(value)
            is_sens = is_sensitive_key(key)
            stored_value = encrypt_credential(val_str) if is_sens else val_str
            with get_db_session() as session:
                existing = session.query(ScraperSettings).filter_by(key=key).first()
                if existing:
                    existing.value = stored_value
                    if is_sens:
                        existing.is_encrypted = True
                    if description:
                        existing.description = description
                    if updated_by:
                        existing.updated_by = updated_by
                else:
                    session.add(ScraperSettings(
                        key=key,
                        value=stored_value,
                        description=description or "",
                        is_encrypted=is_sens,
                        updated_by=updated_by,
                    ))
            _CACHE_DIRTY = True
            log_val = mask_credential(val_str) if is_sens else val_str
            logger.info(f"Setting updated: {key}={log_val}")
            return True
        except Exception as exc:
            logger.error(f"Failed to set {key}: {exc}")
            return False

    def set_bulk(self, updates: dict[str, str], updated_by: Optional[int] = None) -> bool:
        """Update multiple settings atomically, encrypting sensitive keys."""
        global _CACHE_DIRTY
        try:
            with get_db_session() as session:
                for key, value in updates.items():
                    val_str = str(value)
                    is_sens = is_sensitive_key(key)
                    stored_value = encrypt_credential(val_str) if is_sens else val_str
                    existing = session.query(ScraperSettings).filter_by(key=key).first()
                    if existing:
                        existing.value = stored_value
                        if is_sens:
                            existing.is_encrypted = True
                        if updated_by:
                            existing.updated_by = updated_by
                    else:
                        session.add(ScraperSettings(
                            key=key,
                            value=stored_value,
                            is_encrypted=is_sens,
                            updated_by=updated_by,
                        ))
            _CACHE_DIRTY = True
            return True
        except Exception as exc:
            logger.error(f"Bulk settings update failed: {exc}")
            return False

    def get_all(self) -> dict[str, dict]:
        """Return all settings as a dict with metadata, with credentials securely masked."""
        try:
            with get_db_session() as session:
                rows = session.query(ScraperSettings).order_by(ScraperSettings.key).all()
                res = {}
                for r in rows:
                    is_sens = is_sensitive_key(r.key) or bool(r.is_encrypted)
                    val = mask_credential(r.value) if is_sens else r.value
                    res[r.key] = {
                        "value": val,
                        "description": r.description,
                        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
                        "is_encrypted": bool(r.is_encrypted),
                        "is_set": bool(r.value and r.value.strip()),
                    }
                return res
        except Exception as exc:
            logger.error(f"Failed to load all settings: {exc}")
            return {}

    def invalidate_cache(self) -> None:
        global _CACHE_DIRTY, _CACHE_LOADED_AT
        _CACHE_DIRTY = True
        _CACHE_LOADED_AT = 0.0

    def _load_cache(self) -> None:
        global _CACHE, _CACHE_ENCRYPTED, _CACHE_DIRTY, _CACHE_LOADED_AT
        now = time.time()
        if not _CACHE_DIRTY and (now - _CACHE_LOADED_AT < _CACHE_TTL_SEC):
            return
        try:
            with get_db_session() as session:
                rows = session.query(ScraperSettings).all()
                _CACHE = {r.key: r.value for r in rows}
                _CACHE_ENCRYPTED = {r.key: bool(getattr(r, "is_encrypted", False)) for r in rows}
            _CACHE_DIRTY = False
            _CACHE_LOADED_AT = now
        except Exception as exc:
            logger.error(f"Failed to load settings cache: {exc}")


# Module-level singleton
settings_service = SettingsService()

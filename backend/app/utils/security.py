"""
app/utils/security.py
=====================
Cryptographic helpers for securely storing sensitive settings (such as API keys),
and credential masking utilities to ensure credentials are never leaked in logs
or administrative API responses.
"""

import base64
import hashlib
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

_FERNET_PREFIX = "enc:fernet:"


def _get_fernet_key(secret: Optional[str] = None) -> bytes:
    """Derive a URL-safe 32-byte key from app_secret_key using SHA-256."""
    if not secret:
        try:
            from app.config.settings import get_settings
            secret = get_settings().app_secret_key
        except Exception:
            secret = "nseflow-default-secret-fallback-key"
    return base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())


def encrypt_credential(plain_text: str, secret: Optional[str] = None) -> str:
    """Encrypt a plaintext credential string. Returns prefixed ciphertext."""
    if not plain_text:
        return ""
    # Idempotent: don't re-encrypt if already encrypted
    if plain_text.startswith(_FERNET_PREFIX):
        return plain_text
    try:
        fernet = Fernet(_get_fernet_key(secret))
        token = fernet.encrypt(plain_text.encode("utf-8")).decode("utf-8")
        return f"{_FERNET_PREFIX}{token}"
    except Exception:
        # Fallback to returning plain_text if encryption library fails
        return plain_text


def decrypt_credential(cipher_or_plain: str, secret: Optional[str] = None) -> str:
    """Decrypt a credential string if encrypted. Returns plaintext.

    Maintains 100% backward compatibility: if the value is unencrypted plaintext,
    it returns it directly without error.
    """
    if not cipher_or_plain:
        return ""
    if not cipher_or_plain.startswith(_FERNET_PREFIX):
        return cipher_or_plain
    token = cipher_or_plain[len(_FERNET_PREFIX):]
    try:
        fernet = Fernet(_get_fernet_key(secret))
        return fernet.decrypt(token.encode("utf-8")).decode("utf-8")
    except (InvalidToken, Exception):
        # If decryption fails, return as-is
        return cipher_or_plain


def mask_credential(val: Optional[str]) -> str:
    """Mask a credential string for safe display and logging.

    Example: 'gsk_DummyExampleKey1234567890ABCD' -> 'gsk_••••••••ABCD'
    """
    if not val:
        return ""
    plain = decrypt_credential(val)
    if not plain:
        return ""
    if len(plain) <= 8:
        return "••••••••"
    return f"{plain[:4]}••••••••{plain[-4:]}"


def is_sensitive_key(key: str) -> bool:
    """Check if a settings key represents a secret/credential."""
    k = (key or "").lower()
    return any(sub in k for sub in ("api_key", "_key", "secret", "password", "token"))

"""
app/utils/helpers.py — preserved from original with no changes.
"""

import hashlib
import json
import re
import unicodedata
from datetime import datetime
from typing import Any, Optional

from slugify import slugify


def sha256_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def make_slug(title: str, max_length: int = 200) -> str:
    base = slugify(title, max_length=max_length - 12, word_boundary=True)
    ts = datetime.utcnow().strftime("%Y%m%d%H%M")
    return f"{base}-{ts}"


def truncate(text: str, max_chars: int = 500) -> str:
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rsplit(" ", 1)[0] + "…"


def sanitise_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\u00a0", " ").replace("\x00", "")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def safe_json_loads(raw: Optional[str], default: Any = None) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return default


def safe_json_dumps(obj: Any) -> str:
    try:
        return json.dumps(obj, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return "{}"


def extract_domain(url: str) -> str:
    match = re.search(r"https?://([^/]+)", url)
    return match.group(1) if match else url


def strip_html(html: str) -> str:
    return re.sub(r"<[^>]+>", " ", html).strip()


def is_valid_url(url: str) -> bool:
    return bool(re.match(r"https?://[^\s]+", url, re.IGNORECASE))


def chunk_text(text: str, chunk_size: int = 3000, overlap: int = 200) -> list[str]:
    words = text.split()
    chunks: list[str] = []
    start = 0
    while start < len(words):
        end = min(start + chunk_size, len(words))
        chunk = " ".join(words[start:end])
        chunks.append(chunk)
        if end == len(words):
            break
        start = end - overlap
    return chunks

"""
app/downloader/pdf_downloader.py
=================================
Enhanced with UPGRADE 1 (duplicate detection) and UPGRADE 2 (retry engine).
Core download logic is preserved from the original.
"""

import hashlib
import time
from datetime import datetime
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.config import get_settings
from app.database import ScrapedPDF, get_db_session
from app.services.duplicate_engine import DuplicateEngine
from app.services.retry_engine import RetryEngine
from app.services.settings_service import settings_service
from app.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()

try:
    from curl_cffi import requests
    from curl_cffi.requests.errors import RequestsError
except Exception as exc:
    logger.warning(f"Downloader: curl_cffi not available: {exc}")
    requests = None
    RequestsError = Exception

_MAX_PDF_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB
_duplicate_engine = DuplicateEngine()
_retry_engine = RetryEngine()


class PDFDownloader:

    def __init__(self) -> None:
        self._storage = Path(settings.pdf_storage_path)
        self._storage.mkdir(parents=True, exist_ok=True)

    def process_pending(self) -> int:
        max_attempts = settings_service.get_int("max_download_attempts", settings.nse_retry_attempts)
        concurrency = settings_service.get_int("downloader_concurrency", 5)
        
        pending = self._get_pending(max_attempts)
        if not pending:
            logger.debug("No pending PDFs to download")
            return 0

        logger.info(f"Downloader: Starting concurrent download of {len(pending)} PDFs (concurrency={concurrency})")
        
        success_count = 0
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            results = list(executor.map(self._download, pending))
            success_count = sum(1 for r in results if r)

        logger.info(f"Downloader: {success_count}/{len(pending)} successful")
        return success_count

    @staticmethod
    def _get_pending(max_attempts: int = 3) -> list[ScrapedPDF]:
        try:
            with get_db_session() as session:
                return (
                    session.query(ScrapedPDF)
                    .filter(
                        ScrapedPDF.status.in_(["pending"]),
                        ScrapedPDF.download_attempts < max_attempts,
                    )
                    .order_by(ScrapedPDF.discovered_at.asc())
                    .limit(20)
                    .all()
                )
        except Exception as exc:
            logger.error(f"Failed to fetch pending PDFs: {exc}")
            return []

    def _download(self, record: ScrapedPDF) -> bool:
        # Use a fresh session for each thread to avoid race conditions/connection issues
        pdf_id = record.id
        url = record.pdf_url

        logger.info(f"[PDF {pdf_id}] Downloading: {url[:100]}")
        self._set_status(pdf_id, "downloading", attempt_increment=True)

        try:
            content = self._fetch_bytes(url)
        except Exception as exc:
            error_msg = str(exc)
            logger.error(f"[PDF {pdf_id}] Download failed: {error_msg}")
            self._set_status(pdf_id, "failed", error=error_msg)
            _retry_engine.schedule_retry(pdf_id, "download", error_msg, record.download_attempts + 1)
            return False

        if len(content) > _MAX_PDF_SIZE_BYTES:
            msg = f"PDF too large ({len(content)} bytes), skipping"
            logger.warning(f"[PDF {pdf_id}] {msg}")
            self._set_status(pdf_id, "skipped", error=msg)
            return False

        if not self._is_valid_pdf(content):
            msg = "File is not a valid PDF (missing %PDF header)"
            logger.warning(f"[PDF {pdf_id}] {msg}")
            self._set_status(pdf_id, "failed", error=msg)
            _retry_engine.schedule_retry(pdf_id, "download", msg, record.download_attempts + 1)
            return False

        # UPGRADE 1: Content hash duplicate check
        content_hash = _duplicate_engine.compute_content_hash(content)
        existing_id = _duplicate_engine.is_content_duplicate(content_hash)
        if existing_id:
            logger.info(f"[PDF {pdf_id}] Content duplicate of PDF {existing_id} – skipping")
            _duplicate_engine.log_duplicate(
                url, record.url_hash, "content_hash", existing_id, record.symbol
            )
            self._set_status(pdf_id, "duplicate")
            self._save_content_hash(pdf_id, content_hash)
            return False

        try:
            local_path = self._save(pdf_id, content)
        except OSError as exc:
            msg = f"Disk/IO error saving PDF: {exc}"
            logger.error(f"[PDF {pdf_id}] {msg}")
            self._set_status(pdf_id, "failed", error=msg)
            _retry_engine.schedule_retry(pdf_id, "download", msg, record.download_attempts + 1)
            return False
        except Exception as exc:
            msg = f"Failed to save PDF: {exc}"
            logger.error(f"[PDF {pdf_id}] {msg}")
            self._set_status(pdf_id, "failed", error=msg)
            _retry_engine.schedule_retry(pdf_id, "download", msg, record.download_attempts + 1)
            return False

        self._mark_downloaded(pdf_id, local_path, len(content), content_hash)
        _retry_engine.mark_retry_succeeded(pdf_id, "download")
        logger.info(f"[PDF {pdf_id}] Saved to {local_path}")
        return True

    @retry(
        retry=retry_if_exception_type(RequestsError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=3, max=20),
        reraise=True,
    )
    def _fetch_bytes(self, url: str) -> bytes:
        headers = {
            "User-Agent": settings.nse_user_agent,
            "Referer": settings.nse_base_url,
        }
        with requests.Session() as s:
            resp = s.get(url, headers=headers, impersonate="chrome", timeout=settings.nse_request_timeout, stream=True)
            resp.raise_for_status()
            chunks: list[bytes] = []
            for chunk in resp.iter_content(chunk_size=8192):
                if chunk:
                    chunks.append(chunk)
            return b"".join(chunks)

    @staticmethod
    def _is_valid_pdf(content: bytes) -> bool:
        return content[:4] == b"%PDF"

    def _save(self, pdf_id: int, content: bytes) -> str:
        content_hash = hashlib.md5(content).hexdigest()[:12]
        filename = f"nse_{pdf_id}_{content_hash}.pdf"
        dest = self._storage / filename
        tmp_dest = self._storage / f"{filename}.{int(time.time() * 1000)}.tmp"
        try:
            tmp_dest.write_bytes(content)
            tmp_dest.replace(dest)
            return str(dest.resolve())
        except Exception as exc:
            if tmp_dest.exists():
                try:
                    tmp_dest.unlink()
                except Exception:
                    pass
            logger.error(f"[PDF {pdf_id}] Failed to write PDF to disk: {exc}")
            raise

    @staticmethod
    def _set_status(pdf_id: int, status: str, error: str | None = None, attempt_increment: bool = False) -> None:
        try:
            with get_db_session() as session:
                record = session.get(ScrapedPDF, pdf_id)
                if record:
                    record.status = status
                    if error:
                        record.last_error = error
                    if attempt_increment:
                        record.download_attempts = (record.download_attempts or 0) + 1
        except Exception as exc:
            logger.error(f"Failed to update PDF status: {exc}")

    @staticmethod
    def _save_content_hash(pdf_id: int, content_hash: str) -> None:
        try:
            with get_db_session() as session:
                record = session.get(ScrapedPDF, pdf_id)
                if record:
                    record.content_hash = content_hash
        except Exception as exc:
            logger.error(f"Failed to save content hash for PDF #{pdf_id}: {exc}")

    @staticmethod
    def _mark_downloaded(pdf_id: int, local_path: str, size: int, content_hash: str) -> None:
        try:
            with get_db_session() as session:
                record = session.get(ScrapedPDF, pdf_id)
                if record:
                    record.status = "downloaded"
                    record.local_path = local_path
                    record.file_size_bytes = size
                    record.content_hash = content_hash
                    record.downloaded_at = datetime.utcnow()
        except Exception as exc:
            logger.error(f"Failed to mark PDF as downloaded: {exc}")

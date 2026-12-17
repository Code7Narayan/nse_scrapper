"""
app/services/retry_engine.py
==============================
UPGRADE 2: Strong retry and recovery engine.

Handles:
- Exponential backoff retry scheduling
- Per-stage retry counters
- Error classification
- Corrupted PDF detection
- Retry queue management
"""

import math
from datetime import datetime, timedelta
from typing import Optional

from app.database import RetryQueue, ScrapedPDF, ScraperLog, get_db_session
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Retry config per stage
RETRY_CONFIG = {
    "download": {"max": 5, "base_delay_min": 2, "max_delay_min": 60},
    "extract": {"max": 3, "base_delay_min": 1, "max_delay_min": 30},
    "ai_generate": {"max": 3, "base_delay_min": 5, "max_delay_min": 120},
    "db_insert": {"max": 5, "base_delay_min": 1, "max_delay_min": 15},
}

# Error categories
PERMANENT_ERRORS = [
    "missing %PDF header",
    "PDF too large",
    "No extractable text",
    "Extracted text too short",
]

TRANSIENT_ERRORS = [
    "timeout", "connection", "refused", "rate limit",
    "502", "503", "504", "temporarily",
]


def classify_error(error_message: str) -> str:
    """Classify error as 'permanent', 'transient', or 'unknown'."""
    msg = (error_message or "").lower()
    for pat in PERMANENT_ERRORS:
        if pat.lower() in msg:
            return "permanent"
    for pat in TRANSIENT_ERRORS:
        if pat in msg:
            return "transient"
    return "unknown"


def compute_next_retry(attempt: int, stage: str) -> datetime:
    """Compute next retry time using exponential backoff."""
    cfg = RETRY_CONFIG.get(stage, {"base_delay_min": 2, "max_delay_min": 60})
    delay_min = min(
        cfg["base_delay_min"] * (2 ** (attempt - 1)),
        cfg["max_delay_min"],
    )
    return datetime.utcnow() + timedelta(minutes=delay_min)


class RetryEngine:
    """Manages the retry lifecycle for failed pipeline stages."""

    def schedule_retry(
        self,
        pdf_id: int,
        stage: str,
        error_message: str,
        current_attempt: int = 1,
    ) -> bool:
        """
        Schedule a retry for a failed PDF at a given stage.
        Returns False if max retries exhausted (permanent failure).
        """
        error_type = classify_error(error_message)
        cfg = RETRY_CONFIG.get(stage, {"max": 3})

        if error_type == "permanent" or current_attempt >= cfg["max"]:
            self._mark_exhausted(pdf_id, stage, current_attempt, error_message)
            return False

        next_retry = compute_next_retry(current_attempt, stage)

        try:
            with get_db_session() as session:
                # Check for existing retry entry
                existing = (
                    session.query(RetryQueue)
                    .filter_by(pdf_id=pdf_id, stage=stage, status="pending")
                    .first()
                )
                if existing:
                    existing.attempt_number = current_attempt + 1
                    existing.next_retry_at = next_retry
                    existing.error_message = error_message[:1000]
                    existing.error_type = error_type
                else:
                    session.add(RetryQueue(
                        pdf_id=pdf_id,
                        stage=stage,
                        attempt_number=current_attempt + 1,
                        max_attempts=cfg["max"],
                        error_type=error_type,
                        error_message=error_message[:1000],
                        next_retry_at=next_retry,
                        status="pending",
                    ))

            delay_min = (next_retry - datetime.utcnow()).seconds // 60
            logger.info(f"[PDF {pdf_id}] Retry scheduled: stage={stage} attempt={current_attempt+1} in ~{delay_min}m")
            return True

        except Exception as exc:
            logger.error(f"Failed to schedule retry: {exc}")
            return False

    def _mark_exhausted(self, pdf_id: int, stage: str, attempt: int, error: str) -> None:
        """Mark retry queue entry as exhausted and update PDF status."""
        try:
            with get_db_session() as session:
                entry = (
                    session.query(RetryQueue)
                    .filter_by(pdf_id=pdf_id, stage=stage)
                    .first()
                )
                if entry:
                    entry.status = "exhausted"
                    entry.resolved_at = datetime.utcnow()

                # Mark PDF as failed
                pdf = session.get(ScrapedPDF, pdf_id)
                if pdf:
                    pdf.status = "failed"
                    pdf.last_error = f"[{stage}] Max retries exhausted: {error[:200]}"

                # Log it
                session.add(ScraperLog(
                    pdf_id=pdf_id,
                    level="ERROR",
                    stage="retry",
                    message=f"Max retries exhausted for stage={stage} after {attempt} attempts",
                ))
            logger.error(f"[PDF {pdf_id}] Retry exhausted: stage={stage}")
        except Exception as exc:
            logger.error(f"Failed to mark exhausted: {exc}")

    def get_due_retries(self, stage: str, limit: int = 10) -> list[RetryQueue]:
        """Fetch retry queue entries due for processing now."""
        try:
            with get_db_session() as session:
                return (
                    session.query(RetryQueue)
                    .filter(
                        RetryQueue.stage == stage,
                        RetryQueue.status == "pending",
                        RetryQueue.next_retry_at <= datetime.utcnow(),
                    )
                    .order_by(RetryQueue.next_retry_at.asc())
                    .limit(limit)
                    .all()
                )
        except Exception as exc:
            logger.error(f"Failed to fetch due retries: {exc}")
            return []

    def mark_retry_succeeded(self, pdf_id: int, stage: str) -> None:
        try:
            with get_db_session() as session:
                entry = (
                    session.query(RetryQueue)
                    .filter_by(pdf_id=pdf_id, stage=stage, status="pending")
                    .first()
                )
                if entry:
                    entry.status = "succeeded"
                    entry.resolved_at = datetime.utcnow()
        except Exception as exc:
            logger.error(f"Failed to mark retry succeeded: {exc}")

    def get_retry_stats(self) -> dict:
        """Return summary of retry queue for dashboard."""
        try:
            with get_db_session() as session:
                total = session.query(RetryQueue).count()
                pending = session.query(RetryQueue).filter_by(status="pending").count()
                exhausted = session.query(RetryQueue).filter_by(status="exhausted").count()
                succeeded = session.query(RetryQueue).filter_by(status="succeeded").count()
                return {
                    "total": total,
                    "pending": pending,
                    "exhausted": exhausted,
                    "succeeded": succeeded,
                }
        except Exception:
            return {"total": 0, "pending": 0, "exhausted": 0, "succeeded": 0}

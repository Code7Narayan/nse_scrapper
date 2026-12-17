"""
app/services/worker_service.py
================================
UPGRADE 3 & 10: Real-time worker state management.

Tracks pipeline execution state in the DB so the dashboard
can poll and display live processing status.
"""

from datetime import datetime
from typing import Optional

from app.database import WorkerState, get_db_session
from app.utils.logger import get_logger

logger = get_logger(__name__)

WORKER_ID = "main_pipeline"


class WorkerService:
    """Manages worker state for real-time dashboard visibility."""

    def get_state(self) -> dict:
        try:
            with get_db_session() as session:
                w = session.query(WorkerState).filter_by(worker_id=WORKER_ID).first()
                if not w:
                    return self._default_state()
                return {
                    "worker_id": w.worker_id,
                    "status": w.status,
                    "current_stage": w.current_stage,
                    "current_pdf_id": w.current_pdf_id,
                    "current_pdf_symbol": w.current_pdf_symbol,
                    "last_heartbeat": w.last_heartbeat.isoformat() if w.last_heartbeat else None,
                    "started_at": w.started_at.isoformat() if w.started_at else None,
                    "pipeline_run_count": w.pipeline_run_count,
                    "last_run_summary": w.last_run_summary,
                    "updated_at": w.updated_at.isoformat() if w.updated_at else None,
                }
        except Exception as exc:
            logger.error(f"Failed to get worker state: {exc}")
            return self._default_state()

    def set_running(self, stage: str, pdf_id: Optional[int] = None, symbol: Optional[str] = None) -> None:
        self._upsert(status="running", stage=stage, pdf_id=pdf_id, symbol=symbol)

    def set_idle(self, summary: Optional[str] = None) -> None:
        self._upsert(status="idle", stage=None, pdf_id=None, symbol=None, summary=summary)

    def set_paused(self) -> None:
        self._upsert(status="paused", stage=None)

    def set_stopped(self) -> None:
        self._upsert(status="stopped", stage=None)

    def set_error(self, error: str) -> None:
        self._upsert(status="error", stage=None, summary=error[:500])

    def heartbeat(self) -> None:
        try:
            with get_db_session() as session:
                w = session.query(WorkerState).filter_by(worker_id=WORKER_ID).first()
                if w:
                    w.last_heartbeat = datetime.utcnow()
        except Exception:
            pass

    def increment_run_count(self) -> None:
        try:
            with get_db_session() as session:
                w = session.query(WorkerState).filter_by(worker_id=WORKER_ID).first()
                if w:
                    w.pipeline_run_count = (w.pipeline_run_count or 0) + 1
        except Exception:
            pass

    def _upsert(
        self,
        status: str,
        stage: Optional[str] = None,
        pdf_id: Optional[int] = None,
        symbol: Optional[str] = None,
        summary: Optional[str] = None,
    ) -> None:
        try:
            with get_db_session() as session:
                w = session.query(WorkerState).filter_by(worker_id=WORKER_ID).first()
                now = datetime.utcnow()
                if not w:
                    w = WorkerState(worker_id=WORKER_ID, started_at=now)
                    session.add(w)
                w.status = status
                w.current_stage = stage
                w.current_pdf_id = pdf_id
                w.current_pdf_symbol = symbol
                w.last_heartbeat = now
                if summary:
                    w.last_run_summary = summary
                if status == "running" and not w.started_at:
                    w.started_at = now
        except Exception as exc:
            logger.error(f"Worker state update failed: {exc}")

    @staticmethod
    def _default_state() -> dict:
        return {
            "worker_id": WORKER_ID,
            "status": "idle",
            "current_stage": None,
            "current_pdf_id": None,
            "current_pdf_symbol": None,
            "last_heartbeat": None,
            "started_at": None,
            "pipeline_run_count": 0,
            "last_run_summary": None,
            "updated_at": None,
        }


worker_service = WorkerService()

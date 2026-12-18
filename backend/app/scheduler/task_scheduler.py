"""
app/scheduler/task_scheduler.py
================================
UPGRADE 8: Dynamic scheduler — timing is read from `scraper_settings`
on every tick, so admin changes apply without a server restart.
"""

import json
from datetime import datetime, time as dtime
from typing import Optional

from app.config import get_settings
from app.database import ScrapedPDF, get_db_session
from app.downloader.pdf_downloader import PDFDownloader
from app.extractor.pdf_extractor import PDFExtractor
from app.scraper.nse_scraper import NSEScraper
from app.services.news_service import NewsService
from app.services.retry_engine import RetryEngine
from app.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()

try:
    import pytz
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.interval import IntervalTrigger
except Exception as exc:
    logger.warning(f"Scheduler: APScheduler / pytz not available: {exc}")
    pytz = None
    BackgroundScheduler = None
    IntervalTrigger = None

# UPGRADE: Safe import of settings_service
try:
    from app.services.settings_service import settings_service
except Exception as exc:
    logger.error(f"Scheduler: Failed to import settings_service: {exc}")
    settings_service = None
from app.services.worker_service import worker_service

settings = get_settings()

_scheduler: Optional[BackgroundScheduler] = None
_paused: bool = False

# Singletons
_scraper = NSEScraper()
_downloader = PDFDownloader()
_extractor = PDFExtractor()
_news_service = NewsService()
_retry_engine = RetryEngine()


def _get_setting(key: str, env_fallback, cast=str):
    """Read from DB settings, fall back to env config."""
    if not settings_service:
        return env_fallback
    val = settings_service.get(key)
    if val is None:
        return env_fallback
    try:
        return cast(val)
    except Exception:
        return env_fallback


def _parse_time(time_str: str) -> dtime:
    h, m = time_str.strip().split(":")
    return dtime(hour=int(h), minute=int(m))


def _is_active_window() -> bool:
    if _paused:
        return False
    try:
        tz_str = _get_setting("scheduler_timezone", settings.scheduler_timezone)
        start_str = _get_setting("scheduler_start_time", settings.scheduler_start_time)
        end_str = _get_setting("scheduler_end_time", settings.scheduler_end_time)

        tz = pytz.timezone(tz_str)
        now = datetime.now(tz).time()
        start = _parse_time(start_str)
        end = _parse_time(end_str)
        if start <= end:
            return start <= now <= end
        else:  # wraps around midnight (e.g. 22:00 to 00:00 or 22:00 to 02:00)
            return now >= start or now <= end
    except Exception as exc:
        logger.warning(f"Active-window check failed ({exc}), defaulting active")
        return True


def run_pipeline(force: bool = False) -> dict:
    """Execute the full pipeline with timing breakdown and stale lock recovery."""
    if not force:
        enabled = _get_setting("scheduler_enabled", str(settings.scheduler_enabled))
        if str(enabled).lower() not in ("true", "1", "yes"):
            return {"skipped": True, "reason": "scheduler_disabled"}

        if not _is_active_window():
            return {"skipped": True, "reason": "outside_active_window"}

    # UPGRADE: Robust Execution Lock with Stale Recovery
    current_state = worker_service.get_state()
    if current_state.get("status") == "running":
        last_hb = current_state.get("last_heartbeat")
        is_stale = False
        if last_hb:
            try:
                hb_dt = datetime.fromisoformat(last_hb)
                # If no heartbeat for 15 minutes, assume crashed
                if (datetime.utcnow() - hb_dt).total_seconds() > 900:
                    is_stale = True
                    logger.warning(f"Stale pipeline detected (last hb: {last_hb}). Recovering...")
            except Exception: pass
        
        if not is_stale:
            # Silently skip to prevent log spam (requested by USER)
            return {"skipped": True, "reason": "already_running"}

    logger.info("── Pipeline tick started ──")
    start_time = datetime.utcnow()
    summary: dict = {"timestamp": start_time.isoformat(), "stages": {}}
    completed = False

    try:
        worker_service.increment_run_count()
        worker_service.heartbeat()

        def _track_stage(name: str, func):
            s_start = datetime.utcnow()
            try:
                res = func()
                elapsed = (datetime.utcnow() - s_start).total_seconds()
                summary["stages"][name] = {"duration": round(elapsed, 2), "result": res}
                return res
            except Exception as e:
                elapsed = (datetime.utcnow() - s_start).total_seconds()
                summary["stages"][name] = {"duration": round(elapsed, 2), "error": str(e)}
                logger.error(f"Stage {name} failed: {e}", exc_info=True)
                return None

        # Stage 1: Scrape
        worker_service.set_running("scraping")
        summary["scraped"] = _track_stage("scrape", _scraper.run) or 0

        # Stage 2: Download
        worker_service.set_running("downloading")
        try:
            due_downloads = _retry_engine.get_due_retries("download", limit=5)
            for rq in due_downloads:
                pdf = _get_pdf(rq.pdf_id)
                if pdf and pdf.status not in ("downloaded", "extracted", "generated", "duplicate", "skipped"):
                    pdf.status = "pending"
                    pdf.download_attempts = max(0, rq.attempt_number - 1)
                    _save_pdf(pdf)
        except Exception as exc:
            logger.error(f"Failed to dispatch download retries: {exc}")
        summary["downloaded"] = _track_stage("download", _downloader.process_pending) or 0

        # Stage 3: Extract
        worker_service.set_running("extracting")
        try:
            due_extracts = _retry_engine.get_due_retries("extract", limit=5)
            for rq in due_extracts:
                pdf = _get_pdf(rq.pdf_id)
                if pdf and pdf.status not in ("extracted", "generated", "duplicate", "skipped"):
                    pdf.status = "downloaded"
                    pdf.extract_attempts = max(0, rq.attempt_number - 1)
                    _save_pdf(pdf)
        except Exception as exc:
            logger.error(f"Failed to dispatch extract retries: {exc}")
        summary["extracted"] = _track_stage("extract", _extractor.process_downloaded) or 0

        # Stage 4: AI Generation
        worker_service.set_running("generating")
        ai_enabled = settings_service.get_bool("ai_generation_enabled", True) if settings_service else True
        if ai_enabled:
            try:
                due_ai = _retry_engine.get_due_retries("ai_generate", limit=5)
                for rq in due_ai:
                    pdf = _get_pdf(rq.pdf_id)
                    if pdf and pdf.status not in ("generated", "duplicate", "skipped"):
                        pdf.status = "extracted"
                        pdf.ai_attempts = max(0, rq.attempt_number - 1)
                        _save_pdf(pdf)
            except Exception as exc:
                logger.error(f"Failed to dispatch AI generation retries: {exc}")
            summary["articles_generated"] = _track_stage("ai_gen", _news_service.process_extracted) or 0
        else:
            summary["articles_generated"] = 0
            summary["ai_skipped"] = True

        # Stage 5: Cleanup & Rotation
        try:
            from app.services.auth_service import auth_service
            auth_service.cleanup_expired()
        except Exception as exc:
            logger.warning(f"Expired auth session cleanup failed: {exc}")

        _track_stage("cleanup", _cleanup_stale_files)

        end_time = datetime.utcnow()
        duration_sec = (end_time - start_time).total_seconds()
        summary["duration_sec"] = duration_sec

        # UPGRADE: Record detailed daily stats
        _record_stats(summary)

        worker_service.set_idle(summary=json.dumps(summary))
        completed = True
        logger.info(f"── Pipeline tick complete: {summary['scraped']} scraped, {summary['articles_generated']} articles ({duration_sec:.2f}s) ──")
        return summary
    except Exception as exc:
        logger.error(f"Pipeline tick aborted unexpectedly: {exc}", exc_info=True)
        worker_service.set_error(f"Pipeline aborted: {exc}")
        raise
    finally:
        if not completed:
            # Ensure worker never stays stuck in 'running' if an exception occurred
            state = worker_service.get_state()
            if state.get("status") == "running":
                worker_service.set_idle()


def _record_stats(summary: dict) -> None:
    """Update ProcessingStats with enhanced metrics."""
    from app.database.models import ProcessingStats
    from sqlalchemy.dialects.mysql import insert
    try:
        today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        
        # Calculate totals from stages
        scraped = summary.get("scraped", 0)
        downloaded = summary.get("downloaded", 0)
        extracted = summary.get("extracted", 0)
        generated = summary.get("articles_generated", 0)
        
        with get_db_session() as session:
            stmt = insert(ProcessingStats).values(
                stat_date=today,
                pdfs_scraped=scraped,
                pdfs_downloaded=downloaded,
                pdfs_extracted=extracted,
                articles_generated=generated,
            ).on_duplicate_key_update(
                pdfs_scraped=ProcessingStats.pdfs_scraped + scraped,
                pdfs_downloaded=ProcessingStats.pdfs_downloaded + downloaded,
                pdfs_extracted=ProcessingStats.pdfs_extracted + extracted,
                articles_generated=ProcessingStats.articles_generated + generated,
                updated_at=datetime.utcnow()
            )
            session.execute(stmt)
    except Exception as exc:
        logger.error(f"Failed to record pipeline stats: {exc}")


def _get_pdf(pdf_id: int) -> Optional[ScrapedPDF]:
    try:
        with get_db_session() as session:
            return session.get(ScrapedPDF, pdf_id)
    except Exception as exc:
        logger.error(f"Scheduler: Failed to fetch PDF #{pdf_id}: {exc}")
        return None


def _save_pdf(pdf: ScrapedPDF) -> None:
    try:
        with get_db_session() as session:
            session.merge(pdf)
            session.commit()
    except Exception as exc:
        logger.error(f"Scheduler: Failed to save PDF #{getattr(pdf, 'id', None)}: {exc}")


# ── Scheduler lifecycle ──────────────────────────────────

def start_scheduler() -> None:
    global _scheduler, _paused
    _paused = False

    enabled = _get_setting("scheduler_enabled", str(settings.scheduler_enabled))
    if str(enabled).lower() not in ("true", "1", "yes"):
        logger.warning("Scheduler disabled via settings")
        return

    if _scheduler and _scheduler.running:
        logger.warning("Scheduler already running")
        return

    if BackgroundScheduler is None:
        logger.warning("APScheduler is not available; scheduler cannot be started")
        return

    raw_interval = _get_setting("scheduler_interval_minutes", settings.scheduler_interval_minutes, int)
    interval = max(1, raw_interval)
    if raw_interval != interval:
        logger.warning(f"Invalid scheduler_interval_minutes={raw_interval}; clamped to {interval}m")
    tz_str = _get_setting("scheduler_timezone", settings.scheduler_timezone)

    # APScheduler configuration for production stability
    _scheduler = BackgroundScheduler(
        timezone=tz_str,
        job_defaults={
            "misfire_grace_time": 300, # Increased grace time
            "coalesce": True, 
            "max_instances": 1
        },
    )
    
    # Silence APScheduler skipped-job spam logs
    import logging
    logging.getLogger('apscheduler.scheduler').setLevel(logging.ERROR)

    _scheduler.add_job(
        run_pipeline,
        trigger=IntervalTrigger(minutes=interval, timezone=tz_str),
        id="nse_pipeline",
        name="NSE Flow Production Pipeline",
        replace_existing=True,
    )
    _scheduler.start()
    worker_service.set_idle()
    logger.info(f"Production Scheduler started – interval={interval}m tz={tz_str}")


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        worker_service.set_stopped()
        logger.info("Scheduler stopped")


def pause_scheduler() -> None:
    global _paused
    _paused = True
    worker_service.set_paused()
    logger.info("Scheduler paused")


def resume_scheduler() -> None:
    global _paused
    _paused = False
    worker_service.set_idle()
    logger.info("Scheduler resumed")


def restart_scheduler() -> None:
    stop_scheduler()
    start_scheduler()


def apply_scheduler_config() -> None:
    """Apply updated scheduler settings immediately without dropping an active run."""
    enabled = _get_setting("scheduler_enabled", str(settings.scheduler_enabled))
    if str(enabled).lower() not in ("true", "1", "yes"):
        stop_scheduler()
        return

    if not _scheduler or not _scheduler.running:
        start_scheduler()
        return

    if IntervalTrigger is None:
        return

    raw_interval = _get_setting("scheduler_interval_minutes", settings.scheduler_interval_minutes, int)
    interval = max(1, raw_interval)
    if raw_interval != interval:
        logger.warning(f"Invalid scheduler_interval_minutes={raw_interval}; clamped to {interval}m")
    tz_str = _get_setting("scheduler_timezone", settings.scheduler_timezone)

    try:
        _scheduler.reschedule_job(
            "nse_pipeline",
            trigger=IntervalTrigger(minutes=interval, timezone=tz_str),
        )
        logger.info(f"Scheduler rescheduled – interval={interval}m tz={tz_str}")
    except Exception as exc:
        logger.warning(f"Reschedule failed ({exc}); restarting scheduler")
        restart_scheduler()


def get_scheduler_status() -> dict:
    interval = _get_setting("scheduler_interval_minutes", settings.scheduler_interval_minutes, int)
    start_time = _get_setting("scheduler_start_time", settings.scheduler_start_time)
    end_time = _get_setting("scheduler_end_time", settings.scheduler_end_time)
    tz = _get_setting("scheduler_timezone", settings.scheduler_timezone)

    jobs = []
    if _scheduler:
        for job in _scheduler.get_jobs():
            jobs.append({
                "id": job.id,
                "name": job.name,
                "next_run": job.next_run_time.isoformat() if job.next_run_time else None,
            })

    return {
        "running": bool(_scheduler and _scheduler.running),
        "paused": _paused,
        "active_window": _is_active_window(),
        "interval_minutes": interval,
        "start_time": start_time,
        "end_time": end_time,
        "timezone": tz,
        "jobs": jobs,
        "worker": worker_service.get_state(),
        "recommendation": _get_interval_recommendation(),
    }


def _get_interval_recommendation() -> dict:
    """Analyze recent pipeline runs to suggest an optimal interval."""
    try:
        worker_state = worker_service.get_state()
        summary_str = worker_state.get("last_run_summary")
        if not summary_str:
            return {"status": "insufficient_data"}
        
        summary = json.loads(summary_str)
        duration = summary.get("duration_sec", 0)
        
        # Buffer of 30% or 3 minutes, whichever is greater
        recommended = max(round((duration * 1.3) / 60) + 1, 2)
        
        current = _get_setting("scheduler_interval_minutes", settings.scheduler_interval_minutes, int)
        
        if duration > (current * 60) * 0.8:
            return {
                "status": "warning",
                "message": f"Pipeline runtime ({duration:.1f}s) is close to or exceeds interval ({current}m).",
                "recommended_minutes": recommended
            }
        return {
            "status": "optimal",
            "message": "Current interval is sufficient for the load.",
            "recommended_minutes": recommended
        }
    except Exception:
        return {"status": "error"}


def _cleanup_stale_files() -> bool:
    """Delete old PDF files and logs based on retention settings."""
    import time
    from pathlib import Path
    try:
        retention_days = settings_service.get_int("cleanup_stale_after_days", 14) if settings_service else 14
        cutoff = time.time() - (retention_days * 86400)
        
        # 1. Cleanup PDF storage
        pdf_dir = Path(settings.pdf_storage_path)
        cleaned_pdfs = 0
        if pdf_dir.exists():
            for f in pdf_dir.glob("*.pdf"):
                if f.stat().st_mtime < cutoff:
                    try:
                        f.unlink()
                        cleaned_pdfs += 1
                    except Exception as exc:
                        logger.debug(f"Could not unlink stale PDF {f.name}: {exc}")
                        
        # 2. Cleanup old logs
        log_dir = Path(settings.log_path)
        cleaned_logs = 0
        if log_dir.exists():
            for f in log_dir.glob("*.log.*"):
                if f.stat().st_mtime < cutoff:
                    try:
                        f.unlink()
                        cleaned_logs += 1
                    except Exception as exc:
                        logger.debug(f"Could not unlink stale log {f.name}: {exc}")
        
        if cleaned_pdfs or cleaned_logs:
            logger.info(f"Cleanup: removed {cleaned_pdfs} PDFs and {cleaned_logs} logs")
        return True
    except Exception as exc:
        logger.error(f"File cleanup failed: {exc}")
        return False

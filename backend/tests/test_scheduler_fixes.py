import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.routes import SchedulerConfig
from app.scheduler import task_scheduler


def test_scheduler_config_rejects_zero_interval():
    with pytest.raises(ValidationError):
        SchedulerConfig(interval_minutes=0)
    cfg = SchedulerConfig(interval_minutes=1)
    assert cfg.interval_minutes == 1


def test_start_scheduler_clamps_zero_interval():
    mock_sched = MagicMock()
    mock_sched.running = False

    def fake_get_setting(key, env_fallback, cast=str):
        if key == "scheduler_enabled":
            return "true"
        if key == "scheduler_interval_minutes":
            return 0
        if key == "scheduler_timezone":
            return "Asia/Kolkata"
        return env_fallback

    with patch.object(task_scheduler, "_scheduler", None), \
         patch.object(task_scheduler, "_get_setting", side_effect=fake_get_setting), \
         patch.object(task_scheduler, "BackgroundScheduler", return_value=mock_sched), \
         patch.object(task_scheduler, "worker_service"):
        task_scheduler.start_scheduler()

    mock_sched.add_job.assert_called_once()
    trigger = mock_sched.add_job.call_args.kwargs["trigger"]
    assert trigger.interval.total_seconds() == 60
    task_scheduler._scheduler = None


def test_apply_scheduler_config_reschedules_running_job():
    mock_sched = MagicMock()
    mock_sched.running = True

    def fake_get_setting(key, env_fallback, cast=str):
        if key == "scheduler_enabled":
            return "true"
        if key == "scheduler_interval_minutes":
            return 2
        if key == "scheduler_timezone":
            return "Asia/Kolkata"
        return env_fallback

    with patch.object(task_scheduler, "_scheduler", mock_sched), \
         patch.object(task_scheduler, "_get_setting", side_effect=fake_get_setting):
        task_scheduler.apply_scheduler_config()

    mock_sched.reschedule_job.assert_called_once()
    assert mock_sched.reschedule_job.call_args.args[0] == "nse_pipeline"
    trigger = mock_sched.reschedule_job.call_args.kwargs["trigger"]
    assert trigger.interval.total_seconds() == 120


def test_run_pipeline_releases_lock_on_unexpected_exception():
    mock_worker = MagicMock()
    mock_worker.get_state.side_effect = [
        {"status": "idle"},
        {"status": "running"},
    ]

    with patch.object(task_scheduler, "worker_service", mock_worker), \
         patch.object(task_scheduler, "_scraper") as mock_scraper:
        mock_worker.set_running.side_effect = [None, RuntimeError("db glitch")]
        mock_scraper.run.return_value = 0
        with pytest.raises(RuntimeError):
            task_scheduler.run_pipeline(force=True)

    mock_worker.set_error.assert_called_once()
    mock_worker.set_idle.assert_called_once()

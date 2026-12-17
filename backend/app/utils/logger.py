"""app/utils/logger.py — preserved from original."""

import sys
from pathlib import Path

from loguru import logger as _loguru_logger

_configured = False


def _configure_logger() -> None:
    global _configured
    if _configured:
        return

    from app.config import get_settings
    settings = get_settings()
    log_dir = Path(settings.log_path)
    log_dir.mkdir(parents=True, exist_ok=True)

    _loguru_logger.remove()

    use_json = False
    try:
        from app.services.settings_service import settings_service
        use_json = settings_service.get_bool("structured_logging", False)
    except Exception:
        pass

    _loguru_logger.add(
        sys.stdout,
        level="DEBUG" if settings.debug else "INFO",
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{extra[name]}</cyan> | <white>{message}</white>",
        colorize=True,
    )

    if use_json:
        _loguru_logger.add(
            str(log_dir / "structured.json"),
            level="INFO",
            serialize=True,
            rotation="20 MB",
            retention="7 days",
            enqueue=True,
        )

    _loguru_logger.add(
        str(log_dir / "nse_automation.log"),
        level="DEBUG",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {extra[name]} | {message}",
        rotation="10 MB",
        retention="30 days",
        compression="zip",
        enqueue=True,
    )

    _loguru_logger.add(
        str(log_dir / "errors.log"),
        level="ERROR",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {extra[name]} | {message}\n{exception}",
        rotation="5 MB",
        retention="60 days",
        compression="zip",
        enqueue=True,
        backtrace=True,
        diagnose=True,
    )

    _configured = True


def get_logger(name: str):
    _configure_logger()
    return _loguru_logger.bind(name=name)

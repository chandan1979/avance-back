from __future__ import annotations

import logging
import os
from datetime import datetime
from logging.handlers import QueueHandler, QueueListener, RotatingFileHandler
from queue import Queue
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.configurations.settings import get_settings


_queued_listener: QueueListener | None = None


def get_app_timezone() -> ZoneInfo:
    """Return the timezone the application treats as "local".

    Calling windows are stored as naive wall-clock times, so every comparison
    against them must use this zone. Falls back to UTC with a warning if the
    configured zone is unknown, rather than raising during startup.
    """
    name = get_settings().app_timezone
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        logging.getLogger(__name__).warning(
            "Unknown APP_TIMEZONE %r -- falling back to UTC. Install the tzdata "
            "package or set APP_TIMEZONE to a valid IANA zone name.",
            name,
        )
        return ZoneInfo("UTC")


def now_in_app_timezone() -> datetime:
    """Current time as a timezone-aware datetime in the application timezone."""
    return datetime.now(get_app_timezone())


class _SchedulerLogFilter(logging.Filter):
    """Route scheduler lifecycle, polling, and job errors to the scheduler log."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.name in (
            "app.exotel.scheduler",
            "app.exotel.batch_processor",
            "app.schedulers",
            "apscheduler",
        ) or record.name.startswith(
            ("app.schedulers.", "apscheduler."),
        )


def configure_logging() -> None:
    """Configure non-blocking (background) logging using QueueHandler + QueueListener.
    logger.info(...) calls only put the record on an in-memory queue and return
    immediately (microseconds). A background thread (QueueListener) then writes
    the records to the file/console asynchronously, so API responses are not
    blocked by disk I/O.
    """
    global _queued_listener

    settings = get_settings()

    # Ensure log directory exists
    os.makedirs(settings.log_dir, exist_ok=True)

    log_path = os.path.join(settings.log_dir, settings.log_filename)

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)-40s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        filename=log_path,
        maxBytes=settings.log_max_bytes,
        backupCount=settings.log_backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    # In-memory queue for non-blocking logging.
    # maxsize=0 means unbounded; 10k is a safe bound to avoid unbounded growth.
    log_queue: Queue = Queue(maxsize=10000)

    # QueueHandler: logger.info(...) -> put record in queue (microseconds) -> return.
    queued_handler = QueueHandler(log_queue)

    # --- Root logger ---
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.WARNING)
    root_logger.handlers.clear()
    root_logger.addHandler(queued_handler)

    # --- API access logger ---
    uvicorn_access_logger = logging.getLogger("uvicorn.access")
    uvicorn_access_logger.setLevel(logging.INFO)
    uvicorn_access_logger.propagate = False
    uvicorn_access_logger.handlers.clear()
    uvicorn_access_logger.addHandler(queued_handler)

    # --- Application logger (children like "app.request" propagate here) ---
    app_logger = logging.getLogger("app")
    app_logger.setLevel(logging.INFO)
    app_logger.propagate = False
    app_logger.handlers.clear()
    app_logger.addHandler(queued_handler)

    # Stop any previously started listener so we don't leak threads on re-config.
    if _queued_listener is not None:
        _queued_listener.stop()

    # Handlers consumed by the background QueueListener thread.
    write_handlers: list[logging.Handler] = [file_handler]

    if settings.log_to_console:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        write_handlers.append(console_handler)

    # --- Scheduler log (separate file for APScheduler batch processing) ---
    scheduler_log_path = os.path.join(
        settings.log_dir, settings.scheduler_log_filename
    )
    scheduler_file_handler = RotatingFileHandler(
        filename=scheduler_log_path,
        maxBytes=settings.log_max_bytes,
        backupCount=settings.log_backup_count,
        encoding="utf-8",
    )
    scheduler_file_handler.setFormatter(formatter)
    scheduler_file_handler.addFilter(_SchedulerLogFilter())
    write_handlers.append(scheduler_file_handler)

    # QueueListener: background thread that pulls records from the queue and
    # writes them to the file/console. API threads are never blocked by I/O.
    _queued_listener = QueueListener(
        log_queue,
        *write_handlers,
        respect_handler_level=True,
    )
    _queued_listener.start()


def shutdown_logging() -> None:
    """Stop the background log listener on application shutdown."""
    global _queued_listener
    if _queued_listener is not None:
        _queued_listener.stop()
        _queued_listener = None

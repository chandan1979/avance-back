"""Lifecycle management for the automatic Exotel batch scheduler."""

from __future__ import annotations

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.configurations.logging import get_app_timezone
from app.exotel.batch_processor import process_next_batch_call
from app.exotel.client import ExotelClient
from app.exotel.settings import get_exotel_settings
from app.utils.logger import get_logger


logger = get_logger(__name__)


async def _run_batch_tick() -> None:
    result = await process_next_batch_call()
    logger.info(
        "Exotel poll completed action=%s batch_id=%s lead_id=%s calls_started=%s",
        result.action,
        result.batch_id,
        result.lead_id,
        result.calls_started,
    )


def start_exotel_scheduler() -> AsyncIOScheduler | None:
    settings = get_exotel_settings()
    if not settings.scheduler_enabled:
        logger.info("Exotel scheduler disabled by configuration")
        return None

    ExotelClient(settings).validate_flow_configuration()
    scheduler = AsyncIOScheduler(timezone=get_app_timezone())
    scheduler.add_job(
        _run_batch_tick,
        "interval",
        seconds=settings.batch_poll_interval_seconds,
        max_instances=1,
        coalesce=True,
        id="exotel_batch_processor",
    )
    scheduler.start()
    logger.info(
        "Exotel scheduler started polling every %s seconds",
        settings.batch_poll_interval_seconds,
    )
    return scheduler


def stop_exotel_scheduler(scheduler: AsyncIOScheduler | None) -> None:
    if scheduler is not None and scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Exotel batch scheduler stopped")

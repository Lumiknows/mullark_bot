"""APScheduler integration for daily digest and weekly scan."""

from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from telegram.ext import Application

from bot.config import AppConfig
from bot.telegram_handlers import send_digest_to_chat, send_weekly_scan_to_chat

logger = logging.getLogger(__name__)


def setup_scheduler(app: Application, cfg: AppConfig) -> AsyncIOScheduler:
    tz = cfg.schedule.digest.timezone
    scheduler = AsyncIOScheduler(timezone=tz)

    chat_id = cfg.digest_chat_id or cfg.allowed_user_ids[0]

    async def digest_job() -> None:
        await send_digest_to_chat(app, chat_id)

    async def weekly_scan_job() -> None:
        await send_weekly_scan_to_chat(app, chat_id)

    d = cfg.schedule.digest
    scheduler.add_job(
        digest_job,
        CronTrigger(hour=d.hour, minute=d.minute, timezone=tz),
        id="daily_digest",
        replace_existing=True,
    )

    w = cfg.schedule.weekly_scan
    scheduler.add_job(
        weekly_scan_job,
        CronTrigger(
            day_of_week=w.day_of_week,
            hour=w.hour,
            minute=w.minute,
            timezone=tz,
        ),
        id="weekly_scan",
        replace_existing=True,
    )

    logger.info(
        "Scheduled daily digest at %02d:%02d %s → chat %s",
        d.hour,
        d.minute,
        tz,
        chat_id,
    )
    logger.info(
        "Scheduled weekly scan on %s at %02d:%02d %s → chat %s",
        w.day_of_week,
        w.hour,
        w.minute,
        tz,
        chat_id,
    )
    return scheduler

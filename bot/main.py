"""Mullark Bot entrypoint."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from telegram.ext import Application, CommandHandler, MessageHandler, filters

from bot.config import load_config
from bot.orchestrator import Orchestrator
from bot.scheduler import setup_scheduler
from bot.telegram_handlers import (
    CFG_KEY,
    ORCH_KEY,
    cmd_check,
    cmd_digest,
    cmd_scan,
    cmd_start,
    cmd_status,
    handle_free_text,
    send_digest_to_chat,
)

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


def build_application(cfg) -> Application:
    app = Application.builder().token(cfg.telegram_token).build()
    app.bot_data[CFG_KEY] = cfg
    app.bot_data[ORCH_KEY] = Orchestrator(cfg)

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("scan", cmd_scan))
    app.add_handler(CommandHandler("digest", cmd_digest))
    app.add_handler(CommandHandler("check", cmd_check))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_free_text))

    return app


async def run_bot(cfg, *, no_schedule: bool = False) -> None:
    app = build_application(cfg)
    scheduler = None

    if not no_schedule:
        scheduler = setup_scheduler(app, cfg)
        scheduler.start()

    d = cfg.schedule.digest
    w = cfg.schedule.weekly_scan
    logger.info(
        "Starting Mullark Bot (runtime=%s, repos=%d, digest=%02d:%02d, weekly=%s %02d:%02d)",
        cfg.cursor_runtime,
        len(cfg.repos),
        d.hour,
        d.minute,
        w.day_of_week,
        w.hour,
        w.minute,
    )
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)

    try:
        await asyncio.Event().wait()
    finally:
        if scheduler:
            scheduler.shutdown(wait=False)
        await app.updater.stop()
        await app.stop()
        await app.shutdown()


async def run_digest_once(cfg) -> None:
    app = build_application(cfg)
    chat_id = cfg.digest_chat_id or cfg.allowed_user_ids[0]
    await app.initialize()
    await app.start()
    await send_digest_to_chat(app, chat_id)
    await app.stop()
    await app.shutdown()


def main() -> None:
    parser = argparse.ArgumentParser(description="Mullark Telegram Bot")
    parser.add_argument(
        "--digest-once",
        action="store_true",
        help="Run daily digest once and exit (for external cron)",
    )
    parser.add_argument(
        "--no-schedule",
        action="store_true",
        help="Disable built-in APScheduler (use with external cron)",
    )
    args = parser.parse_args()

    try:
        cfg = load_config()
    except ValueError as exc:
        logger.error("Configuration error: %s", exc)
        sys.exit(1)

    if args.digest_once:
        asyncio.run(run_digest_once(cfg))
    else:
        asyncio.run(run_bot(cfg, no_schedule=args.no_schedule))


if __name__ == "__main__":
    main()

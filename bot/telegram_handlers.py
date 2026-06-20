"""Telegram command handlers and auth gate."""

from __future__ import annotations

import asyncio
import logging
from functools import wraps
from typing import Callable, Coroutine, Any

from telegram import Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from bot.config import AppConfig, RepoConfig
from bot.intent import IntentKind, format_ambiguous_prompt, parse_intent
from bot.message_gate import GateResult
from bot.orchestrator import Orchestrator
from bot.telegram_format import escape_html, format_help_html

logger = logging.getLogger(__name__)

ORCH_KEY = "orchestrator"
CFG_KEY = "config"


def _get_orch(context: ContextTypes.DEFAULT_TYPE) -> Orchestrator:
    return context.application.bot_data[ORCH_KEY]


def _get_cfg(context: ContextTypes.DEFAULT_TYPE) -> AppConfig:
    return context.application.bot_data[CFG_KEY]


async def _send_html(message, text: str, *, edit: bool = False) -> None:
    """Send or edit with HTML; fall back to plain text on parse errors."""
    try:
        if edit:
            await message.edit_text(text, parse_mode=ParseMode.HTML)
        else:
            await message.reply_text(text, parse_mode=ParseMode.HTML)
    except BadRequest:
        plain = text.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "")
        plain = plain.replace("<code>", "").replace("</code>", "")
        if edit:
            await message.edit_text(plain[:4096])
        else:
            await message.reply_text(plain[:4096])


async def _send_html_chat(bot, chat_id: int, text: str) -> None:
    try:
        await bot.send_message(chat_id=chat_id, text=text, parse_mode=ParseMode.HTML)
    except BadRequest:
        plain = text.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "")
        await bot.send_message(chat_id=chat_id, text=plain[:4096])


def authorized(
    handler: Callable[..., Coroutine[Any, Any, None]],
) -> Callable[..., Coroutine[Any, Any, None]]:
    @wraps(handler)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        cfg = _get_cfg(context)
        user = update.effective_user
        if not user or user.id not in cfg.allowed_user_ids:
            if update.message:
                await update.message.reply_text("Unauthorized.")
            logger.warning("Unauthorized access attempt from user %s", user.id if user else "?")
            return
        await handler(update, context)

    return wrapper


async def _run_and_reply(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    work: Callable[[], GateResult],
    *,
    silent_on_empty: bool = False,
    working_text: str = "Running…",
) -> None:
    if not update.message:
        return

    status_msg = await update.message.reply_text(working_text)
    try:
        result = await asyncio.to_thread(work)
        if result.send:
            await _send_html(status_msg, result.text, edit=True)
        elif silent_on_empty:
            await status_msg.delete()
        else:
            await status_msg.edit_text("Done — nothing to report.")
    except Exception as exc:
        logger.exception("Handler error")
        await status_msg.edit_text(f"Error: {exc}")


def _resolve_intent_work(
    orch: Orchestrator,
    intent_kind: IntentKind,
    repo: RepoConfig | None,
) -> tuple[Callable[[], GateResult], str, bool]:
    """Return (work_fn, working_text, silent_on_empty)."""
    if intent_kind == IntentKind.SCAN_ALL:
        return orch.run_scan, "Scanning all repositories for critical issues…", True
    if intent_kind == IntentKind.SCAN_ONE and repo:
        return lambda: orch.run_scan([repo]), f"Scanning {repo.name} for critical issues…", True
    if intent_kind == IntentKind.DIGEST_ALL:
        return orch.run_changes_digest, "Fetching daily changes for all repositories…", True
    if intent_kind == IntentKind.DIGEST_ONE and repo:
        return (
            lambda: orch.run_changes_digest([repo]),
            f"Fetching daily changes for {repo.name}…",
            True,
        )
    if intent_kind == IntentKind.CHECK_ALL:
        return orch.run_check, "Running stability check on all repositories…", False
    raise ValueError(f"Unhandled intent: {intent_kind}")


@authorized
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    await _send_html(update.message, format_help_html())


@authorized
async def cmd_scan(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    orch = _get_orch(context)
    await _run_and_reply(
        update,
        context,
        orch.run_scan,
        silent_on_empty=True,
        working_text="Scanning for critical issues…",
    )


@authorized
async def cmd_digest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    orch = _get_orch(context)
    await _run_and_reply(
        update,
        context,
        orch.run_changes_digest,
        silent_on_empty=True,
        working_text="Fetching daily changes…",
    )


@authorized
async def cmd_check(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    orch = _get_orch(context)
    await _run_and_reply(
        update,
        context,
        orch.run_check,
        working_text="Running stability check…",
    )


@authorized
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    orch = _get_orch(context)
    await _send_html(update.message, orch.status_text())


@authorized
async def handle_free_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return
    if update.message.text.startswith("/"):
        return

    cfg = _get_cfg(context)
    orch = _get_orch(context)
    message = update.message.text
    intent = parse_intent(message, cfg.repos)

    if intent.kind == IntentKind.HELP:
        await _send_html(update.message, format_help_html())
        return

    if intent.kind == IntentKind.STATUS:
        await _send_html(update.message, orch.status_text())
        return

    if intent.kind == IntentKind.AMBIGUOUS_REPO and intent.candidates:
        await _send_html(update.message, format_ambiguous_prompt(intent.candidates))
        return

    if intent.kind == IntentKind.UNKNOWN:
        await _send_html(
            update.message,
            format_help_html()
            + "\n\n<i>I didn't understand that. Try one of the examples above.</i>",
        )
        return

    try:
        work, working_text, silent = _resolve_intent_work(orch, intent.kind, intent.repo)
    except ValueError:
        await _send_html(update.message, format_help_html())
        return

    await _run_and_reply(
        update,
        context,
        work,
        silent_on_empty=silent,
        working_text=working_text,
    )


async def send_digest_to_chat(application, chat_id: int) -> None:
    """Send scheduled daily digest to a chat."""
    orch: Orchestrator = application.bot_data[ORCH_KEY]
    try:
        result = await asyncio.to_thread(
            orch.run_changes_digest,
            skip_if_no_activity=True,
        )
        if result.send:
            await _send_html_chat(application.bot, chat_id, result.text)
            logger.info("Scheduled digest sent to %s", chat_id)
        else:
            logger.info("Scheduled digest skipped: %s", result.reason)
    except Exception:
        logger.exception("Scheduled digest failed")
        await _send_html_chat(
            application.bot,
            chat_id,
            "<b>⚠️ Daily digest failed.</b> Check bot logs.",
        )


async def send_weekly_scan_to_chat(application, chat_id: int) -> None:
    """Send scheduled weekly bug scan to a chat."""
    orch: Orchestrator = application.bot_data[ORCH_KEY]
    try:
        result = await asyncio.to_thread(orch.run_weekly_scan)
        if result.send:
            await _send_html_chat(application.bot, chat_id, result.text)
            logger.info("Weekly scan report sent to %s", chat_id)
        else:
            logger.info("Weekly scan skipped: %s", result.reason)
    except Exception:
        logger.exception("Weekly scan failed")
        await _send_html_chat(
            application.bot,
            chat_id,
            "<b>⚠️ Weekly scan failed.</b> Check bot logs.",
        )

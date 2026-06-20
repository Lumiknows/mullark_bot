"""Anti-spam message gate — enforces single-message Telegram output rules."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from bot.telegram_format import (
    CRITICAL_HEADER,
    NO_FINDINGS_MARKER,
    SILENCE_MARKER,
    TELEGRAM_MAX_LEN,
    build_check_results,
    format_check_html,
    format_scan_html,
    strip_internal_blocks,
)

# Re-export for prompts / other modules
CHECK_HEADER = "📊 Engineering Check"
DIGEST_HEADER = "📊 Daily Engineering Digest"


class RunMode(str, Enum):
    SCAN = "scan"
    CHECK = "check"
    DIGEST = "digest"
    FREE_TEXT = "free_text"


@dataclass
class GateResult:
    send: bool
    text: str
    reason: str = ""
    parse_mode: str = "HTML"


def _strip_noise(text: str) -> str:
    """Remove common agent noise: code fences of logs, thinking blocks."""
    text = strip_internal_blocks(text)
    lines = text.splitlines()
    cleaned: list[str] = []
    in_fence = False
    for line in lines:
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if line.strip().lower().startswith(("tool:", "debug:", "internal:")):
            continue
        cleaned.append(line)
    return "\n".join(cleaned).strip()


def _has_critical_findings(text: str) -> bool:
    if NO_FINDINGS_MARKER in text or SILENCE_MARKER in text:
        return False
    if CRITICAL_HEADER in text:
        return True
    if re.search(r"(?i)critical (engineering )?findings", text):
        return True
    return False


def process_agent_output(raw: str, mode: RunMode) -> GateResult:
    """Apply anti-spam rules to agent output before Telegram send."""
    text = _strip_noise(raw)

    if mode == RunMode.FREE_TEXT:
        if not text:
            return GateResult(send=False, text="", reason="empty response")
        from bot.telegram_format import escape_html

        return GateResult(send=True, text=escape_html(text)[:TELEGRAM_MAX_LEN])

    if mode == RunMode.DIGEST:
        if not text.strip():
            return GateResult(send=False, text="", reason="empty digest")
        return GateResult(send=True, text=text)

    if mode == RunMode.CHECK:
        return GateResult(send=True, text=text)

    # SCAN mode — silence unless critical findings
    if SILENCE_MARKER in text or NO_FINDINGS_MARKER in text:
        return GateResult(send=False, text="", reason="no critical issues")

    if not _has_critical_findings(text):
        if "already tracked" in text.lower() and CRITICAL_HEADER not in text:
            return GateResult(send=False, text="", reason="only tracked issues")
        return GateResult(send=False, text="", reason="no critical header")

    return GateResult(send=True, text=text)


def merge_repo_outputs(parts: list[tuple[str, str]], mode: RunMode) -> GateResult:
    """Merge multi-repo agent outputs into one consolidated HTML message."""
    if not parts:
        return GateResult(send=False, text="", reason="no repos")

    if mode == RunMode.DIGEST:
        return GateResult(send=True, text=parts[0][1] if len(parts) == 1 else parts[0][1])

    if mode == RunMode.CHECK:
        check_results = build_check_results(parts)
        html = format_check_html(check_results)
        return GateResult(send=True, text=html)

    # SCAN — merge critical findings only
    findings_blocks: list[tuple[str, str]] = []
    tracked_notes: list[str] = []

    for repo_name, body in parts:
        clean = _strip_noise(body)
        gated = process_agent_output(clean, RunMode.SCAN)
        if gated.send:
            findings_blocks.append((repo_name, clean))
        elif "already tracked" in clean.lower():
            tracked_notes.append(repo_name)

    if not findings_blocks:
        return GateResult(send=False, text="", reason="no critical across repos")

    html = format_scan_html(findings_blocks)
    if tracked_notes:
        from bot.telegram_format import escape_html

        notes = "\n".join(f"• {escape_html(n)}: already tracked" for n in tracked_notes)
        html += f"\n\n<b>Summary:</b>\n{notes}"
    return GateResult(send=True, text=html)

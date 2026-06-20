"""Telegram HTML formatting for Mullark bot messages."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

TELEGRAM_MAX_LEN = 4096
CRITICAL_HEADER = "🚨 Critical Engineering Findings"
CHECK_HEADER = "📊 Engineering Check"
DIGEST_HEADER = "📊 Daily Engineering Digest"
NO_FINDINGS_MARKER = "NO_CRITICAL_FINDINGS"
SILENCE_MARKER = "SILENCE"

MEMORIES_BLOCK_RE = re.compile(
    r"<!--\s*MEMORIES_UPDATE_START\s*-->.*?<!--\s*MEMORIES_UPDATE_END\s*-->",
    re.DOTALL | re.IGNORECASE,
)


@dataclass
class Finding:
    title: str
    impact: str = ""
    root_cause: str = ""
    reproduction: str = ""
    fix: str = ""


@dataclass
class RepoCheckResult:
    repo_name: str
    has_findings: bool
    findings: list[Finding] = field(default_factory=list)
    status_note: str = ""


@dataclass
class CommitInfo:
    sha: str
    message: str
    author: str


@dataclass
class PrInfo:
    number: int
    title: str
    url: str


@dataclass
class RepoActivity:
    repo_name: str
    commits: list[CommitInfo] = field(default_factory=list)
    merged_prs: list[PrInfo] = field(default_factory=list)
    has_activity: bool = False


def strip_internal_blocks(text: str) -> str:
    """Remove MEMORIES update blocks and other internal markers."""
    text = MEMORIES_BLOCK_RE.sub("", text)
    text = text.replace(NO_FINDINGS_MARKER, "").strip()
    return text


def escape_html(text: str) -> str:
    return html.escape(text, quote=False)


def _truncate_html(text: str, limit: int = TELEGRAM_MAX_LEN) -> str:
    if len(text) <= limit:
        return text
    suffix = "\n\n…(truncated)"
    return text[: limit - len(suffix)] + suffix


def parse_finding_blocks(text: str) -> list[Finding]:
    """Parse numbered critical findings from agent output."""
    text = strip_internal_blocks(text)
    findings: list[Finding] = []

    # Split on numbered issue headers: "1. Title" at start of line
    chunks = re.split(r"(?m)^(\d+)\.\s+", text)
    if len(chunks) <= 1:
        return findings

    # chunks[0] is preamble; then pairs of (number, body)
    for i in range(1, len(chunks), 2):
        if i + 1 >= len(chunks):
            break
        body = chunks[i + 1]
        title_line = body.split("\n", 1)[0].strip()
        rest = body.split("\n", 1)[1] if "\n" in body else ""

        finding = Finding(title=title_line.strip("[]"))
        for label, attr in [
            ("Impact", "impact"),
            ("Root Cause", "root_cause"),
            ("Reproduction", "reproduction"),
            ("Fix", "fix"),
        ]:
            match = re.search(
                rf"(?im)^-\s*{label}:\s*(.*?)(?=^- \w|\Z)",
                rest,
                re.DOTALL,
            )
            if match:
                setattr(finding, attr, match.group(1).strip())
        findings.append(finding)

    return findings


def _format_finding_html(f: Finding) -> str:
    lines = [f"<b>{escape_html(f.title)}</b>"]
    if f.impact:
        lines.append(f"<b>Impact:</b> {escape_html(f.impact)}")
    if f.root_cause:
        lines.append(f"<b>Root Cause:</b> {escape_html(f.root_cause)}")
    if f.reproduction:
        lines.append(f"<b>Reproduction:</b>\n{escape_html(f.reproduction)}")
    if f.fix:
        lines.append(f"<b>Fix:</b> {escape_html(f.fix)}")
    return "\n".join(lines)


def format_repo_findings_html(repo_name: str, raw_text: str) -> str:
    """Format one repo's scan/check findings as HTML."""
    clean = strip_internal_blocks(raw_text)
    findings = parse_finding_blocks(clean)

    parts = [f"<b>{escape_html(repo_name)}</b>"]

    if findings:
        parts.append(f"<b>{CRITICAL_HEADER}</b>")
        for i, f in enumerate(findings, 1):
            parts.append(f"<b>{i}. {escape_html(f.title)}</b>")
            if f.impact:
                parts.append(f"<b>Impact:</b> {escape_html(f.impact)}")
            if f.root_cause:
                parts.append(f"<b>Root Cause:</b> {escape_html(f.root_cause)}")
            if f.reproduction:
                parts.append(f"<b>Reproduction:</b>\n{escape_html(f.reproduction)}")
            if f.fix:
                parts.append(f"<b>Fix:</b> {escape_html(f.fix)}")
    elif CRITICAL_HEADER in clean or re.search(r"(?i)critical.*findings", clean):
        # Fallback: show cleaned body without internal blocks
        body = clean
        for header in (CRITICAL_HEADER, CHECK_HEADER, DIGEST_HEADER):
            body = body.replace(header, "").strip()
        if body:
            parts.append(escape_html(body[:2000]))
    else:
        parts.append(f"<i>{escape_html(repo_name)}</i> — no critical bugs found")

    return "\n\n".join(parts)


def format_check_html(repo_results: list[RepoCheckResult]) -> str:
    lines = [f"<b>{CHECK_HEADER}</b>", ""]
    for r in repo_results:
        if r.status_note == "unavailable":
            lines.append(f"<i>{escape_html(r.repo_name)}</i> — unavailable")
        elif r.has_findings and r.findings:
            lines.append(f"<b>{escape_html(r.repo_name)}</b>")
            lines.append(f"<b>{CRITICAL_HEADER}</b>")
            for i, f in enumerate(r.findings, 1):
                lines.append(f"<b>{i}. {escape_html(f.title)}</b>")
                if f.impact:
                    lines.append(f"<b>Impact:</b> {escape_html(f.impact)}")
                if f.root_cause:
                    lines.append(f"<b>Root Cause:</b> {escape_html(f.root_cause)}")
                if f.reproduction:
                    lines.append(f"<b>Reproduction:</b>\n{escape_html(f.reproduction)}")
                if f.fix:
                    lines.append(f"<b>Fix:</b> {escape_html(f.fix)}")
        elif r.has_findings:
            lines.append(format_repo_findings_html(r.repo_name, r.status_note))
        else:
            lines.append(f"<i>{escape_html(r.repo_name)}</i> — no critical bugs found")
        lines.append("")
    return _truncate_html("\n".join(lines).strip())


def format_scan_html(findings_repos: list[tuple[str, str]]) -> str:
    """Consolidated critical findings across repos."""
    if not findings_repos:
        return ""

    lines = [f"<b>{CRITICAL_HEADER}</b>", ""]
    for repo_name, raw in findings_repos:
        lines.append(format_repo_findings_html(repo_name, raw))
        lines.append("")
    return _truncate_html("\n".join(lines).strip())


def format_digest_html(activities: list[RepoActivity]) -> str:
    lines = [f"<b>{DIGEST_HEADER}</b> <i>(Last 24h)</i>", ""]

    for act in activities:
        if not act.has_activity:
            continue
        lines.append(f"<b>{escape_html(act.repo_name)}</b>")

        if act.merged_prs:
            lines.append("<b>Merged PRs:</b>")
            for pr in act.merged_prs[:5]:
                lines.append(f"• <a href=\"{escape_html(pr.url)}\">#{pr.number}</a> {escape_html(pr.title)}")

        if act.commits:
            lines.append("<b>Commits:</b>")
            for c in act.commits[:7]:
                msg = c.message.split("\n")[0][:80]
                lines.append(f"• <code>{escape_html(c.sha[:7])}</code> {escape_html(msg)}")
        lines.append("")

    if len(lines) <= 2:
        return ""

    lines.append("<b>Summary:</b> Activity detected in the last 24 hours.")
    return _truncate_html("\n".join(lines).strip())


def format_failure_html(label: str, failures: list[tuple[str, str]]) -> str:
    lines = [f"<b>⚠️ {escape_html(label)} failed</b>", ""]
    for name, err in failures[:5]:
        lines.append(f"• <b>{escape_html(name)}:</b> {escape_html(err)}")
    if len(failures) > 5:
        lines.append(f"<i>… and {len(failures) - 5} more</i>")
    return "\n".join(lines)


def format_help_html() -> str:
    return (
        "<b>Mullark Bot</b>\n\n"
        "Just type naturally — no slashes required:\n\n"
        "• <i>scan every repository for bugs</i>\n"
        "• <i>give me daily reports on every repository</i>\n"
        "• <i>report on Ayers Lechon System</i>\n"
        "• <i>status</i>\n\n"
        "<b>Schedule</b>\n"
        "• Daily 10:00 — change digest (only if repos had activity)\n"
        "• Monday 9:00 — weekly bug scan (only changed repos)\n\n"
        "<b>Shortcuts:</b> /scan /digest /check /status"
    )


def format_status_html(
    *,
    model: str,
    github_status: str,
    repos: list[tuple[str, str]],
    last_scan: str,
    last_digest: str,
    last_check: str,
    digest_schedule: str,
    weekly_schedule: str,
) -> str:
    repos_lines = "\n".join(f"  • {escape_html(n)} ({escape_html(b)})" for n, b in repos)
    return (
        f"<b>🤖 Mullark Bot Status</b>\n\n"
        f"<b>Backend:</b> Cursor Cloud API + GitHub digest\n"
        f"<b>Model:</b> {escape_html(model)}\n"
        f"<b>GitHub token:</b> {escape_html(github_status)}\n"
        f"<b>Repos ({len(repos)}):</b>\n{repos_lines}\n\n"
        f"<b>Last scan:</b> {escape_html(last_scan)}\n"
        f"<b>Last digest:</b> {escape_html(last_digest)}\n"
        f"<b>Last check:</b> {escape_html(last_check)}\n"
        f"<b>Daily digest:</b> {escape_html(digest_schedule)}\n"
        f"<b>Weekly scan:</b> {escape_html(weekly_schedule)}"
    )


def build_check_results(parts: list[tuple[str, str]]) -> list[RepoCheckResult]:
    """Convert raw orchestrator parts to structured check results."""
    results: list[RepoCheckResult] = []
    for repo_name, body in parts:
        if body == "unavailable":
            results.append(RepoCheckResult(repo_name=repo_name, has_findings=False, status_note="unavailable"))
            continue
        if body == "no critical bugs found":
            results.append(RepoCheckResult(repo_name=repo_name, has_findings=False))
            continue
        clean = strip_internal_blocks(body)
        findings = parse_finding_blocks(clean)
        has = bool(findings) or CRITICAL_HEADER in clean
        results.append(
            RepoCheckResult(
                repo_name=repo_name,
                has_findings=has,
                findings=findings,
                status_note=clean if has and not findings else "",
            )
        )
    return results

"""Orchestrates multi-repo scans, digests, and MEMORIES.md updates."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from bot.config import AppConfig, RepoConfig
from bot.cursor_runner import (
    run_critical_scan,
    run_daily_digest,
    run_free_text,
)
from bot.github_activity import fetch_repo_activity, filter_active_repos
from bot.memories import (
    apply_memories_update,
    ensure_memories_on_github,
    extract_memories_block,
    fetch_memories,
)
from bot.message_gate import GateResult, RunMode, merge_repo_outputs, process_agent_output
from bot.telegram_format import (
    escape_html,
    format_digest_html,
    format_failure_html,
    format_status_html,
)

logger = logging.getLogger(__name__)

STATE_FILE = "run_state.json"


class Orchestrator:
    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self._state_path = cfg.state_dir / STATE_FILE

    def _load_state(self) -> dict:
        if self._state_path.exists():
            return json.loads(self._state_path.read_text(encoding="utf-8"))
        return {}

    def _save_state(self, key: str, extra: dict | None = None) -> None:
        state = self._load_state()
        state[key] = datetime.now(timezone.utc).isoformat()
        if extra:
            state.update(extra)
        self._state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

    def _repos(self, repos: list[RepoConfig] | None = None) -> list[RepoConfig]:
        target = repos if repos is not None else self.cfg.repos
        if not target:
            raise ValueError("No repos configured in config/repos.yaml")
        return target

    def _prepare_repo(self, repo: RepoConfig) -> str:
        ensure_memories_on_github(
            repo.url,
            repo.branch,
            self.cfg.github_token,
            self.cfg.state_dir,
        )
        return fetch_memories(
            repo.url,
            repo.branch,
            self.cfg.github_token,
            self.cfg.state_dir,
        )

    def _post_process_memories(self, repo: RepoConfig, agent_text: str) -> None:
        updated = extract_memories_block(agent_text)
        if updated:
            apply_memories_update(
                repo.url,
                repo.branch,
                self.cfg.github_token,
                updated,
                self.cfg.state_dir,
            )

    def _failure_result(self, label: str, failures: list[tuple[str, str]]) -> GateResult:
        return GateResult(
            send=True,
            text=format_failure_html(label, failures),
            reason="all failed",
        )

    def run_changes_digest(
        self,
        repos: list[RepoConfig] | None = None,
        *,
        skip_if_no_activity: bool | None = None,
    ) -> GateResult:
        """Fast daily digest via GitHub API (commits + merged PRs)."""
        if self.cfg.digest_use_cursor:
            return self._run_cursor_digest(repos)

        target = self._repos(repos)
        skip = (
            skip_if_no_activity
            if skip_if_no_activity is not None
            else self.cfg.schedule.digest.skip_if_no_activity
        )

        if not self.cfg.github_token:
            return GateResult(
                send=True,
                text="<b>⚠️ Digest unavailable</b>\n\nGITHUB_TOKEN is required for fast daily digest.",
                reason="no github token",
            )

        activities = [
            fetch_repo_activity(repo, self.cfg.github_token, days=1.0) for repo in target
        ]
        if skip:
            activities = [a for a in activities if a.has_activity]

        if not activities:
            return GateResult(send=False, text="", reason="no activity in 24h")

        html = format_digest_html(activities)
        if not html:
            return GateResult(send=False, text="", reason="empty digest")

        self._save_state("last_digest")
        return GateResult(send=True, text=html)

    def _run_cursor_digest(self, repos: list[RepoConfig] | None) -> GateResult:
        parts: list[tuple[str, str]] = []
        failures: list[tuple[str, str]] = []

        for repo in self._repos(repos):
            memories = self._prepare_repo(repo)
            result = run_daily_digest(self.cfg, repo, memories)
            if not result.success:
                failures.append((repo.name, result.error or "unknown error"))
                continue
            parts.append((repo.name, result.text))

        if not parts and failures:
            return self._failure_result("Digest", failures)

        # Legacy cursor digest — wrap as HTML best-effort
        combined = "\n\n".join(f"<b>{escape_html(n)}</b>\n{escape_html(b)}" for n, b in parts)
        self._save_state("last_digest")
        return GateResult(send=True, text=combined[:4096])

    def run_scan(
        self,
        repos: list[RepoConfig] | None = None,
        *,
        skip_unchanged_days: float | None = None,
    ) -> GateResult:
        target = self._repos(repos)

        if skip_unchanged_days is not None and self.cfg.github_token:
            target = filter_active_repos(target, self.cfg.github_token, days=skip_unchanged_days)
            if not target:
                return GateResult(send=False, text="", reason="no repos changed")

        parts: list[tuple[str, str]] = []
        failures: list[tuple[str, str]] = []

        for repo in target:
            memories = self._prepare_repo(repo)
            result = run_critical_scan(self.cfg, repo, memories)
            if not result.success:
                logger.error("Scan failed for %s: %s", repo.name, result.error)
                failures.append((repo.name, result.error or "unknown error"))
                continue
            self._post_process_memories(repo, result.text)
            parts.append((repo.name, result.text))

        if not parts and failures:
            return self._failure_result("Scan", failures)

        gated = merge_repo_outputs(parts, RunMode.SCAN)
        if parts:
            self._save_state("last_scan")
        return gated

    def run_weekly_scan(self) -> GateResult:
        """Scheduled weekly scan — only repos with activity in last 7 days."""
        skip = self.cfg.schedule.weekly_scan.skip_unchanged_repos
        days = 7.0 if skip else 0.0
        return self.run_scan(
            skip_unchanged_days=days if skip else None,
        )

    def run_check(self, repos: list[RepoConfig] | None = None) -> GateResult:
        parts: list[tuple[str, str]] = []
        failures: list[tuple[str, str]] = []

        for repo in self._repos(repos):
            memories = self._prepare_repo(repo)
            result = run_critical_scan(self.cfg, repo, memories)
            if not result.success:
                failures.append((repo.name, result.error or "unavailable"))
                parts.append((repo.name, "unavailable"))
                continue
            self._post_process_memories(repo, result.text)
            scan_gated = process_agent_output(result.text, RunMode.SCAN)
            if scan_gated.send:
                parts.append((repo.name, result.text))
            else:
                parts.append((repo.name, "no critical bugs found"))

        if not any(p[1] != "unavailable" for p in parts) and failures:
            return self._failure_result("Check", failures)

        gated = merge_repo_outputs(parts, RunMode.CHECK)
        self._save_state("last_check")
        return gated

    def run_digest(self, repos: list[RepoConfig] | None = None) -> GateResult:
        """Alias for fast changes digest."""
        return self.run_changes_digest(repos)

    def run_free_text(self, message: str) -> GateResult:
        repo = self._repos()[0]
        result = run_free_text(self.cfg, repo, message)
        if not result.success:
            return GateResult(
                send=True,
                text=f"<b>⚠️ Agent error</b>\n\n{escape_html(result.error or 'unknown')}",
                reason="error",
            )
        gated = process_agent_output(result.text, RunMode.FREE_TEXT)
        return gated

    def status_text(self) -> str:
        state = self._load_state()
        d = self.cfg.schedule.digest
        w = self.cfg.schedule.weekly_scan
        github_status = "configured" if self.cfg.github_token else "missing"
        repos = [(r.name, r.branch) for r in self._repos()]
        return format_status_html(
            model=self.cfg.cursor_model,
            github_status=github_status,
            repos=repos,
            last_scan=state.get("last_scan", "never"),
            last_digest=state.get("last_digest", "never"),
            last_check=state.get("last_check", "never"),
            digest_schedule=f"{d.hour:02d}:{d.minute:02d} {d.timezone} (skip if quiet)",
            weekly_schedule=f"{w.day_of_week} {w.hour:02d}:{w.minute:02d} {d.timezone}",
        )

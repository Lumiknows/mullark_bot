"""Cursor agent runner — Cloud Agents REST API (Windows-safe, no local bridge)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from bot.config import PROMPTS_DIR, AppConfig, RepoConfig
from bot.cursor_api import CursorApiError, CursorCloudClient

logger = logging.getLogger(__name__)


@dataclass
class AgentRunResult:
    success: bool
    text: str
    agent_id: str | None = None
    run_id: str | None = None
    error: str | None = None


def _load_prompt(name: str, **kwargs: str) -> str:
    path = PROMPTS_DIR / name
    template = path.read_text(encoding="utf-8")
    for key, value in kwargs.items():
        template = template.replace("{{" + key + "}}", value)
    return template


def run_prompt(
    cfg: AppConfig,
    prompt_text: str,
    repo: RepoConfig | None = None,
) -> AgentRunResult:
    """Run a one-shot cloud agent via REST API."""
    if not cfg.is_cloud:
        return AgentRunResult(
            success=False,
            text="",
            error="Local runtime is not supported. Set CURSOR_RUNTIME=cloud in .env",
        )
    if not repo:
        return AgentRunResult(success=False, text="", error="Cloud runtime requires a repo")

    try:
        client = CursorCloudClient(cfg.cursor_api_key)
        status, text = client.create_and_wait(
            prompt_text,
            model=cfg.cursor_model,
            repo_url=repo.url,
            branch=repo.branch,
        )
        if not text:
            return AgentRunResult(
                success=False,
                text="",
                error=f"Agent finished with status {status} but no result text",
            )
        return AgentRunResult(success=True, text=text)

    except CursorApiError as exc:
        logger.error("Cursor API error: %s", exc)
        return AgentRunResult(success=False, text="", error=str(exc))
    except Exception as exc:
        logger.exception("Unexpected agent error")
        return AgentRunResult(success=False, text="", error=str(exc))


def run_critical_scan(
    cfg: AppConfig,
    repo: RepoConfig,
    memories_content: str,
) -> AgentRunResult:
    prompt = _load_prompt(
        "critical_scan.md",
        repo_name=repo.name,
        repo_url=repo.url,
        branch=repo.branch,
        memories_content=memories_content,
    )
    return run_prompt(cfg, prompt, repo)


def run_daily_digest(
    cfg: AppConfig,
    repo: RepoConfig,
    memories_content: str,
) -> AgentRunResult:
    prompt = _load_prompt(
        "daily_digest.md",
        repo_name=repo.name,
        repo_url=repo.url,
        branch=repo.branch,
        memories_content=memories_content,
    )
    return run_prompt(cfg, prompt, repo)


def run_free_text(
    cfg: AppConfig,
    repo: RepoConfig,
    user_message: str,
) -> AgentRunResult:
    prompt = _load_prompt(
        "free_text.md",
        repo_name=repo.name,
        repo_url=repo.url,
        branch=repo.branch,
        user_message=user_message,
    )
    return run_prompt(cfg, prompt, repo)

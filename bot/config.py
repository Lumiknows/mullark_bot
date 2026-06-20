"""Configuration loading for mullark-bot."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = ROOT / "prompts"
TEMPLATES_DIR = ROOT / "templates"


@dataclass
class RepoConfig:
    name: str
    url: str
    branch: str = "main"


@dataclass
class DigestScheduleConfig:
    hour: int = 10
    minute: int = 0
    timezone: str = "Asia/Manila"
    skip_if_no_activity: bool = True


@dataclass
class WeeklyScanConfig:
    day_of_week: str = "mon"
    hour: int = 9
    minute: int = 0
    skip_unchanged_repos: bool = True


@dataclass
class ScheduleConfig:
    digest: DigestScheduleConfig = field(default_factory=DigestScheduleConfig)
    weekly_scan: WeeklyScanConfig = field(default_factory=WeeklyScanConfig)


@dataclass
class AppConfig:
    telegram_token: str
    allowed_user_ids: list[int]
    cursor_api_key: str
    github_token: str | None
    cursor_runtime: str
    cursor_model: str
    repos: list[RepoConfig]
    schedule: ScheduleConfig
    digest_chat_id: int | None
    repos_config_path: Path
    digest_use_cursor: bool
    state_dir: Path = field(default_factory=lambda: ROOT / "data")

    @property
    def is_cloud(self) -> bool:
        return self.cursor_runtime.lower() == "cloud"

    @property
    def digest(self) -> DigestScheduleConfig:
        return self.schedule.digest


def _parse_user_ids(raw: str | None, yaml_ids: list[int] | None) -> list[int]:
    ids: list[int] = []
    if raw:
        for part in raw.split(","):
            part = part.strip()
            if part:
                ids.append(int(part))
    if yaml_ids:
        for uid in yaml_ids:
            if uid not in ids:
                ids.append(int(uid))
    return ids


def load_config(env_path: Path | None = None) -> AppConfig:
    load_dotenv(env_path or ROOT / ".env")

    repos_path = Path(os.environ.get("REPOS_CONFIG", ROOT / "config" / "repos.yaml"))
    if not repos_path.is_absolute():
        repos_path = ROOT / repos_path

    yaml_data: dict = {}
    if repos_path.exists():
        with repos_path.open(encoding="utf-8") as f:
            yaml_data = yaml.safe_load(f) or {}

    repos_raw = yaml_data.get("repos") or []
    repos = [
        RepoConfig(
            name=r["name"],
            url=r["url"],
            branch=r.get("branch", "main"),
        )
        for r in repos_raw
    ]

    schedule_raw = yaml_data.get("schedule") or {}
    digest_raw = schedule_raw.get("digest") or yaml_data.get("digest") or {}
    weekly_raw = schedule_raw.get("weekly_scan") or {}

    digest_tz = os.environ.get("DIGEST_TZ") or digest_raw.get("timezone", "Asia/Manila")
    digest_schedule = DigestScheduleConfig(
        hour=int(digest_raw.get("hour", 10)),
        minute=int(digest_raw.get("minute", 0)),
        timezone=digest_tz,
        skip_if_no_activity=bool(digest_raw.get("skip_if_no_activity", True)),
    )
    weekly_scan = WeeklyScanConfig(
        day_of_week=str(weekly_raw.get("day_of_week", "mon")),
        hour=int(weekly_raw.get("hour", 9)),
        minute=int(weekly_raw.get("minute", 0)),
        skip_unchanged_repos=bool(weekly_raw.get("skip_unchanged_repos", True)),
    )
    schedule = ScheduleConfig(digest=digest_schedule, weekly_scan=weekly_scan)

    telegram_raw = yaml_data.get("telegram") or {}
    allowed = _parse_user_ids(
        os.environ.get("ALLOWED_TELEGRAM_USER_IDS"),
        telegram_raw.get("allowed_user_ids"),
    )

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    api_key = os.environ.get("CURSOR_API_KEY", "")
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN is required")
    if not api_key:
        raise ValueError("CURSOR_API_KEY is required")
    if not allowed:
        raise ValueError("ALLOWED_TELEGRAM_USER_IDS is required")

    digest_chat_raw = os.environ.get("DIGEST_CHAT_ID", "").strip()
    digest_chat_id = int(digest_chat_raw) if digest_chat_raw else None

    digest_use_cursor = os.environ.get("DIGEST_USE_CURSOR", "").lower() in ("1", "true", "yes")

    state_dir = ROOT / "data"
    state_dir.mkdir(parents=True, exist_ok=True)

    return AppConfig(
        telegram_token=token,
        allowed_user_ids=allowed,
        cursor_api_key=api_key,
        github_token=os.environ.get("GITHUB_TOKEN") or None,
        cursor_runtime=os.environ.get("CURSOR_RUNTIME", "cloud"),
        cursor_model=os.environ.get("CURSOR_MODEL", "composer-2.5"),
        repos=repos,
        schedule=schedule,
        digest_chat_id=digest_chat_id,
        repos_config_path=repos_path,
        digest_use_cursor=digest_use_cursor,
        state_dir=state_dir,
    )

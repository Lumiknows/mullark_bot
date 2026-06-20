"""MEMORIES.md fetch/update via GitHub API with local fallback."""

from __future__ import annotations

import base64
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

from bot.config import TEMPLATES_DIR

logger = logging.getLogger(__name__)

MEMORIES_PATH = "MEMORIES.md"


@dataclass
class GitHubRepo:
    owner: str
    repo: str
    default_branch: str


def parse_github_url(url: str) -> GitHubRepo | None:
    parsed = urlparse(url.rstrip("/"))
    if parsed.netloc not in ("github.com", "www.github.com"):
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        return None
    return GitHubRepo(owner=parts[0], repo=parts[1], default_branch="main")


def _local_path(state_dir: Path, repo_url: str) -> Path:
    gh = parse_github_url(repo_url)
    key = f"{gh.owner}_{gh.repo}" if gh else "unknown"
    return state_dir / "memories" / f"{key}.md"


def _headers(token: str | None) -> dict[str, str]:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _default_memories() -> str:
    template = TEMPLATES_DIR / "MEMORIES.md"
    if template.exists():
        return template.read_text(encoding="utf-8")
    return "# MEMORIES\n\n| Issue | Root cause | PR | Status |\n|-------|-----------|-----|--------|\n"


def _github_error_hint(status_code: int) -> str:
    if status_code == 403:
        return (
            "GitHub token lacks Contents: Read and write on this repo, "
            "or org SSO is not authorized for the token"
        )
    if status_code == 404:
        return "Repo or branch not found"
    return f"HTTP {status_code}"


def fetch_memories(
    repo_url: str,
    branch: str,
    token: str | None,
    state_dir: Path | None = None,
) -> str:
    """Fetch MEMORIES.md from GitHub, falling back to local cache."""
    gh = parse_github_url(repo_url)
    if not gh:
        return _default_memories()

    url = (
        f"https://api.github.com/repos/{gh.owner}/{gh.repo}/contents/{MEMORIES_PATH}"
        f"?ref={branch}"
    )
    try:
        with httpx.Client(timeout=30) as client:
            resp = client.get(url, headers=_headers(token))
            if resp.status_code == 404:
                return _default_memories()
            resp.raise_for_status()
            data = resp.json()
            content = data.get("content", "")
            if data.get("encoding") == "base64":
                text = base64.b64decode(content).decode("utf-8")
            else:
                text = content
            if state_dir:
                _save_local(state_dir, repo_url, text)
            return text
    except httpx.HTTPStatusError as exc:
        logger.warning(
            "Failed to fetch MEMORIES.md from %s: %s",
            repo_url,
            _github_error_hint(exc.response.status_code),
        )
    except Exception as exc:
        logger.warning("Failed to fetch MEMORIES.md from %s: %s", repo_url, exc)

    if state_dir:
        local = _local_path(state_dir, repo_url)
        if local.exists():
            return local.read_text(encoding="utf-8")
    return _default_memories()


def _save_local(state_dir: Path, repo_url: str, content: str) -> None:
    path = _local_path(state_dir, repo_url)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def ensure_memories_on_github(
    repo_url: str,
    branch: str,
    token: str | None,
    state_dir: Path | None = None,
    content: str | None = None,
) -> bool:
    """Create MEMORIES.md on GitHub if missing. Always ensures local copy exists."""
    body = content or _default_memories()
    if state_dir:
        _save_local(state_dir, repo_url, body)

    if not token:
        logger.debug("No GITHUB_TOKEN — using local MEMORIES only")
        return False

    gh = parse_github_url(repo_url)
    if not gh:
        return False

    url = f"https://api.github.com/repos/{gh.owner}/{gh.repo}/contents/{MEMORIES_PATH}"

    try:
        with httpx.Client(timeout=30) as client:
            check = client.get(f"{url}?ref={branch}", headers=_headers(token))
            if check.status_code == 200:
                return True

            resp = client.put(
                url,
                headers=_headers(token),
                json={
                    "message": "chore: initialize MEMORIES.md for mullark-bot",
                    "content": base64.b64encode(body.encode("utf-8")).decode("ascii"),
                    "branch": branch,
                },
            )
            if resp.status_code == 403:
                logger.warning(
                    "Cannot create MEMORIES.md on %s/%s: %s — using local cache",
                    gh.owner,
                    gh.repo,
                    _github_error_hint(403),
                )
                return False
            resp.raise_for_status()
            logger.info("Created MEMORIES.md on %s/%s", gh.owner, gh.repo)
            return True
    except Exception as exc:
        logger.warning("Failed to ensure MEMORIES.md on %s: %s", repo_url, exc)
        return False


def apply_memories_update(
    repo_url: str,
    branch: str,
    token: str | None,
    new_content: str,
    state_dir: Path | None = None,
    message: str = "chore: update MEMORIES.md from mullark-bot scan",
) -> bool:
    """Commit updated MEMORIES.md to GitHub; always save locally."""
    if state_dir:
        _save_local(state_dir, repo_url, new_content)

    if not token:
        return bool(state_dir)

    gh = parse_github_url(repo_url)
    if not gh:
        return bool(state_dir)

    url = f"https://api.github.com/repos/{gh.owner}/{gh.repo}/contents/{MEMORIES_PATH}"

    try:
        with httpx.Client(timeout=30) as client:
            get_resp = client.get(f"{url}?ref={branch}", headers=_headers(token))
            sha = None
            if get_resp.status_code == 200:
                sha = get_resp.json().get("sha")

            resp = client.put(
                url,
                headers=_headers(token),
                json={
                    "message": message,
                    "content": base64.b64encode(new_content.encode("utf-8")).decode("ascii"),
                    "branch": branch,
                    "sha": sha,
                },
            )
            if resp.status_code == 403:
                logger.warning(
                    "Cannot update MEMORIES.md on %s/%s: %s — saved locally only",
                    gh.owner,
                    gh.repo,
                    _github_error_hint(403),
                )
                return False
            resp.raise_for_status()
            return True
    except Exception as exc:
        logger.warning("Failed to update MEMORIES.md on %s: %s", repo_url, exc)
        return False


def extract_memories_block(agent_output: str) -> str | None:
    """Extract MEMORIES.md content if agent returned an updated block."""
    match = re.search(
        r"<!-- MEMORIES_UPDATE_START -->(.*?)<!-- MEMORIES_UPDATE_END -->",
        agent_output,
        re.DOTALL,
    )
    if match:
        return match.group(1).strip()
    return None

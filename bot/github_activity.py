"""GitHub API helpers for repo activity (fast daily digest)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import httpx

from bot.config import RepoConfig
from bot.memories import _headers, parse_github_url
from bot.telegram_format import CommitInfo, PrInfo, RepoActivity

logger = logging.getLogger(__name__)


def _since_iso(days: float = 1.0) -> str:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    return since.strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_repo_activity(
    repo: RepoConfig,
    token: str | None,
    *,
    days: float = 1.0,
) -> RepoActivity:
    """Fetch commits and merged PRs since `days` ago."""
    gh = parse_github_url(repo.url)
    if not gh:
        return RepoActivity(repo_name=repo.name, has_activity=False)

    since = _since_iso(days)
    commits: list[CommitInfo] = []
    merged_prs: list[PrInfo] = []

    try:
        with httpx.Client(timeout=30) as client:
            # Commits on branch
            commits_url = (
                f"https://api.github.com/repos/{gh.owner}/{gh.repo}/commits"
                f"?sha={repo.branch}&since={since}&per_page=15"
            )
            resp = client.get(commits_url, headers=_headers(token))
            if resp.status_code == 200:
                for item in resp.json():
                    commit = item.get("commit", {})
                    commits.append(
                        CommitInfo(
                            sha=item.get("sha", "")[:7],
                            message=commit.get("message", ""),
                            author=(commit.get("author") or {}).get("name", "unknown"),
                        )
                    )

            # Recently closed PRs (filter merged in window)
            prs_url = (
                f"https://api.github.com/repos/{gh.owner}/{gh.repo}/pulls"
                f"?state=closed&sort=updated&direction=desc&per_page=10"
            )
            pr_resp = client.get(prs_url, headers=_headers(token))
            if pr_resp.status_code == 200:
                cutoff = datetime.now(timezone.utc) - timedelta(days=days)
                for pr in pr_resp.json():
                    if not pr.get("merged_at"):
                        continue
                    merged_at = datetime.fromisoformat(
                        pr["merged_at"].replace("Z", "+00:00")
                    )
                    if merged_at >= cutoff:
                        merged_prs.append(
                            PrInfo(
                                number=pr["number"],
                                title=pr.get("title", ""),
                                url=pr.get("html_url", ""),
                            )
                        )

    except Exception as exc:
        logger.warning("Failed to fetch activity for %s: %s", repo.name, exc)

    has_activity = bool(commits or merged_prs)
    return RepoActivity(
        repo_name=repo.name,
        commits=commits,
        merged_prs=merged_prs,
        has_activity=has_activity,
    )


def has_activity_since(
    repo: RepoConfig,
    token: str | None,
    days: float = 1.0,
) -> bool:
    return fetch_repo_activity(repo, token, days=days).has_activity


def filter_active_repos(
    repos: list[RepoConfig],
    token: str | None,
    days: float = 1.0,
) -> list[RepoConfig]:
    return [r for r in repos if has_activity_since(r, token, days=days)]

"""Cursor Cloud Agents REST API client (no local SDK bridge required)."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)

API_BASE = "https://api.cursor.com/v1"
TERMINAL_STATUSES = frozenset({"FINISHED", "ERROR", "CANCELLED", "EXPIRED"})
DEFAULT_POLL_INTERVAL = 5.0
DEFAULT_TIMEOUT = 900  # 15 minutes per run


class CursorApiError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class CursorCloudClient:
    def __init__(
        self,
        api_key: str,
        *,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.api_key = api_key
        self.poll_interval = poll_interval
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{API_BASE}{path}"
        with httpx.Client(timeout=60) as client:
            resp = client.request(method, url, headers=self._headers(), json=json)
            if resp.status_code >= 400:
                detail = resp.text[:500]
                raise CursorApiError(
                    f"Cursor API {method} {path} failed ({resp.status_code}): {detail}",
                    status_code=resp.status_code,
                )
            if not resp.content:
                return {}
            return resp.json()

    def create_and_wait(
        self,
        prompt: str,
        *,
        model: str,
        repo_url: str,
        branch: str = "main",
    ) -> tuple[str, str | None]:
        """Create a cloud agent, poll until the run completes, return (status, result text)."""
        body: dict[str, Any] = {
            "prompt": {"text": prompt},
            "model": {"id": model},
            "repos": [{"url": repo_url, "startingRef": branch}],
            "autoCreatePR": False,
            "workOnCurrentBranch": False,
        }

        created = self._request("POST", "/agents", json=body)
        agent = created.get("agent") or {}
        run = created.get("run") or {}

        agent_id = agent.get("id")
        run_id = run.get("id") or agent.get("latestRunId")
        if not agent_id or not run_id:
            raise CursorApiError("Cursor API did not return agent/run IDs")

        logger.info("Cloud agent %s run %s started for %s", agent_id, run_id, repo_url)
        return self._poll_run(agent_id, run_id)

    def _poll_run(self, agent_id: str, run_id: str) -> tuple[str, str | None]:
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            data = self._request("GET", f"/agents/{agent_id}/runs/{run_id}")
            status = data.get("status", "UNKNOWN")
            if status in TERMINAL_STATUSES:
                result_text = data.get("result") or ""
                if status == "ERROR":
                    raise CursorApiError(
                        f"Agent run failed: {result_text or status}",
                    )
                return status, result_text.strip() or None
            time.sleep(self.poll_interval)

        raise CursorApiError(f"Agent run timed out after {int(self.timeout)}s")

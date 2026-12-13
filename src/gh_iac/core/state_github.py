"""GitHub-native StateBackend storing sanitized state JSON in a GitHub repo/branch.

Zero external cloud infrastructure required: uses GitHub's Contents API
(`/repos/{owner}/{repo}/contents/{path}`) with optimistic SHA concurrency and a
`.lock` marker file for exclusive locking.
"""

from __future__ import annotations

import json
import os
from base64 import b64decode, b64encode
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.state import StateBackendError, StateFile, StateLockError


class GitHubStateBackend:
    """`StateBackend` Protocol implementation backed by a GitHub repository branch."""

    def __init__(
        self,
        *,
        client: GitHubClient,
        repository: str,
        path: str = "gh-iac/state.json",
        branch: str = "gh-iac-state",
    ) -> None:
        if "/" not in repository:
            raise StateBackendError("GitHub state backend 'repository' must be '<owner>/<repo>'.")
        self.client = client
        self.owner, self.repo = repository.split("/", 1)
        self.path = path.lstrip("/")
        self.lock_path = f"{self.path}.lock"
        self.branch = branch
        self._state_sha: str | None = None
        self._lock_sha: str | None = None

    def _contents_url(self, file_path: str) -> str:
        return f"/repos/{self.owner}/{self.repo}/contents/{file_path}"

    async def read(self) -> StateFile:
        try:
            data = await self.client.rest_request(
                "GET", self._contents_url(self.path), params={"ref": self.branch}
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                self._state_sha = None
                return StateFile()
            raise StateBackendError(f"Failed to read GitHub state: {exc}") from exc

        self._state_sha = data.get("sha")
        raw_b64 = str(data.get("content", "")).replace("\n", "")
        raw_json = b64decode(raw_b64).decode("utf-8")
        return StateFile.model_validate_json(raw_json)

    async def write(self, state: StateFile) -> None:
        # Refresh SHA if unknown so updates succeed cleanly
        if self._state_sha is None:
            try:
                existing = await self.client.rest_request(
                    "GET", self._contents_url(self.path), params={"ref": self.branch}
                )
                self._state_sha = existing.get("sha")
            except GitHubAPIError as exc:
                if exc.status_code != 404:
                    raise StateBackendError(f"Failed to check GitHub state: {exc}") from exc

        payload_json = state.sanitized().model_dump_json(indent=2) + "\n"
        body: dict[str, object] = {
            "message": f"gh-iac: update state ({state.project or 'default'})",
            "content": b64encode(payload_json.encode("utf-8")).decode("ascii"),
            "branch": self.branch,
        }
        if self._state_sha is not None:
            body["sha"] = self._state_sha

        resp = await self.client.rest_request("PUT", self._contents_url(self.path), json=body)
        content_meta = resp.get("content") if isinstance(resp, dict) else None
        if isinstance(content_meta, dict) and content_meta.get("sha"):
            self._state_sha = str(content_meta["sha"])

    async def lock(self, holder: str = "gh-iac") -> None:
        # Check if lockfile already exists
        try:
            existing = await self.client.rest_request(
                "GET", self._contents_url(self.lock_path), params={"ref": self.branch}
            )
            raw = b64decode(str(existing.get("content", "")).replace("\n", "")).decode("utf-8")
            raise StateLockError(f"GitHub state lock '{self.lock_path}' is already held: {raw}")
        except GitHubAPIError as exc:
            if exc.status_code != 404:
                raise StateBackendError(f"Failed to inspect GitHub state lock: {exc}") from exc

        lock_info = json.dumps(
            {
                "holder": holder,
                "pid": os.getpid(),
                "acquired_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        try:
            resp = await self.client.rest_request(
                "PUT",
                self._contents_url(self.lock_path),
                json={
                    "message": f"gh-iac: lock state ({holder})",
                    "content": b64encode(lock_info.encode("utf-8")).decode("ascii"),
                    "branch": self.branch,
                },
            )
        except GitHubAPIError as exc:
            if exc.status_code in {409, 422}:
                raise StateLockError(
                    f"GitHub state lock '{self.lock_path}' was acquired concurrently."
                ) from exc
            raise StateBackendError(f"Failed to acquire GitHub state lock: {exc}") from exc

        content_meta = resp.get("content") if isinstance(resp, dict) else None
        if isinstance(content_meta, dict) and content_meta.get("sha"):
            self._lock_sha = str(content_meta["sha"])

    async def unlock(self) -> None:
        sha = self._lock_sha
        if sha is None:
            try:
                existing = await self.client.rest_request(
                    "GET", self._contents_url(self.lock_path), params={"ref": self.branch}
                )
                sha = existing.get("sha")
            except GitHubAPIError as exc:
                if exc.status_code == 404:
                    return
                raise
        if sha is None:
            return
        await self.client.rest_request(
            "DELETE",
            self._contents_url(self.lock_path),
            json={
                "message": "gh-iac: unlock state",
                "sha": sha,
                "branch": self.branch,
            },
        )
        self._lock_sha = None

    @asynccontextmanager
    async def locked(self, holder: str = "gh-iac") -> AsyncIterator[None]:
        await self.lock(holder=holder)
        try:
            yield
        finally:
            await self.unlock()

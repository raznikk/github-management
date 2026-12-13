"""Repository Webhooks & Deploy Keys providers.

REST fallback: GitHub's GraphQL API does not expose repository webhook or
deploy key CRUD operations.
"""

from __future__ import annotations

import os
from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.core.secrets import MASKED_VALUE
from gh_iac.providers.base import RemoteResource


class RepositoryWebhookProvider:
    """Manages Repository Webhooks (`/repos/{owner}/{repo}/hooks`) with HMAC secret masking."""

    kind: ResourceKind = "repository_webhook"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        hid = data["id"]
        cfg = dict(data.get("config") or {})
        return RemoteResource(
            remote_id=f"{repo}#{hid}",
            node_id=None,
            attributes={
                "repository": repo,
                "url": cfg.get("url", ""),
                "content_type": cfg.get("content_type", "json"),
                "active": data.get("active", True),
                "events": list(data.get("events", ["push"])),
                "secret": MASKED_VALUE if "secret" in cfg else None,
            },
        )

    def _build_payload(self, spec: ResourceSpec) -> dict[str, Any]:
        cfg: dict[str, Any] = {
            "url": str(spec.attributes["url"]),
            "content_type": str(spec.attributes.get("content_type", "json")),
        }
        secret_from = spec.attributes.get("secret_from")
        if isinstance(secret_from, str) and secret_from.startswith("env:"):
            env_var = secret_from.removeprefix("env:")
            secret_val = os.environ.get(env_var)
            if not secret_val:
                raise ValueError(
                    f"Webhook '{spec.resource_id}' references missing env var '{env_var}'."
                )
            cfg["secret"] = secret_val
        return {
            "name": "web",
            "active": bool(spec.attributes.get("active", True)),
            "events": list(spec.attributes.get("events", ["push"])),
            "config": cfg,
        }

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        repo = str(spec.attributes["repository"])
        owner, name = repo.split("/", 1)
        target_url = str(spec.attributes["url"])
        try:
            hooks: list[dict[str, Any]] = await self.client.rest_request(
                "GET", f"/repos/{owner}/{name}/hooks"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        for hook in hooks:
            if (hook.get("config") or {}).get("url") == target_url:
                return self._from_rest(repo, hook)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        repo = str(spec.attributes["repository"])
        owner, name = repo.split("/", 1)
        data = await self.client.rest_request(
            "POST", f"/repos/{owner}/{name}/hooks", json=self._build_payload(spec)
        )
        return self._from_rest(repo, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        repo, hid = current.remote_id.split("#", 1)
        owner, name = repo.split("/", 1)
        data = await self.client.rest_request(
            "PATCH", f"/repos/{owner}/{name}/hooks/{hid}", json=self._build_payload(spec)
        )
        return self._from_rest(repo, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        repo, hid = current.remote_id.split("#", 1)
        owner, name = repo.split("/", 1)
        await self.client.rest_request("DELETE", f"/repos/{owner}/{name}/hooks/{hid}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "#" not in identifier or "/" not in identifier:
            raise ValueError("Repository webhook identifier must be '<owner>/<repo>#<hook_id>'.")
        repo, hid = identifier.split("#", 1)
        owner, name = repo.split("/", 1)
        try:
            data = await self.client.rest_request("GET", f"/repos/{owner}/{name}/hooks/{hid}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(repo, data)


class RepositoryDeployKeyProvider:
    """Manages Repository SSH Deploy Keys (`/repos/{owner}/{repo}/keys`)."""

    kind: ResourceKind = "repository_deploy_key"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        kid = data["id"]
        return RemoteResource(
            remote_id=f"{repo}#{kid}",
            node_id=None,
            attributes={
                "repository": repo,
                "title": data.get("title", ""),
                "key": data.get("key", ""),
                "read_only": bool(data.get("read_only", True)),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        repo = str(spec.attributes["repository"])
        owner, name = repo.split("/", 1)
        title = str(spec.attributes.get("title", spec.key))
        try:
            keys: list[dict[str, Any]] = await self.client.rest_request(
                "GET", f"/repos/{owner}/{name}/keys"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        for k in keys:
            if k.get("title") == title:
                return self._from_rest(repo, k)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        repo = str(spec.attributes["repository"])
        owner, name = repo.split("/", 1)
        payload = {
            "title": str(spec.attributes.get("title", spec.key)),
            "key": str(spec.attributes["key"]),
            "read_only": bool(spec.attributes.get("read_only", True)),
        }
        data = await self.client.rest_request("POST", f"/repos/{owner}/{name}/keys", json=payload)
        return self._from_rest(repo, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        # Deploy keys are immutable in GitHub; recreate cleanly on update.
        await self.delete(spec, current)
        return await self.create(spec)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        repo, kid = current.remote_id.split("#", 1)
        owner, name = repo.split("/", 1)
        await self.client.rest_request("DELETE", f"/repos/{owner}/{name}/keys/{kid}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "#" not in identifier or "/" not in identifier:
            raise ValueError("Deploy key identifier must be '<owner>/<repo>#<key_id>'.")
        repo, kid = identifier.split("#", 1)
        owner, name = repo.split("/", 1)
        try:
            data = await self.client.rest_request("GET", f"/repos/{owner}/{name}/keys/{kid}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(repo, data)

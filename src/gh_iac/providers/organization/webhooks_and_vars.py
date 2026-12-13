"""GitHub Organization Webhooks & Actions Variables providers.

REST fallback: GitHub's GraphQL API does not expose Organization Webhook or
Organization Actions Variable CRUD operations.
"""

from __future__ import annotations

import os
from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.core.secrets import MASKED_VALUE
from gh_iac.providers.base import RemoteResource


class OrganizationWebhookProvider:
    """Manages Organization Webhooks (`/orgs/{org}/hooks`) with HMAC secret masking."""

    kind: ResourceKind = "organization_webhook"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, org: str, data: dict[str, Any]) -> RemoteResource:
        hid = data["id"]
        cfg = dict(data.get("config") or {})
        if "secret" in cfg:
            cfg["secret"] = MASKED_VALUE
        return RemoteResource(
            remote_id=f"{org}#{hid}",
            node_id=None,
            attributes={
                "org": org,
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
        org = str(spec.attributes["org"])
        target_url = str(spec.attributes["url"])
        try:
            hooks: list[dict[str, Any]] = await self.client.rest_request(
                "GET", f"/orgs/{org}/hooks"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        for hook in hooks:
            if (hook.get("config") or {}).get("url") == target_url:
                return self._from_rest(org, hook)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        org = str(spec.attributes["org"])
        data = await self.client.rest_request(
            "POST", f"/orgs/{org}/hooks", json=self._build_payload(spec)
        )
        return self._from_rest(org, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        org, hid = current.remote_id.split("#", 1)
        data = await self.client.rest_request(
            "PATCH", f"/orgs/{org}/hooks/{hid}", json=self._build_payload(spec)
        )
        return self._from_rest(org, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        org, hid = current.remote_id.split("#", 1)
        await self.client.rest_request("DELETE", f"/orgs/{org}/hooks/{hid}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "#" not in identifier:
            raise ValueError("Organization webhook identifier must be '<org>#<hook_id>'.")
        org, hid = identifier.split("#", 1)
        try:
            data = await self.client.rest_request("GET", f"/orgs/{org}/hooks/{hid}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(org, data)


class OrganizationVariableProvider:
    """Manages Organization Actions Variables (`/orgs/{org}/actions/variables`)."""

    kind: ResourceKind = "organization_variable"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, org: str, data: dict[str, Any]) -> RemoteResource:
        name = str(data["name"])
        return RemoteResource(
            remote_id=f"{org}/{name}",
            node_id=None,
            attributes={
                "org": org,
                "name": name,
                "value": str(data.get("value", "")),
                "visibility": str(data.get("visibility", "private")),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        org = str(spec.attributes["org"])
        name = str(spec.attributes.get("name", spec.key))
        return await self.import_resource(f"{org}/{name}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        org = str(spec.attributes["org"])
        payload = {
            "name": str(spec.attributes.get("name", spec.key)),
            "value": str(spec.attributes["value"]),
            "visibility": str(spec.attributes.get("visibility", "private")),
        }
        data = await self.client.rest_request(
            "POST", f"/orgs/{org}/actions/variables", json=payload
        )
        return self._from_rest(org, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        org, name = current.remote_id.split("/", 1)
        payload = {
            "value": str(spec.attributes["value"]),
            "visibility": str(spec.attributes.get("visibility", "private")),
        }
        await self.client.rest_request(
            "PATCH", f"/orgs/{org}/actions/variables/{name}", json=payload
        )
        return self._from_rest(org, {"name": name, **payload})

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        org, name = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/orgs/{org}/actions/variables/{name}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("Organization variable identifier must be '<org>/<var_name>'.")
        org, name = identifier.split("/", 1)
        try:
            data = await self.client.rest_request(
                "GET", f"/orgs/{org}/actions/variables/{name}"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(org, data)

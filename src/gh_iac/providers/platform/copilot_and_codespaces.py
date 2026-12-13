"""GitHub Copilot Enterprise & Codespaces Organization Policy providers.

REST fallback: GitHub's GraphQL API does not expose Copilot billing/policy or
Codespaces org access policy mutations.
"""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource


class CopilotEnterprisePolicyProvider:
    """Manages Enterprise GitHub Copilot policies (`/enterprises/{slug}/copilot/billing`)."""

    kind: ResourceKind = "copilot_enterprise_policy"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, enterprise: str, data: dict[str, Any]) -> RemoteResource:
        return RemoteResource(
            remote_id=enterprise,
            node_id=None,
            attributes={
                "enterprise": enterprise,
                "seat_management_setting": data.get("seat_management_setting"),
                "public_code_suggestions": data.get("public_code_suggestions"),
                "ide_chat": data.get("ide_chat"),
                "cli": data.get("cli"),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        return await self.import_resource(str(spec.attributes["enterprise"]))

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        return await self._apply(spec)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self._apply(spec)

    async def _apply(self, spec: ResourceSpec) -> RemoteResource:
        enterprise = str(spec.attributes["enterprise"])
        payload = {
            k: spec.attributes[k]
            for k in ("seat_management_setting", "public_code_suggestions", "ide_chat", "cli")
            if k in spec.attributes
        }
        data = await self.client.rest_request(
            "PUT", f"/enterprises/{enterprise}/copilot/billing", json=payload
        )
        return self._from_rest(enterprise, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = (spec, current)
        raise NotImplementedError("Copilot enterprise policy cannot be deleted; disable instead.")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        try:
            data = await self.client.rest_request(
                "GET", f"/enterprises/{identifier}/copilot/billing"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(identifier, data)


class CodespacesPolicyProvider:
    """Manages Organization Codespaces access policies (`/orgs/{org}/codespaces/access`)."""

    kind: ResourceKind = "codespaces_policy"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, org: str, data: dict[str, Any]) -> RemoteResource:
        return RemoteResource(
            remote_id=org,
            node_id=None,
            attributes={
                "org": org,
                "visibility": data.get("visibility"),
                "idle_timeout_minutes": data.get("idle_timeout_minutes"),
                "retention_period_minutes": data.get("retention_period_minutes"),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        return await self.import_resource(str(spec.attributes["org"]))

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        return await self._apply(spec)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self._apply(spec)

    async def _apply(self, spec: ResourceSpec) -> RemoteResource:
        org = str(spec.attributes["org"])
        payload = {
            k: spec.attributes[k]
            for k in ("visibility", "idle_timeout_minutes", "retention_period_minutes")
            if k in spec.attributes
        }
        data = await self.client.rest_request(
            "PUT", f"/orgs/{org}/codespaces/access", json=payload
        )
        return self._from_rest(org, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = (spec, current)
        raise NotImplementedError("Codespaces policy cannot be deleted; disable instead.")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        try:
            data = await self.client.rest_request("GET", f"/orgs/{identifier}/codespaces/access")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(identifier, data)

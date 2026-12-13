"""GitHub Organization resource provider."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_UPDATABLE_FIELDS = {
    "name",
    "description",
    "email",
    "default_repository_permission",
    "members_can_create_repositories",
    "members_can_create_public_repositories",
    "members_can_create_private_repositories",
}


class OrganizationProvider:
    """Manages GitHub Organization settings and policies."""

    kind: ResourceKind = "organization"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _org_login(self, spec: ResourceSpec) -> str:
        return str(spec.attributes.get("login") or spec.attributes.get("name") or spec.key)

    def _to_remote(self, data: dict[str, Any]) -> RemoteResource:
        login = str(data["login"])
        return RemoteResource(
            remote_id=login,
            node_id=data.get("node_id"),
            attributes={
                "login": login,
                "name": data.get("name"),
                "description": data.get("description"),
                "email": data.get("email"),
                "two_factor_requirement_enabled": data.get("two_factor_requirement_enabled"),
                "default_repository_permission": data.get("default_repository_permission"),
                "members_can_create_repositories": data.get("members_can_create_repositories"),
                "members_can_create_public_repositories": data.get(
                    "members_can_create_public_repositories"
                ),
                "members_can_create_private_repositories": data.get(
                    "members_can_create_private_repositories"
                ),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        return await self.import_resource(self._org_login(spec))

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        raise NotImplementedError(
            "Creating a top-level GitHub Organization requires Enterprise Admin GraphQL "
            "(tracked in Issue #12). Manage existing organizations via PATCH or import."
        )

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        login = current.remote_id
        payload = {k: v for k, v in spec.attributes.items() if k in _UPDATABLE_FIELDS}
        data = await self.client.rest_request("PATCH", f"/orgs/{login}", json=payload)
        return self._to_remote(data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = (spec, current)
        raise NotImplementedError("Organization deletion is intentionally unsupported for safety.")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        try:
            data = await self.client.rest_request("GET", f"/orgs/{identifier}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._to_remote(data)

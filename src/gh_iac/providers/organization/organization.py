"""GitHub Organization resource provider (GraphQL-first, REST-fallback for updates)."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_ORG_QUERY = """
query GetOrganization($login: String!) {
  organization(login: $login) {
    id
    databaseId
    login
    name
    description
    email
    requiresTwoFactorAuthentication
  }
  rateLimit { limit remaining cost }
}
"""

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
    """Manages GitHub Organization settings and policies (GraphQL reads, REST PATCH updates)."""

    kind: ResourceKind = "organization"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _org_login(self, spec: ResourceSpec) -> str:
        return str(spec.attributes.get("login") or spec.attributes.get("name") or spec.key)

    def _from_graphql(self, data: dict[str, Any]) -> RemoteResource:
        login = str(data["login"])
        return RemoteResource(
            remote_id=login,
            node_id=data.get("id"),
            attributes={
                "login": login,
                "name": data.get("name"),
                "description": data.get("description"),
                "email": data.get("email"),
                "two_factor_requirement_enabled": data.get("requiresTwoFactorAuthentication"),
            },
        )

    def _from_rest(self, data: dict[str, Any]) -> RemoteResource:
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
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        return await self.import_resource(self._org_login(spec))

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        _ = spec
        raise NotImplementedError(
            "Creating a top-level GitHub Organization requires Enterprise Admin GraphQL "
            "(tracked in Issue #12). Manage existing organizations via PATCH or import."
        )

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        # REST fallback: GitHub GraphQL does not expose a general updateOrganization mutation.
        login = current.remote_id
        payload = {k: v for k, v in spec.attributes.items() if k in _UPDATABLE_FIELDS}
        data = await self.client.rest_request("PATCH", f"/orgs/{login}", json=payload)
        return self._from_rest(data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = (spec, current)
        raise NotImplementedError("Organization deletion is intentionally unsupported for safety.")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        data = await self.client.graphql(_GET_ORG_QUERY, variables={"login": identifier})
        org = data.get("organization")
        if org is None:
            return None
        return self._from_graphql(org)

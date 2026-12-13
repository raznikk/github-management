"""Custom Repository Roles & GHAS Security Analysis providers.

REST fallback: GitHub's GraphQL API does not expose Custom Repository Role CRUD
or repository `security_and_analysis` toggles.
"""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource


class CustomRepositoryRoleProvider:
    """Manages Organization Custom Repository Roles (`/orgs/{org}/custom-repository-roles`)."""

    kind: ResourceKind = "custom_repository_role"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, org: str, data: dict[str, Any]) -> RemoteResource:
        rid = data["id"]
        return RemoteResource(
            remote_id=f"{org}#{rid}",
            node_id=None,
            attributes={
                "org": org,
                "name": data.get("name", ""),
                "description": data.get("description", ""),
                "base_role": data.get("base_role", "read"),
                "permissions": list(data.get("permissions", [])),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        org = str(spec.attributes["org"])
        name = str(spec.attributes.get("name", spec.key))
        try:
            payload = await self.client.rest_request(
                "GET", f"/orgs/{org}/custom-repository-roles"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        for role in payload.get("custom_roles", []):
            if role.get("name") == name:
                return self._from_rest(org, role)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        org = str(spec.attributes["org"])
        payload = {
            "name": spec.attributes.get("name", spec.key),
            "description": spec.attributes.get("description", ""),
            "base_role": spec.attributes.get("base_role", "read"),
            "permissions": list(spec.attributes.get("permissions", [])),
        }
        data = await self.client.rest_request(
            "POST", f"/orgs/{org}/custom-repository-roles", json=payload
        )
        return self._from_rest(org, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        org, rid = current.remote_id.split("#", 1)
        payload = {
            "name": spec.attributes.get("name", spec.key),
            "description": spec.attributes.get("description", ""),
            "base_role": spec.attributes.get("base_role", "read"),
            "permissions": list(spec.attributes.get("permissions", [])),
        }
        data = await self.client.rest_request(
            "PATCH", f"/orgs/{org}/custom-repository-roles/{rid}", json=payload
        )
        return self._from_rest(org, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        org, rid = current.remote_id.split("#", 1)
        await self.client.rest_request("DELETE", f"/orgs/{org}/custom-repository-roles/{rid}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "#" not in identifier:
            raise ValueError("Custom role identifier must be '<org>#<role_id>'.")
        org, rid = identifier.split("#", 1)
        try:
            data = await self.client.rest_request(
                "GET", f"/orgs/{org}/custom-repository-roles/{rid}"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(org, data)


class SecurityAnalysisProvider:
    """Manages GHAS, Secret Scanning, and Push Protection settings on a repository."""

    kind: ResourceKind = "security_analysis"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        sa = data.get("security_and_analysis") or {}
        return RemoteResource(
            remote_id=repo,
            node_id=data.get("node_id"),
            attributes={
                "repository": repo,
                "advanced_security": (sa.get("advanced_security") or {}).get("status", "disabled"),
                "secret_scanning": (sa.get("secret_scanning") or {}).get("status", "disabled"),
                "secret_scanning_push_protection": (
                    sa.get("secret_scanning_push_protection") or {}
                ).get("status", "disabled"),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        return await self.import_resource(str(spec.attributes["repository"]))

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        return await self._apply_settings(spec)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self._apply_settings(spec)

    async def _apply_settings(self, spec: ResourceSpec) -> RemoteResource:
        repo = str(spec.attributes["repository"])
        owner, name = repo.split("/", 1)
        sa: dict[str, dict[str, str]] = {}
        for key in ("advanced_security", "secret_scanning", "secret_scanning_push_protection"):
            if key in spec.attributes:
                sa[key] = {"status": str(spec.attributes[key])}
        data = await self.client.rest_request(
            "PATCH", f"/repos/{owner}/{name}", json={"security_and_analysis": sa}
        )
        return self._from_rest(repo, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = (spec, current)
        raise NotImplementedError("Security analysis settings cannot be deleted; disable instead.")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("Security analysis identifier must be '<owner>/<repo>'.")
        owner, name = identifier.split("/", 1)
        try:
            data = await self.client.rest_request("GET", f"/repos/{owner}/{name}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(identifier, data)

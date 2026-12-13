"""GitHub App Installation providers for Organizations and Enterprises.

REST fallback: GitHub's GraphQL API exposes read-only `app` metadata, while
installation management (install/update repo selection/uninstall) is REST-only.
"""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource


class OrganizationAppInstallationProvider:
    """Manages GitHub App installations in an Organization (`/orgs/{org}/installations`)."""

    kind: ResourceKind = "organization_app_installation"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, org: str, data: dict[str, Any]) -> RemoteResource:
        iid = data["id"]
        return RemoteResource(
            remote_id=f"{org}#{iid}",
            node_id=None,
            attributes={
                "org": org,
                "app_slug": data.get("app_slug", ""),
                "client_id": data.get("client_id", ""),
                "repository_selection": data.get("repository_selection", "selected"),
                "repositories": list(data.get("repositories", [])),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        org = str(spec.attributes["org"])
        app_slug = str(spec.attributes.get("app_slug", spec.key))
        try:
            payload = await self.client.rest_request("GET", f"/orgs/{org}/installations")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        for inst in payload.get("installations", []):
            if inst.get("app_slug") == app_slug:
                return self._from_rest(org, inst)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        org = str(spec.attributes["org"])
        payload = {
            "app_slug": str(spec.attributes.get("app_slug", spec.key)),
            "client_id": str(spec.attributes.get("client_id", "")),
            "repository_selection": str(spec.attributes.get("repository_selection", "selected")),
            "repositories": list(spec.attributes.get("repositories", [])),
        }
        data = await self.client.rest_request("POST", f"/orgs/{org}/installations", json=payload)
        return self._from_rest(org, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        org, iid = current.remote_id.split("#", 1)
        payload = {
            "repository_selection": str(spec.attributes.get("repository_selection", "selected")),
            "repositories": list(spec.attributes.get("repositories", [])),
        }
        data = await self.client.rest_request(
            "PATCH", f"/orgs/{org}/installations/{iid}", json=payload
        )
        return self._from_rest(org, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        org, iid = current.remote_id.split("#", 1)
        await self.client.rest_request("DELETE", f"/orgs/{org}/installations/{iid}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "#" not in identifier:
            raise ValueError("Org app installation identifier must be '<org>#<installation_id>'.")
        org, iid = identifier.split("#", 1)
        try:
            data = await self.client.rest_request("GET", f"/orgs/{org}/installations/{iid}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(org, data)


class EnterpriseAppInstallationProvider:
    """Manages Enterprise-driven GitHub App installations on target organizations."""

    kind: ResourceKind = "enterprise_app_installation"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _base_url(self, enterprise: str, org: str) -> str:
        return f"/enterprises/{enterprise}/apps/organizations/{org}/installations"

    def _from_rest(self, enterprise: str, org: str, data: dict[str, Any]) -> RemoteResource:
        iid = data["id"]
        return RemoteResource(
            remote_id=f"{enterprise}/{org}#{iid}",
            node_id=None,
            attributes={
                "enterprise": enterprise,
                "org": org,
                "app_slug": data.get("app_slug", ""),
                "client_id": data.get("client_id", ""),
                "repository_selection": data.get("repository_selection", "selected"),
                "repositories": list(data.get("repositories", [])),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        enterprise = str(spec.attributes["enterprise"])
        org = str(spec.attributes["org"])
        app_slug = str(spec.attributes.get("app_slug", spec.key))
        try:
            payload = await self.client.rest_request("GET", self._base_url(enterprise, org))
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        for inst in payload.get("installations", []):
            if inst.get("app_slug") == app_slug:
                return self._from_rest(enterprise, org, inst)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        enterprise = str(spec.attributes["enterprise"])
        org = str(spec.attributes["org"])
        payload = {
            "app_slug": str(spec.attributes.get("app_slug", spec.key)),
            "client_id": str(spec.attributes.get("client_id", "")),
            "repository_selection": str(spec.attributes.get("repository_selection", "selected")),
            "repositories": list(spec.attributes.get("repositories", [])),
        }
        data = await self.client.rest_request(
            "POST", self._base_url(enterprise, org), json=payload
        )
        return self._from_rest(enterprise, org, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        scope, iid = current.remote_id.split("#", 1)
        enterprise, org = scope.split("/", 1)
        payload = {
            "repository_selection": str(spec.attributes.get("repository_selection", "selected")),
            "repositories": list(spec.attributes.get("repositories", [])),
        }
        data = await self.client.rest_request(
            "PATCH", f"{self._base_url(enterprise, org)}/{iid}", json=payload
        )
        return self._from_rest(enterprise, org, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        scope, iid = current.remote_id.split("#", 1)
        enterprise, org = scope.split("/", 1)
        await self.client.rest_request("DELETE", f"{self._base_url(enterprise, org)}/{iid}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "#" not in identifier or "/" not in identifier:
            raise ValueError(
                "Enterprise app installation identifier must be '<enterprise>/<org>#<id>'."
            )
        scope, iid = identifier.split("#", 1)
        enterprise, org = scope.split("/", 1)
        try:
            data = await self.client.rest_request(
                "GET", f"{self._base_url(enterprise, org)}/{iid}"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(enterprise, org, data)

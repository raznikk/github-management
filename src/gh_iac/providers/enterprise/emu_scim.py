"""EMU SCIM 2.0 & External Group Mapping providers.

REST/SCIM fallback: GitHub's GraphQL API does not expose SCIM 2.0 provisioning
or IdP-to-Team external group link mutations.
"""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource


class EMUSCIMUserProvider:
    """Manages EMU SCIM 2.0 Users (`/scim/v2/enterprises/{enterprise}/Users`)."""

    kind: ResourceKind = "emu_scim_user"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_scim(self, enterprise: str, data: dict[str, Any]) -> RemoteResource:
        uid = str(data["id"])
        return RemoteResource(
            remote_id=f"{enterprise}/{uid}",
            node_id=uid,
            attributes={
                "enterprise": enterprise,
                "user_name": data.get("userName", ""),
                "display_name": data.get("displayName", ""),
                "active": data.get("active", True),
                "emails": data.get("emails", []),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        enterprise = str(spec.attributes["enterprise"])
        user_name = str(spec.attributes["user_name"])
        try:
            payload = await self.client.rest_request(
                "GET", f"/scim/v2/enterprises/{enterprise}/Users"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        for item in payload.get("Resources", []):
            if item.get("userName") == user_name:
                return self._from_scim(enterprise, item)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        enterprise = str(spec.attributes["enterprise"])
        body = {
            "userName": spec.attributes["user_name"],
            "displayName": spec.attributes.get("display_name", spec.attributes["user_name"]),
            "active": spec.attributes.get("active", True),
            "emails": spec.attributes.get("emails", []),
        }
        data = await self.client.rest_request(
            "POST", f"/scim/v2/enterprises/{enterprise}/Users", json=body
        )
        return self._from_scim(enterprise, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        enterprise, uid = current.remote_id.split("/", 1)
        body = {
            "userName": spec.attributes["user_name"],
            "displayName": spec.attributes.get("display_name", spec.attributes["user_name"]),
            "active": spec.attributes.get("active", True),
            "emails": spec.attributes.get("emails", []),
        }
        data = await self.client.rest_request(
            "PUT", f"/scim/v2/enterprises/{enterprise}/Users/{uid}", json=body
        )
        return self._from_scim(enterprise, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        enterprise, uid = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/scim/v2/enterprises/{enterprise}/Users/{uid}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("SCIM user identifier must be in '<enterprise>/<scim_id>' format.")
        enterprise, uid = identifier.split("/", 1)
        try:
            data = await self.client.rest_request(
                "GET", f"/scim/v2/enterprises/{enterprise}/Users/{uid}"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_scim(enterprise, data)


class EMUExternalGroupProvider:
    """Manages EMU SCIM 2.0 External Groups (`/scim/v2/enterprises/{enterprise}/Groups`)."""

    kind: ResourceKind = "emu_external_group"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_scim(self, enterprise: str, data: dict[str, Any]) -> RemoteResource:
        gid = str(data["id"])
        return RemoteResource(
            remote_id=f"{enterprise}/{gid}",
            node_id=gid,
            attributes={
                "enterprise": enterprise,
                "display_name": data.get("displayName", ""),
                "members": data.get("members", []),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        enterprise = str(spec.attributes["enterprise"])
        display_name = str(spec.attributes["display_name"])
        try:
            payload = await self.client.rest_request(
                "GET", f"/scim/v2/enterprises/{enterprise}/Groups"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        for item in payload.get("Resources", []):
            if item.get("displayName") == display_name:
                return self._from_scim(enterprise, item)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        enterprise = str(spec.attributes["enterprise"])
        body = {
            "displayName": spec.attributes["display_name"],
            "members": spec.attributes.get("members", []),
        }
        data = await self.client.rest_request(
            "POST", f"/scim/v2/enterprises/{enterprise}/Groups", json=body
        )
        return self._from_scim(enterprise, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        enterprise, gid = current.remote_id.split("/", 1)
        body = {
            "displayName": spec.attributes["display_name"],
            "members": spec.attributes.get("members", []),
        }
        data = await self.client.rest_request(
            "PUT", f"/scim/v2/enterprises/{enterprise}/Groups/{gid}", json=body
        )
        return self._from_scim(enterprise, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        enterprise, gid = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/scim/v2/enterprises/{enterprise}/Groups/{gid}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("SCIM group identifier must be in '<enterprise>/<scim_id>' format.")
        enterprise, gid = identifier.split("/", 1)
        try:
            data = await self.client.rest_request(
                "GET", f"/scim/v2/enterprises/{enterprise}/Groups/{gid}"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_scim(enterprise, data)


class EMUTeamMappingProvider:
    """Links an IdP External Group to a GitHub Team (`/orgs/{org}/teams/{slug}/external-groups`)."""

    kind: ResourceKind = "emu_team_mapping"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, org: str, team_slug: str, group: dict[str, Any]) -> RemoteResource:
        return RemoteResource(
            remote_id=f"{org}/{team_slug}",
            node_id=None,
            attributes={
                "org": org,
                "team_slug": team_slug,
                "group_id": str(group.get("group_id", "")),
                "group_name": str(group.get("group_name", "")),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        org = str(spec.attributes["org"])
        team_slug = str(spec.attributes["team_slug"])
        return await self.import_resource(f"{org}/{team_slug}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        org = str(spec.attributes["org"])
        team_slug = str(spec.attributes["team_slug"])
        payload = {
            "group_id": str(spec.attributes["group_id"]),
            "group_name": str(spec.attributes.get("group_name", spec.attributes["group_id"])),
        }
        data = await self.client.rest_request(
            "PATCH", f"/orgs/{org}/teams/{team_slug}/external-groups", json=payload
        )
        return self._from_rest(org, team_slug, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self.create(spec)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        org, team_slug = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/orgs/{org}/teams/{team_slug}/external-groups")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("EMU team mapping identifier must be in '<org>/<team_slug>' format.")
        org, team_slug = identifier.split("/", 1)
        try:
            data = await self.client.rest_request(
                "GET", f"/orgs/{org}/teams/{team_slug}/external-groups"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        groups = data.get("groups", [])
        if not groups:
            return None
        return self._from_rest(org, team_slug, groups[0])

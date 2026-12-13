"""GitHub Organization Membership provider (GraphQL-first reads, REST-fallback writes)."""

from __future__ import annotations

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_ORG_MEMBERS_QUERY = """
query GetOrgMembers($login: String!) {
  organization(login: $login) {
    membersWithRole(first: 100) {
      edges {
        role
        node { login }
      }
    }
  }
  rateLimit { limit remaining cost }
}
"""


class OrganizationMemberProvider:
    """Manages GitHub Organization member/admin roles (GraphQL reads, REST writes)."""

    kind: ResourceKind = "organization_member"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        org = str(spec.attributes["org"])
        username = str(spec.attributes.get("username", spec.key))
        return await self.import_resource(f"{org}/{username}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        # REST fallback: GitHub GraphQL does not expose org membership role/invite mutations.
        org = str(spec.attributes["org"])
        username = str(spec.attributes.get("username", spec.key))
        role = str(spec.attributes.get("role", "member")).lower()
        data = await self.client.rest_request(
            "PUT", f"/orgs/{org}/memberships/{username}", json={"role": role}
        )
        return RemoteResource(
            remote_id=f"{org}/{username}",
            node_id=None,
            attributes={
                "org": org,
                "username": username,
                "role": str(data.get("role", role)).lower(),
            },
        )

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self.create(spec)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        org, username = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/orgs/{org}/memberships/{username}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("Organization member identifier must be '<org>/<username>'.")
        org, username = identifier.split("/", 1)
        data = await self.client.graphql(_GET_ORG_MEMBERS_QUERY, variables={"login": org})
        org_data = data.get("organization")
        if not isinstance(org_data, dict):
            return None
        for edge in org_data.get("membersWithRole", {}).get("edges", []):
            node = edge.get("node") or {}
            if node.get("login") == username:
                return RemoteResource(
                    remote_id=f"{org}/{username}",
                    node_id=None,
                    attributes={
                        "org": org,
                        "username": username,
                        "role": str(edge.get("role", "MEMBER")).lower(),
                    },
                )
        return None

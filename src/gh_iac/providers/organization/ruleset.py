"""GitHub Organization Ruleset provider (GraphQL-first reads, REST-fallback writes)."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_ORG_RULESETS_QUERY = """
query GetOrgRulesets($login: String!) {
  organization(login: $login) {
    rulesets(first: 100) {
      nodes {
        databaseId
        name
        target
        enforcement
        conditions
        rules
        bypassActors
      }
    }
  }
  rateLimit { limit remaining cost }
}
"""


class OrganizationRulesetProvider:
    """Manages Org-level Rulesets inherited across repositories (GraphQL reads, REST writes)."""

    kind: ResourceKind = "organization_ruleset"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_graphql(self, org: str, data: dict[str, Any]) -> RemoteResource:
        rs_id = data["databaseId"]
        return RemoteResource(
            remote_id=f"{org}#{rs_id}",
            node_id=None,
            attributes={
                "org": org,
                "name": data.get("name"),
                "target": str(data.get("target", "BRANCH")).lower(),
                "enforcement": str(data.get("enforcement", "ACTIVE")).lower(),
                "conditions": data.get("conditions", {}),
                "rules": data.get("rules", []),
                "bypass_actors": data.get("bypassActors", []),
            },
        )

    def _from_rest(self, org: str, data: dict[str, Any]) -> RemoteResource:
        rs_id = data["id"]
        return RemoteResource(
            remote_id=f"{org}#{rs_id}",
            node_id=None,
            attributes={
                "org": org,
                "name": data.get("name"),
                "target": data.get("target", "branch"),
                "enforcement": data.get("enforcement", "active"),
                "conditions": data.get("conditions", {}),
                "rules": data.get("rules", []),
                "bypass_actors": data.get("bypass_actors", []),
            },
        )

    def _build_payload(self, spec: ResourceSpec) -> dict[str, Any]:
        return {
            "name": spec.attributes.get("name", spec.key),
            "target": spec.attributes.get("target", "branch"),
            "enforcement": spec.attributes.get("enforcement", "active"),
            "conditions": spec.attributes.get("conditions", {}),
            "rules": spec.attributes.get("rules", []),
            "bypass_actors": spec.attributes.get("bypass_actors", []),
        }

    async def _list_graphql(self, org: str) -> list[dict[str, Any]]:
        data = await self.client.graphql(_GET_ORG_RULESETS_QUERY, variables={"login": org})
        org_data = data.get("organization")
        if not isinstance(org_data, dict):
            return []
        nodes: list[dict[str, Any]] = org_data.get("rulesets", {}).get("nodes", [])
        return nodes

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        org = str(spec.attributes["org"])
        name = str(spec.attributes.get("name", spec.key))
        for item in await self._list_graphql(org):
            if item.get("name") == name:
                return self._from_graphql(org, item)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        # REST fallback: GitHub Rulesets write API is REST-only.
        org = str(spec.attributes["org"])
        data = await self.client.rest_request(
            "POST", f"/orgs/{org}/rulesets", json=self._build_payload(spec)
        )
        return self._from_rest(org, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        org, rs_id = current.remote_id.split("#", 1)
        data = await self.client.rest_request(
            "PUT", f"/orgs/{org}/rulesets/{rs_id}", json=self._build_payload(spec)
        )
        return self._from_rest(org, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        org, rs_id = current.remote_id.split("#", 1)
        await self.client.rest_request("DELETE", f"/orgs/{org}/rulesets/{rs_id}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        """Import by `<org>#<ruleset_id>` or `<org>:<ruleset_name>`."""
        if "#" in identifier:
            org, rs_id = identifier.split("#", 1)
            for item in await self._list_graphql(org):
                if str(item.get("databaseId")) == rs_id:
                    return self._from_graphql(org, item)
            return None
        if ":" in identifier:
            org, rs_name = identifier.split(":", 1)
            for item in await self._list_graphql(org):
                if item.get("name") == rs_name:
                    return self._from_graphql(org, item)
            return None
        raise ValueError("Org ruleset identifier must be '<org>#<id>' or '<org>:<name>'.")

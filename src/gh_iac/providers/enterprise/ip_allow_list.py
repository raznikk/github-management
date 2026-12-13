"""GitHub Enterprise IP Allow List Entry provider (100% GraphQL Enterprise Admin API)."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_IP_ALLOW_LIST_QUERY = """
query GetEnterpriseIpAllowList($slug: String!) {
  enterprise(slug: $slug) {
    id
    slug
    ownerInfo {
      ipAllowListEntries(first: 100) {
        nodes {
          id
          allowListValue
          name
          isActive
        }
      }
    }
  }
  rateLimit { limit remaining cost }
}
"""

_CREATE_ENTRY_MUTATION = """
mutation CreateIpAllowListEntry($input: CreateIpAllowListEntryInput!) {
  createIpAllowListEntry(input: $input) {
    ipAllowListEntry { id allowListValue name isActive }
  }
  rateLimit { limit remaining cost }
}
"""

_UPDATE_ENTRY_MUTATION = """
mutation UpdateIpAllowListEntry($input: UpdateIpAllowListEntryInput!) {
  updateIpAllowListEntry(input: $input) {
    ipAllowListEntry { id allowListValue name isActive }
  }
  rateLimit { limit remaining cost }
}
"""

_DELETE_ENTRY_MUTATION = """
mutation DeleteIpAllowListEntry($input: DeleteIpAllowListEntryInput!) {
  deleteIpAllowListEntry(input: $input) {
    ipAllowListEntry { id }
  }
  rateLimit { limit remaining cost }
}
"""


class EnterpriseIPAllowListProvider:
    """Manages Enterprise IP allow list CIDR entries via Enterprise Admin GraphQL."""

    kind: ResourceKind = "enterprise_ip_allow_list"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_graphql(self, enterprise: str, entry: dict[str, Any]) -> RemoteResource:
        entry_id = str(entry["id"])
        return RemoteResource(
            remote_id=f"{enterprise}#{entry_id}",
            node_id=entry_id,
            attributes={
                "enterprise": enterprise,
                "name": entry.get("name", ""),
                "allow_list_value": entry.get("allowListValue", ""),
                "is_active": entry.get("isActive", True),
            },
        )

    async def _fetch_enterprise(self, slug: str) -> dict[str, Any] | None:
        data = await self.client.graphql(_GET_IP_ALLOW_LIST_QUERY, variables={"slug": slug})
        ent = data.get("enterprise")
        return ent if isinstance(ent, dict) else None

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        enterprise = str(spec.attributes["enterprise"])
        target_name = str(spec.attributes.get("name", spec.key))
        target_cidr = spec.attributes.get("allow_list_value")
        ent = await self._fetch_enterprise(enterprise)
        if ent is None:
            return None
        nodes: list[dict[str, Any]] = (
            (ent.get("ownerInfo") or {}).get("ipAllowListEntries", {}).get("nodes", [])
        )
        for node in nodes:
            if node.get("name") == target_name or (
                target_cidr is not None and node.get("allowListValue") == target_cidr
            ):
                return self._from_graphql(enterprise, node)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        enterprise = str(spec.attributes["enterprise"])
        ent = await self._fetch_enterprise(enterprise)
        if ent is None:
            raise ValueError(f"Enterprise '{enterprise}' not found.")
        res = await self.client.graphql(
            _CREATE_ENTRY_MUTATION,
            variables={
                "input": {
                    "ownerId": ent["id"],
                    "allowListValue": str(spec.attributes["allow_list_value"]),
                    "name": str(spec.attributes.get("name", spec.key)),
                    "isActive": bool(spec.attributes.get("is_active", True)),
                }
            },
        )
        return self._from_graphql(enterprise, res["createIpAllowListEntry"]["ipAllowListEntry"])

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        enterprise = current.remote_id.split("#", 1)[0]
        res = await self.client.graphql(
            _UPDATE_ENTRY_MUTATION,
            variables={
                "input": {
                    "ipAllowListEntryId": current.node_id,
                    "allowListValue": str(spec.attributes["allow_list_value"]),
                    "name": str(spec.attributes.get("name", spec.key)),
                    "isActive": bool(spec.attributes.get("is_active", True)),
                }
            },
        )
        return self._from_graphql(enterprise, res["updateIpAllowListEntry"]["ipAllowListEntry"])

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        await self.client.graphql(
            _DELETE_ENTRY_MUTATION,
            variables={"input": {"ipAllowListEntryId": current.node_id}},
        )

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        """Import by `<enterprise>#<entry_id>` or `<enterprise>:<entry_name>`."""
        if "#" in identifier:
            enterprise, entry_id = identifier.split("#", 1)
            ent = await self._fetch_enterprise(enterprise)
            if ent is None:
                return None
            for node in (ent.get("ownerInfo") or {}).get("ipAllowListEntries", {}).get("nodes", []):
                if node.get("id") == entry_id:
                    return self._from_graphql(enterprise, node)
            return None

        if ":" in identifier:
            enterprise, name = identifier.split(":", 1)
            ent = await self._fetch_enterprise(enterprise)
            if ent is None:
                return None
            for node in (ent.get("ownerInfo") or {}).get("ipAllowListEntries", {}).get("nodes", []):
                if node.get("name") == name:
                    return self._from_graphql(enterprise, node)
            return None

        raise ValueError(
            "Enterprise IP allow list identifier must be '<enterprise>#<id>' or '<enterprise>:<name>'."
        )

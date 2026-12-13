"""GitHub Enterprise Organization provider (100% GraphQL Enterprise Admin API)."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_ENTERPRISE_ORGS_QUERY = """
query GetEnterpriseOrganizations($slug: String!) {
  enterprise(slug: $slug) {
    id
    slug
    organizations(first: 100) {
      nodes {
        id
        databaseId
        login
        name
      }
    }
  }
  rateLimit { limit remaining cost }
}
"""

_CREATE_ENTERPRISE_ORG_MUTATION = """
mutation CreateEnterpriseOrganization($input: CreateEnterpriseOrganizationInput!) {
  createEnterpriseOrganization(input: $input) {
    organization {
      id
      databaseId
      login
      name
    }
  }
  rateLimit { limit remaining cost }
}
"""


class EnterpriseOrganizationProvider:
    """Provisions and tracks organizations under a GitHub Enterprise via GraphQL."""

    kind: ResourceKind = "enterprise_organization"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_graphql(self, enterprise: str, org: dict[str, Any]) -> RemoteResource:
        login = str(org["login"])
        return RemoteResource(
            remote_id=f"{enterprise}/{login}",
            node_id=org.get("id"),
            attributes={
                "enterprise": enterprise,
                "login": login,
                "profile_name": org.get("name", login),
            },
        )

    async def _fetch_enterprise(self, slug: str) -> dict[str, Any] | None:
        data = await self.client.graphql(_GET_ENTERPRISE_ORGS_QUERY, variables={"slug": slug})
        ent = data.get("enterprise")
        return ent if isinstance(ent, dict) else None

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        enterprise = str(spec.attributes["enterprise"])
        login = str(spec.attributes.get("login", spec.key))
        return await self.import_resource(f"{enterprise}/{login}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        enterprise = str(spec.attributes["enterprise"])
        login = str(spec.attributes.get("login", spec.key))
        ent = await self._fetch_enterprise(enterprise)
        if ent is None:
            raise ValueError(f"Enterprise '{enterprise}' not found.")

        res = await self.client.graphql(
            _CREATE_ENTERPRISE_ORG_MUTATION,
            variables={
                "input": {
                    "enterpriseId": ent["id"],
                    "login": login,
                    "profileName": str(spec.attributes.get("profile_name", login)),
                    "billingEmail": str(spec.attributes.get("billing_email", "")),
                    "adminLogins": list(spec.attributes.get("admin_logins", [])),
                }
            },
        )
        return self._from_graphql(enterprise, res["createEnterpriseOrganization"]["organization"])

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = spec
        return current

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = (spec, current)
        raise NotImplementedError(
            "Enterprise organization deletion is intentionally unsupported for safety."
        )

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError(
                "Enterprise organization identifier must be in '<enterprise>/<org_login>' format."
            )
        enterprise, login = identifier.split("/", 1)
        ent = await self._fetch_enterprise(enterprise)
        if ent is None:
            return None
        for org in ent.get("organizations", {}).get("nodes", []):
            if org.get("login") == login:
                return self._from_graphql(enterprise, org)
        return None

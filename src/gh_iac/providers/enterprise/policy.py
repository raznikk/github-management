"""GitHub Enterprise Policy provider (100% GraphQL Enterprise Admin API)."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_ENTERPRISE_POLICY_QUERY = """
query GetEnterprisePolicy($slug: String!) {
  enterprise(slug: $slug) {
    id
    slug
    name
    ownerInfo {
      defaultRepositoryPermissionSetting
      twoFactorRequiredSetting
      membersCanCreateRepositoriesSetting
    }
  }
  rateLimit { limit remaining cost }
}
"""

_MUTATIONS: dict[str, str] = {
    "default_repository_permission": """
mutation UpdateDefaultRepoPerm($input: UpdateEnterpriseDefaultRepositoryPermissionSettingInput!) {
  updateEnterpriseDefaultRepositoryPermissionSetting(input: $input) {
    enterprise { id slug }
  }
  rateLimit { limit remaining cost }
}
""",
    "two_factor_required": """
mutation Update2FA($input: UpdateEnterpriseTwoFactorAuthenticationRequiredSettingInput!) {
  updateEnterpriseTwoFactorAuthenticationRequiredSetting(input: $input) {
    enterprise { id slug }
  }
  rateLimit { limit remaining cost }
}
""",
    "members_can_create_repositories": """
mutation UpdateRepoCreation($input: UpdateEnterpriseMembersCanCreateRepositoriesSettingInput!) {
  updateEnterpriseMembersCanCreateRepositoriesSetting(input: $input) {
    enterprise { id slug }
  }
  rateLimit { limit remaining cost }
}
""",
}


class EnterprisePolicyProvider:
    """Manages GitHub Enterprise-level policies via Enterprise Admin GraphQL."""

    kind: ResourceKind = "enterprise_policy"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _slug(self, spec: ResourceSpec) -> str:
        return str(spec.attributes.get("enterprise") or spec.attributes.get("slug") or spec.key)

    def _from_graphql(self, ent: dict[str, Any]) -> RemoteResource:
        slug = str(ent["slug"])
        info = ent.get("ownerInfo") or {}
        return RemoteResource(
            remote_id=slug,
            node_id=ent.get("id"),
            attributes={
                "enterprise": slug,
                "default_repository_permission": info.get("defaultRepositoryPermissionSetting"),
                "two_factor_required": info.get("twoFactorRequiredSetting"),
                "members_can_create_repositories": info.get("membersCanCreateRepositoriesSetting"),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        return await self.import_resource(self._slug(spec))

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        _ = spec
        raise NotImplementedError(
            "Enterprise accounts cannot be created via API; manage existing enterprises via update."
        )

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        if not current.node_id:
            raise ValueError(f"Enterprise '{current.remote_id}' is missing GraphQL node_id.")
        for field, mutation in _MUTATIONS.items():
            if field in spec.attributes and spec.attributes[field] is not None:
                await self.client.graphql(
                    mutation,
                    variables={
                        "input": {
                            "enterpriseId": current.node_id,
                            "settingValue": str(spec.attributes[field]).upper(),
                        }
                    },
                )
        reloaded = await self.import_resource(current.remote_id)
        assert reloaded is not None
        return reloaded

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = (spec, current)
        raise NotImplementedError("Enterprise policy deletion is intentionally unsupported.")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        data = await self.client.graphql(
            _GET_ENTERPRISE_POLICY_QUERY, variables={"slug": identifier}
        )
        ent = data.get("enterprise")
        if ent is None:
            return None
        return self._from_graphql(ent)

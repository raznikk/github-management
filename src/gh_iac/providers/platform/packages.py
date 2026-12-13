"""GitHub Packages / GHCR provider (GraphQL-first reads, REST-fallback delete)."""

from __future__ import annotations

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_ORG_PACKAGES_QUERY = """
query GetOrgPackages($login: String!) {
  organization(login: $login) {
    packages(first: 100) {
      nodes {
        id
        name
        packageType
      }
    }
  }
  rateLimit { limit remaining cost }
}
"""


class OrganizationPackageProvider:
    """Tracks and cleans up GitHub Packages / GHCR packages (GraphQL reads, REST delete)."""

    kind: ResourceKind = "organization_package"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        org = str(spec.attributes["org"])
        pkg_type = str(spec.attributes.get("package_type", "container")).lower()
        name = str(spec.attributes.get("name", spec.key))
        return await self.import_resource(f"{org}/{pkg_type}/{name}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        _ = spec
        raise NotImplementedError(
            "GitHub Packages are published via registry push (docker/npm/maven); "
            "use managed = false or import to track existing packages."
        )

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = spec
        return current

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        # REST fallback: GitHub GraphQL does not expose deletePackage.
        _ = spec
        org, pkg_type, name = current.remote_id.split("/", 2)
        await self.client.rest_request("DELETE", f"/orgs/{org}/packages/{pkg_type}/{name}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        parts = identifier.split("/")
        if len(parts) != 3:
            raise ValueError(
                "Organization package identifier must be '<org>/<package_type>/<package_name>'."
            )
        org, pkg_type, name = parts
        data = await self.client.graphql(_GET_ORG_PACKAGES_QUERY, variables={"login": org})
        org_data = data.get("organization")
        if not isinstance(org_data, dict):
            return None
        for node in org_data.get("packages", {}).get("nodes", []):
            if (
                node.get("name") == name
                and str(node.get("packageType", "")).lower() == pkg_type.lower()
            ):
                return RemoteResource(
                    remote_id=f"{org}/{pkg_type.lower()}/{name}",
                    node_id=node.get("id"),
                    attributes={
                        "org": org,
                        "package_type": pkg_type.lower(),
                        "name": name,
                    },
                )
        return None

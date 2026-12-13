"""GitHub Team resource provider (GraphQL-first reads, REST-fallback writes)."""

from __future__ import annotations

import re
from typing import Any

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_TEAM_QUERY = """
query GetTeam($login: String!, $slug: String!) {
  organization(login: $login) {
    team(slug: $slug) {
      id
      databaseId
      slug
      name
      description
      privacy
      repositories(first: 100) {
        edges {
          permission
          node { nameWithOwner }
        }
      }
    }
  }
  rateLimit { limit remaining cost }
}
"""


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


class TeamProvider:
    """Manages GitHub Organization Teams (GraphQL reads including repo perms, REST writes)."""

    kind: ResourceKind = "team"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _org_and_slug(self, spec: ResourceSpec) -> tuple[str, str]:
        org = str(spec.attributes["org"])
        slug = str(
            spec.attributes.get("slug") or _slugify(str(spec.attributes.get("name", spec.key)))
        )
        return org, slug

    def _from_graphql(self, org: str, data: dict[str, Any]) -> RemoteResource:
        slug = str(data["slug"])
        privacy_gql = str(data.get("privacy", "VISIBLE")).upper()
        privacy = "secret" if privacy_gql == "SECRET" else "closed"
        edges = data.get("repositories", {}).get("edges", [])
        repos = {
            str(edge["node"]["nameWithOwner"]): str(edge["permission"]).lower()
            for edge in edges
            if edge.get("node")
        }
        return RemoteResource(
            remote_id=f"{org}/{slug}",
            node_id=data.get("id"),
            attributes={
                "org": org,
                "slug": slug,
                "name": data.get("name"),
                "description": data.get("description", ""),
                "privacy": privacy,
                "repos": repos,
            },
        )

    async def _sync_repos(self, org: str, slug: str, repos: dict[str, str]) -> None:
        for full_repo, perm in repos.items():
            owner, repo = full_repo.split("/", 1) if "/" in full_repo else (org, full_repo)
            await self.client.rest_request(
                "PUT",
                f"/orgs/{org}/teams/{slug}/repos/{owner}/{repo}",
                json={"permission": perm},
            )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        org, slug = self._org_and_slug(spec)
        return await self.import_resource(f"{org}/{slug}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        # REST fallback: GitHub GraphQL does not expose createTeam/updateTeam/deleteTeam mutations.
        org, _ = self._org_and_slug(spec)
        payload = {
            "name": spec.attributes.get("name", spec.key),
            "description": spec.attributes.get("description", ""),
            "privacy": spec.attributes.get("privacy", "closed"),
            "permission": spec.attributes.get("permission", "pull"),
        }
        data = await self.client.rest_request("POST", f"/orgs/{org}/teams", json=payload)
        slug = str(data["slug"])
        repos = spec.attributes.get("repos")
        if isinstance(repos, dict) and repos:
            await self._sync_repos(org, slug, repos)
        reloaded = await self.import_resource(f"{org}/{slug}")
        assert reloaded is not None
        return reloaded

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        org, slug = current.remote_id.split("/", 1)
        payload = {
            k: spec.attributes[k]
            for k in ("name", "description", "privacy", "permission")
            if k in spec.attributes
        }
        data = await self.client.rest_request("PATCH", f"/orgs/{org}/teams/{slug}", json=payload)
        updated_slug = str(data.get("slug", slug))
        repos = spec.attributes.get("repos")
        if isinstance(repos, dict):
            await self._sync_repos(org, updated_slug, repos)
        reloaded = await self.import_resource(f"{org}/{updated_slug}")
        assert reloaded is not None
        return reloaded

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        org, slug = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/orgs/{org}/teams/{slug}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("Team identifier must be in '<org>/<slug>' format.")
        org, slug = identifier.split("/", 1)
        data = await self.client.graphql(_GET_TEAM_QUERY, variables={"login": org, "slug": slug})
        org_data = data.get("organization")
        if not isinstance(org_data, dict):
            return None
        team = org_data.get("team")
        if team is None:
            return None
        return self._from_graphql(org, team)

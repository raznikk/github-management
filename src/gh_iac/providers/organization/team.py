"""GitHub Team resource provider."""

from __future__ import annotations

import re
from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


class TeamProvider:
    """Manages GitHub Organization Teams and repository permissions."""

    kind: ResourceKind = "team"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _org_and_slug(self, spec: ResourceSpec) -> tuple[str, str]:
        org = str(spec.attributes["org"])
        slug = str(spec.attributes.get("slug") or _slugify(str(spec.attributes.get("name", spec.key))))
        return org, slug

    def _to_remote(self, org: str, data: dict[str, Any]) -> RemoteResource:
        slug = str(data["slug"])
        return RemoteResource(
            remote_id=f"{org}/{slug}",
            node_id=data.get("node_id"),
            attributes={
                "org": org,
                "slug": slug,
                "name": data.get("name"),
                "description": data.get("description", ""),
                "privacy": data.get("privacy", "closed"),
                "permission": data.get("permission", "pull"),
                "repos": data.get("repos", {}),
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
            data = await self.client.rest_request("GET", f"/orgs/{org}/teams/{slug}")
        return self._to_remote(org, data)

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
            data = await self.client.rest_request("GET", f"/orgs/{org}/teams/{updated_slug}")
        return self._to_remote(org, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        org, slug = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/orgs/{org}/teams/{slug}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("Team identifier must be in '<org>/<slug>' format.")
        org, slug = identifier.split("/", 1)
        try:
            data = await self.client.rest_request("GET", f"/orgs/{org}/teams/{slug}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._to_remote(org, data)

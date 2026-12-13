"""GitHub Repository resource provider."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_REPO_FIELDS = {
    "description",
    "visibility",
    "default_branch",
    "delete_branch_on_merge",
    "allow_squash_merge",
    "allow_merge_commit",
    "allow_rebase_merge",
    "has_issues",
    "has_wiki",
    "archived",
}


class RepositoryProvider:
    """Manages GitHub Repositories, merge strategies, and topics."""

    kind: ResourceKind = "repository"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _owner_and_name(self, spec: ResourceSpec) -> tuple[str, str]:
        org = str(spec.attributes["org"])
        name = str(spec.attributes.get("name", spec.key))
        return org, name

    def _to_remote(self, data: dict[str, Any]) -> RemoteResource:
        full_name = str(data["full_name"])
        org = full_name.split("/", 1)[0]
        return RemoteResource(
            remote_id=full_name,
            node_id=data.get("node_id"),
            attributes={
                "org": org,
                "name": data.get("name"),
                "description": data.get("description", ""),
                "visibility": data.get("visibility", "private"),
                "default_branch": data.get("default_branch", "main"),
                "delete_branch_on_merge": data.get("delete_branch_on_merge", False),
                "allow_squash_merge": data.get("allow_squash_merge", True),
                "allow_merge_commit": data.get("allow_merge_commit", True),
                "allow_rebase_merge": data.get("allow_rebase_merge", True),
                "has_issues": data.get("has_issues", True),
                "has_wiki": data.get("has_wiki", True),
                "archived": data.get("archived", False),
                "topics": data.get("topics", []),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        org, name = self._owner_and_name(spec)
        return await self.import_resource(f"{org}/{name}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        org, name = self._owner_and_name(spec)
        payload: dict[str, Any] = {"name": name}
        for field in _REPO_FIELDS:
            if field in spec.attributes:
                payload[field] = spec.attributes[field]
        data = await self.client.rest_request("POST", f"/orgs/{org}/repos", json=payload)
        topics = spec.attributes.get("topics")
        if isinstance(topics, list) and topics:
            await self.client.rest_request(
                "PUT", f"/repos/{org}/{name}/topics", json={"names": topics}
            )
            data["topics"] = topics
        return self._to_remote(data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        owner, name = current.remote_id.split("/", 1)
        payload = {k: spec.attributes[k] for k in _REPO_FIELDS if k in spec.attributes}
        data = await self.client.rest_request("PATCH", f"/repos/{owner}/{name}", json=payload)
        if "topics" in spec.attributes and isinstance(spec.attributes["topics"], list):
            topics = spec.attributes["topics"]
            await self.client.rest_request(
                "PUT", f"/repos/{owner}/{name}/topics", json={"names": topics}
            )
            data["topics"] = topics
        return self._to_remote(data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        owner, name = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/repos/{owner}/{name}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("Repository identifier must be in '<owner>/<name>' format.")
        owner, name = identifier.split("/", 1)
        try:
            data = await self.client.rest_request("GET", f"/repos/{owner}/{name}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._to_remote(data)

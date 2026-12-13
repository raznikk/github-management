"""Repository Collaborators (GraphQL-first reads), Autolinks, and GitHub Pages providers."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_COLLABORATORS_QUERY = """
query GetRepoCollaborators($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    collaborators(first: 100) {
      edges {
        permission
        node { login }
      }
    }
  }
  rateLimit { limit remaining cost }
}
"""


class RepositoryCollaboratorProvider:
    """Manages direct Repository Collaborators (GraphQL reads, REST writes)."""

    kind: ResourceKind = "repository_collaborator"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        repo = str(spec.attributes["repository"])
        username = str(spec.attributes.get("username", spec.key))
        return await self.import_resource(f"{repo}/{username}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        # REST fallback: GitHub GraphQL does not expose addCollaborator mutations.
        repo = str(spec.attributes["repository"])
        owner, name = repo.split("/", 1)
        username = str(spec.attributes.get("username", spec.key))
        permission = str(spec.attributes.get("permission", "push")).lower()
        await self.client.rest_request(
            "PUT",
            f"/repos/{owner}/{name}/collaborators/{username}",
            json={"permission": permission},
        )
        return RemoteResource(
            remote_id=f"{repo}/{username}",
            node_id=None,
            attributes={"repository": repo, "username": username, "permission": permission},
        )

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self.create(spec)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        owner, name, username = current.remote_id.split("/", 2)
        await self.client.rest_request("DELETE", f"/repos/{owner}/{name}/collaborators/{username}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        parts = identifier.split("/")
        if len(parts) != 3:
            raise ValueError("Collaborator identifier must be '<owner>/<repo>/<username>'.")
        owner, name, username = parts
        data = await self.client.graphql(
            _GET_COLLABORATORS_QUERY, variables={"owner": owner, "name": name}
        )
        repo_data = data.get("repository")
        if not isinstance(repo_data, dict):
            return None
        for edge in repo_data.get("collaborators", {}).get("edges", []):
            if (edge.get("node") or {}).get("login") == username:
                return RemoteResource(
                    remote_id=identifier,
                    node_id=None,
                    attributes={
                        "repository": f"{owner}/{name}",
                        "username": username,
                        "permission": str(edge.get("permission", "PUSH")).lower(),
                    },
                )
        return None


class RepositoryAutolinkProvider:
    """Manages Repository Autolink references (`/repos/{owner}/{repo}/autolinks`).

    REST fallback: GitHub's GraphQL API does not expose autolink CRUD.
    """

    kind: ResourceKind = "repository_autolink"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        aid = data["id"]
        return RemoteResource(
            remote_id=f"{repo}#{aid}",
            node_id=None,
            attributes={
                "repository": repo,
                "key_prefix": data.get("key_prefix", ""),
                "url_template": data.get("url_template", ""),
                "is_alphanumeric": bool(data.get("is_alphanumeric", True)),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        repo = str(spec.attributes["repository"])
        owner, name = repo.split("/", 1)
        prefix = str(spec.attributes["key_prefix"])
        try:
            items: list[dict[str, Any]] = await self.client.rest_request(
                "GET", f"/repos/{owner}/{name}/autolinks"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        for item in items:
            if item.get("key_prefix") == prefix:
                return self._from_rest(repo, item)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        repo = str(spec.attributes["repository"])
        owner, name = repo.split("/", 1)
        payload = {
            "key_prefix": str(spec.attributes["key_prefix"]),
            "url_template": str(spec.attributes["url_template"]),
            "is_alphanumeric": bool(spec.attributes.get("is_alphanumeric", True)),
        }
        data = await self.client.rest_request(
            "POST", f"/repos/{owner}/{name}/autolinks", json=payload
        )
        return self._from_rest(repo, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        # Autolinks are immutable in GitHub; recreate cleanly.
        await self.delete(spec, current)
        return await self.create(spec)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        repo, aid = current.remote_id.split("#", 1)
        owner, name = repo.split("/", 1)
        await self.client.rest_request("DELETE", f"/repos/{owner}/{name}/autolinks/{aid}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "#" not in identifier or "/" not in identifier:
            raise ValueError("Autolink identifier must be '<owner>/<repo>#<autolink_id>'.")
        repo, aid = identifier.split("#", 1)
        owner, name = repo.split("/", 1)
        try:
            data = await self.client.rest_request("GET", f"/repos/{owner}/{name}/autolinks/{aid}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(repo, data)


class RepositoryPagesProvider:
    """Manages GitHub Pages configuration (`/repos/{owner}/{repo}/pages`).

    REST fallback: GitHub's GraphQL API does not expose GitHub Pages mutations.
    """

    kind: ResourceKind = "repository_pages"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        source = data.get("source") or {}
        return RemoteResource(
            remote_id=repo,
            node_id=None,
            attributes={
                "repository": repo,
                "branch": source.get("branch", "main"),
                "path": source.get("path", "/"),
                "cname": data.get("cname"),
                "https_enforced": bool(data.get("https_enforced", True)),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        return await self.import_resource(str(spec.attributes["repository"]))

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        repo = str(spec.attributes["repository"])
        owner, name = repo.split("/", 1)
        payload = {
            "source": {
                "branch": str(spec.attributes.get("branch", "main")),
                "path": str(spec.attributes.get("path", "/")),
            },
            "cname": spec.attributes.get("cname"),
            "https_enforced": bool(spec.attributes.get("https_enforced", True)),
        }
        data = await self.client.rest_request("POST", f"/repos/{owner}/{name}/pages", json=payload)
        return self._from_rest(repo, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        repo = current.remote_id
        owner, name = repo.split("/", 1)
        payload = {
            "source": {
                "branch": str(spec.attributes.get("branch", "main")),
                "path": str(spec.attributes.get("path", "/")),
            },
            "cname": spec.attributes.get("cname"),
            "https_enforced": bool(spec.attributes.get("https_enforced", True)),
        }
        await self.client.rest_request("PUT", f"/repos/{owner}/{name}/pages", json=payload)
        reloaded = await self.import_resource(repo)
        assert reloaded is not None
        return reloaded

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        owner, name = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/repos/{owner}/{name}/pages")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("Pages identifier must be '<owner>/<repo>'.")
        owner, name = identifier.split("/", 1)
        try:
            data = await self.client.rest_request("GET", f"/repos/{owner}/{name}/pages")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(identifier, data)

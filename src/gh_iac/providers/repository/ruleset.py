"""GitHub Repository Ruleset resource provider (GraphQL-first reads, REST-fallback writes)."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_RULESETS_QUERY = """
query GetRepositoryRulesets($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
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


class RepositoryRulesetProvider:
    """Manages GitHub Repository Rulesets (GraphQL reads, REST writes)."""

    kind: ResourceKind = "ruleset"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _repo_and_name(self, spec: ResourceSpec) -> tuple[str, str]:
        repo = str(spec.attributes["repository"])
        if "/" not in repo:
            raise ValueError("Ruleset 'repository' must be in '<owner>/<name>' format.")
        name = str(spec.attributes.get("name", spec.key))
        return repo, name

    def _from_graphql(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        rs_id = data["databaseId"]
        return RemoteResource(
            remote_id=f"{repo}#{rs_id}",
            node_id=None,
            attributes={
                "repository": repo,
                "name": data.get("name"),
                "target": str(data.get("target", "BRANCH")).lower(),
                "enforcement": str(data.get("enforcement", "ACTIVE")).lower(),
                "conditions": data.get("conditions", {}),
                "rules": data.get("rules", []),
                "bypass_actors": data.get("bypassActors", []),
            },
        )

    def _from_rest(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        rs_id = data["id"]
        return RemoteResource(
            remote_id=f"{repo}#{rs_id}",
            node_id=None,
            attributes={
                "repository": repo,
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

    async def _list_rulesets_graphql(self, repo: str) -> list[dict[str, Any]]:
        owner, repo_name = repo.split("/", 1)
        data = await self.client.graphql(
            _GET_RULESETS_QUERY, variables={"owner": owner, "name": repo_name}
        )
        repo_data = data.get("repository")
        if not isinstance(repo_data, dict):
            return []
        nodes: list[dict[str, Any]] = repo_data.get("rulesets", {}).get("nodes", [])
        return nodes

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        repo, name = self._repo_and_name(spec)
        for item in await self._list_rulesets_graphql(repo):
            if item.get("name") == name:
                return self._from_graphql(repo, item)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        # REST fallback: GitHub Rulesets write API is REST-only.
        repo, _ = self._repo_and_name(spec)
        owner, repo_name = repo.split("/", 1)
        data = await self.client.rest_request(
            "POST",
            f"/repos/{owner}/{repo_name}/rulesets",
            json=self._build_payload(spec),
        )
        return self._from_rest(repo, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        repo, rs_id = current.remote_id.split("#", 1)
        owner, repo_name = repo.split("/", 1)
        data = await self.client.rest_request(
            "PUT",
            f"/repos/{owner}/{repo_name}/rulesets/{rs_id}",
            json=self._build_payload(spec),
        )
        return self._from_rest(repo, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        repo, rs_id = current.remote_id.split("#", 1)
        owner, repo_name = repo.split("/", 1)
        await self.client.rest_request("DELETE", f"/repos/{owner}/{repo_name}/rulesets/{rs_id}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        """Import a ruleset by `<owner>/<repo>#<ruleset_id>` or `<owner>/<repo>:<ruleset_name>`."""
        if "#" in identifier:
            repo, rs_id = identifier.split("#", 1)
            if "/" not in repo:
                raise ValueError(
                    "Ruleset identifier must be '<owner>/<repo>#<id>' or '<owner>/<repo>:<name>'."
                )
            for item in await self._list_rulesets_graphql(repo):
                if str(item.get("databaseId")) == rs_id:
                    return self._from_graphql(repo, item)
            return None

        if ":" in identifier:
            repo, rs_name = identifier.split(":", 1)
            if "/" not in repo:
                raise ValueError(
                    "Ruleset identifier must be '<owner>/<repo>#<id>' or '<owner>/<repo>:<name>'."
                )
            for item in await self._list_rulesets_graphql(repo):
                if item.get("name") == rs_name:
                    return self._from_graphql(repo, item)
            return None

        raise ValueError(
            "Ruleset identifier must be '<owner>/<repo>#<id>' or '<owner>/<repo>:<name>'."
        )

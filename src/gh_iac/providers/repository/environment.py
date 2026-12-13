"""GitHub Repository Deployment Environment provider (GraphQL-first reads, REST writes)."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_ENVIRONMENTS_QUERY = """
query GetRepositoryEnvironments($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    environments(first: 100) {
      nodes {
        id
        databaseId
        name
        waitTimer
        preventSelfReview
        reviewers
        deploymentBranchPolicy
      }
    }
  }
  rateLimit { limit remaining cost }
}
"""


class RepositoryEnvironmentProvider:
    """Manages Repository Deployment Environments & protection gates.

    Reads use GraphQL `repository.environments`; writes fall back to REST
    (`PUT/DELETE /repos/{owner}/{repo}/environments/{env}`) because GitHub
    GraphQL does not expose full environment protection-rule mutations.
    """

    kind: ResourceKind = "repository_environment"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_graphql(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        env_name = str(data["name"])
        return RemoteResource(
            remote_id=f"{repo}/{env_name}",
            node_id=data.get("id"),
            attributes={
                "repository": repo,
                "name": env_name,
                "wait_timer": data.get("waitTimer", 0),
                "prevent_self_review": data.get("preventSelfReview", False),
                "reviewers": data.get("reviewers", []),
                "deployment_branch_policy": data.get("deploymentBranchPolicy"),
            },
        )

    def _from_rest(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        env_name = str(data["name"])
        return RemoteResource(
            remote_id=f"{repo}/{env_name}",
            node_id=data.get("node_id"),
            attributes={
                "repository": repo,
                "name": env_name,
                "wait_timer": data.get("wait_timer", 0),
                "prevent_self_review": data.get("prevent_self_review", False),
                "reviewers": data.get("reviewers", []),
                "deployment_branch_policy": data.get("deployment_branch_policy"),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        repo = str(spec.attributes["repository"])
        env_name = str(spec.attributes.get("name", spec.key))
        return await self.import_resource(f"{repo}/{env_name}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        # REST fallback: GitHub GraphQL lacks full environment protection-rule mutations.
        repo = str(spec.attributes["repository"])
        owner, repo_name = repo.split("/", 1)
        env_name = str(spec.attributes.get("name", spec.key))
        payload: dict[str, Any] = {
            "wait_timer": spec.attributes.get("wait_timer", 0),
            "prevent_self_review": spec.attributes.get("prevent_self_review", False),
            "reviewers": spec.attributes.get("reviewers", []),
        }
        if "deployment_branch_policy" in spec.attributes:
            payload["deployment_branch_policy"] = spec.attributes["deployment_branch_policy"]
        data = await self.client.rest_request(
            "PUT", f"/repos/{owner}/{repo_name}/environments/{env_name}", json=payload
        )
        return self._from_rest(repo, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self.create(spec)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        owner, repo_name, env_name = current.remote_id.split("/", 2)
        await self.client.rest_request(
            "DELETE", f"/repos/{owner}/{repo_name}/environments/{env_name}"
        )

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        parts = identifier.split("/")
        if len(parts) != 3:
            raise ValueError(
                "Repository environment identifier must be '<owner>/<repo>/<env_name>'."
            )
        owner, repo_name, env_name = parts
        data = await self.client.graphql(
            _GET_ENVIRONMENTS_QUERY, variables={"owner": owner, "name": repo_name}
        )
        repo_data = data.get("repository")
        if not isinstance(repo_data, dict):
            return None
        for node in repo_data.get("environments", {}).get("nodes", []):
            if node.get("name") == env_name:
                return self._from_graphql(f"{owner}/{repo_name}", node)
        return None

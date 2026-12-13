"""GitHub Repository Ruleset resource provider."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource


class RepositoryRulesetProvider:
    """Manages GitHub Repository Rulesets (branch/tag protections, status checks, bypass actors)."""

    kind: ResourceKind = "ruleset"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _repo_and_name(self, spec: ResourceSpec) -> tuple[str, str]:
        repo = str(spec.attributes["repository"])
        if "/" not in repo:
            raise ValueError("Ruleset 'repository' must be in '<owner>/<name>' format.")
        name = str(spec.attributes.get("name", spec.key))
        return repo, name

    def _to_remote(self, repo: str, data: dict[str, Any]) -> RemoteResource:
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

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        repo, name = self._repo_and_name(spec)
        owner, repo_name = repo.split("/", 1)
        try:
            items: list[dict[str, Any]] = await self.client.rest_request(
                "GET", f"/repos/{owner}/{repo_name}/rulesets"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise

        for item in items:
            if item.get("name") == name:
                return self._to_remote(repo, item)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        repo, _ = self._repo_and_name(spec)
        owner, repo_name = repo.split("/", 1)
        data = await self.client.rest_request(
            "POST",
            f"/repos/{owner}/{repo_name}/rulesets",
            json=self._build_payload(spec),
        )
        return self._to_remote(repo, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        repo, rs_id = current.remote_id.split("#", 1)
        owner, repo_name = repo.split("/", 1)
        data = await self.client.rest_request(
            "PUT",
            f"/repos/{owner}/{repo_name}/rulesets/{rs_id}",
            json=self._build_payload(spec),
        )
        return self._to_remote(repo, data)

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
            owner, repo_name = repo.split("/", 1)
            try:
                data = await self.client.rest_request(
                    "GET", f"/repos/{owner}/{repo_name}/rulesets/{rs_id}"
                )
            except GitHubAPIError as exc:
                if exc.status_code == 404:
                    return None
                raise
            return self._to_remote(repo, data)

        if ":" in identifier:
            repo, rs_name = identifier.split(":", 1)
            if "/" not in repo:
                raise ValueError(
                    "Ruleset identifier must be '<owner>/<repo>#<id>' or '<owner>/<repo>:<name>'."
                )
            owner, repo_name = repo.split("/", 1)
            try:
                items: list[dict[str, Any]] = await self.client.rest_request(
                    "GET", f"/repos/{owner}/{repo_name}/rulesets"
                )
            except GitHubAPIError as exc:
                if exc.status_code == 404:
                    return None
                raise
            for item in items:
                if item.get("name") == rs_name:
                    return self._to_remote(repo, item)
            return None

        raise ValueError(
            "Ruleset identifier must be '<owner>/<repo>#<id>' or '<owner>/<repo>:<name>'."
        )

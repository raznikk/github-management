"""GitHub Actions Policies, Runner Groups, and Repository Variables providers.

REST fallback: GitHub's GraphQL API does not expose Actions permissions,
self-hosted runner group CRUD, or repository Actions variable CRUD.
"""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource


class _ActionsPolicyBase:
    kind: ResourceKind
    _scope_attr: str
    _path_template: str

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _url(self, scope_id: str) -> str:
        return self._path_template.format(scope=scope_id)

    def _from_rest(self, scope_id: str, data: dict[str, Any]) -> RemoteResource:
        attrs: dict[str, Any] = {self._scope_attr: scope_id}
        for key in ("enabled", "enabled_organizations", "allowed_actions"):
            if key in data:
                attrs[key] = data[key]
        return RemoteResource(remote_id=scope_id, node_id=None, attributes=attrs)

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        return await self.import_resource(str(spec.attributes[self._scope_attr]))

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        return await self._apply(spec)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self._apply(spec)

    async def _apply(self, spec: ResourceSpec) -> RemoteResource:
        scope_id = str(spec.attributes[self._scope_attr])
        payload = {
            k: spec.attributes[k]
            for k in ("enabled", "enabled_organizations", "allowed_actions")
            if k in spec.attributes
        }
        await self.client.rest_request("PUT", self._url(scope_id), json=payload)
        reloaded = await self.import_resource(scope_id)
        assert reloaded is not None
        return reloaded

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = (spec, current)
        raise NotImplementedError("Actions policy cannot be deleted; update settings instead.")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        try:
            data = await self.client.rest_request("GET", self._url(identifier))
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(identifier, data)


class EnterpriseActionsPolicyProvider(_ActionsPolicyBase):
    kind: ResourceKind = "enterprise_actions_policy"
    _scope_attr = "enterprise"
    _path_template = "/enterprises/{scope}/actions/permissions"


class OrganizationActionsPolicyProvider(_ActionsPolicyBase):
    kind: ResourceKind = "organization_actions_policy"
    _scope_attr = "org"
    _path_template = "/orgs/{scope}/actions/permissions"


class RepositoryActionsPolicyProvider(_ActionsPolicyBase):
    kind: ResourceKind = "repository_actions_policy"
    _scope_attr = "repository"
    _path_template = "/repos/{scope}/actions/permissions"


class _RunnerGroupBase:
    kind: ResourceKind
    _scope_attr: str
    _base_template: str

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _base_url(self, scope_id: str) -> str:
        return self._base_template.format(scope=scope_id)

    def _from_rest(self, scope_id: str, data: dict[str, Any]) -> RemoteResource:
        gid = data["id"]
        return RemoteResource(
            remote_id=f"{scope_id}#{gid}",
            node_id=None,
            attributes={
                self._scope_attr: scope_id,
                "name": data.get("name", ""),
                "visibility": data.get("visibility", "selected"),
                "allows_public_repositories": bool(data.get("allows_public_repositories", False)),
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        scope_id = str(spec.attributes[self._scope_attr])
        name = str(spec.attributes.get("name", spec.key))
        try:
            payload = await self.client.rest_request("GET", self._base_url(scope_id))
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        for grp in payload.get("runner_groups", []):
            if grp.get("name") == name:
                return self._from_rest(scope_id, grp)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        scope_id = str(spec.attributes[self._scope_attr])
        payload = {
            "name": str(spec.attributes.get("name", spec.key)),
            "visibility": str(spec.attributes.get("visibility", "selected")),
            "allows_public_repositories": bool(
                spec.attributes.get("allows_public_repositories", False)
            ),
        }
        data = await self.client.rest_request("POST", self._base_url(scope_id), json=payload)
        return self._from_rest(scope_id, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        scope_id, gid = current.remote_id.split("#", 1)
        payload = {
            "name": str(spec.attributes.get("name", spec.key)),
            "visibility": str(spec.attributes.get("visibility", "selected")),
            "allows_public_repositories": bool(
                spec.attributes.get("allows_public_repositories", False)
            ),
        }
        data = await self.client.rest_request(
            "PATCH", f"{self._base_url(scope_id)}/{gid}", json=payload
        )
        return self._from_rest(scope_id, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        scope_id, gid = current.remote_id.split("#", 1)
        await self.client.rest_request("DELETE", f"{self._base_url(scope_id)}/{gid}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "#" not in identifier:
            raise ValueError(f"Runner group identifier must be '<{self._scope_attr}>#<group_id>'.")
        scope_id, gid = identifier.split("#", 1)
        try:
            data = await self.client.rest_request("GET", f"{self._base_url(scope_id)}/{gid}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(scope_id, data)


class EnterpriseRunnerGroupProvider(_RunnerGroupBase):
    kind: ResourceKind = "enterprise_runner_group"
    _scope_attr = "enterprise"
    _base_template = "/enterprises/{scope}/actions/runner-groups"


class OrganizationRunnerGroupProvider(_RunnerGroupBase):
    kind: ResourceKind = "organization_runner_group"
    _scope_attr = "org"
    _base_template = "/orgs/{scope}/actions/runner-groups"


class RepositoryVariableProvider:
    """Manages Repository Actions Variables (`/repos/{owner}/{repo}/actions/variables`)."""

    kind: ResourceKind = "repository_variable"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        name = str(data["name"])
        return RemoteResource(
            remote_id=f"{repo}/{name}",
            node_id=None,
            attributes={"repository": repo, "name": name, "value": str(data.get("value", ""))},
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        repo = str(spec.attributes["repository"])
        name = str(spec.attributes.get("name", spec.key))
        return await self.import_resource(f"{repo}/{name}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        repo = str(spec.attributes["repository"])
        owner, repo_name = repo.split("/", 1)
        payload = {
            "name": str(spec.attributes.get("name", spec.key)),
            "value": str(spec.attributes["value"]),
        }
        data = await self.client.rest_request(
            "POST", f"/repos/{owner}/{repo_name}/actions/variables", json=payload
        )
        return self._from_rest(repo, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        owner, repo_name, name = current.remote_id.split("/", 2)
        val = str(spec.attributes["value"])
        await self.client.rest_request(
            "PATCH",
            f"/repos/{owner}/{repo_name}/actions/variables/{name}",
            json={"name": name, "value": val},
        )
        return self._from_rest(f"{owner}/{repo_name}", {"name": name, "value": val})

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        owner, repo_name, name = current.remote_id.split("/", 2)
        await self.client.rest_request(
            "DELETE", f"/repos/{owner}/{repo_name}/actions/variables/{name}"
        )

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        parts = identifier.split("/")
        if len(parts) != 3:
            raise ValueError("Repository variable identifier must be '<owner>/<repo>/<var_name>'.")
        owner, repo_name, name = parts
        try:
            data = await self.client.rest_request(
                "GET", f"/repos/{owner}/{repo_name}/actions/variables/{name}"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(f"{owner}/{repo_name}", data)

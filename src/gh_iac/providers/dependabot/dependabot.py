"""Dependabot Organization/Repository Secrets (Libsodium) & Repository Settings providers.

REST fallback: GitHub's GraphQL API exposes read-only Dependabot alerts, while
Dependabot secrets and vulnerability-alert/automated-security-fix toggles are REST-only.
"""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.core.secrets import MASKED_VALUE, encrypt_secret_value_async
from gh_iac.providers.base import RemoteResource
from gh_iac.providers.governance.secrets import _resolve_secret_plaintext


class DependabotOrgSecretProvider:
    """Manages Organization Dependabot Secrets with local libsodium encryption."""

    kind: ResourceKind = "dependabot_org_secret"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, org: str, data: dict[str, Any]) -> RemoteResource:
        name = str(data["name"])
        return RemoteResource(
            remote_id=f"{org}/{name}",
            node_id=None,
            attributes={
                "org": org,
                "name": name,
                "visibility": data.get("visibility", "private"),
                "value": MASKED_VALUE,
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        org = str(spec.attributes["org"])
        name = str(spec.attributes.get("name", spec.key))
        return await self.import_resource(f"{org}/{name}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        org = str(spec.attributes["org"])
        name = str(spec.attributes.get("name", spec.key))
        plaintext = _resolve_secret_plaintext(spec)
        pk = await self.client.rest_request("GET", f"/orgs/{org}/dependabot/secrets/public-key")
        encrypted = await encrypt_secret_value_async(str(pk["key"]), plaintext)
        payload = {
            "encrypted_value": encrypted,
            "key_id": pk["key_id"],
            "visibility": spec.attributes.get("visibility", "private"),
        }
        await self.client.rest_request(
            "PUT", f"/orgs/{org}/dependabot/secrets/{name}", json=payload
        )
        return self._from_rest(org, {"name": name, "visibility": payload["visibility"]})

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self.create(spec)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        org, name = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/orgs/{org}/dependabot/secrets/{name}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("Dependabot org secret identifier must be '<org>/<secret_name>'.")
        org, name = identifier.split("/", 1)
        try:
            data = await self.client.rest_request("GET", f"/orgs/{org}/dependabot/secrets/{name}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(org, data)


class DependabotRepoSecretProvider:
    """Manages Repository Dependabot Secrets with local libsodium encryption."""

    kind: ResourceKind = "dependabot_repo_secret"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        name = str(data["name"])
        return RemoteResource(
            remote_id=f"{repo}/{name}",
            node_id=None,
            attributes={"repository": repo, "name": name, "value": MASKED_VALUE},
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        repo = str(spec.attributes["repository"])
        name = str(spec.attributes.get("name", spec.key))
        return await self.import_resource(f"{repo}/{name}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        repo = str(spec.attributes["repository"])
        owner, repo_name = repo.split("/", 1)
        name = str(spec.attributes.get("name", spec.key))
        plaintext = _resolve_secret_plaintext(spec)
        pk = await self.client.rest_request(
            "GET", f"/repos/{owner}/{repo_name}/dependabot/secrets/public-key"
        )
        encrypted = await encrypt_secret_value_async(str(pk["key"]), plaintext)
        await self.client.rest_request(
            "PUT",
            f"/repos/{owner}/{repo_name}/dependabot/secrets/{name}",
            json={"encrypted_value": encrypted, "key_id": pk["key_id"]},
        )
        return self._from_rest(repo, {"name": name})

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self.create(spec)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        owner, repo_name, name = current.remote_id.split("/", 2)
        await self.client.rest_request(
            "DELETE", f"/repos/{owner}/{repo_name}/dependabot/secrets/{name}"
        )

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        parts = identifier.split("/")
        if len(parts) != 3:
            raise ValueError(
                "Dependabot repo secret identifier must be '<owner>/<repo>/<secret_name>'."
            )
        owner, repo_name, name = parts
        try:
            data = await self.client.rest_request(
                "GET", f"/repos/{owner}/{repo_name}/dependabot/secrets/{name}"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(f"{owner}/{repo_name}", data)


class DependabotSettingsProvider:
    """Manages Dependabot vulnerability alerts & automated security fixes on a repository."""

    kind: ResourceKind = "dependabot_settings"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    async def _is_enabled(self, owner: str, repo_name: str, endpoint: str) -> bool:
        try:
            await self.client.rest_request("GET", f"/repos/{owner}/{repo_name}/{endpoint}")
            return True
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return False
            raise

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        return await self.import_resource(str(spec.attributes["repository"]))

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        return await self._apply(spec)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self._apply(spec)

    async def _apply(self, spec: ResourceSpec) -> RemoteResource:
        repo = str(spec.attributes["repository"])
        owner, repo_name = repo.split("/", 1)
        if "vulnerability_alerts" in spec.attributes:
            method = "PUT" if spec.attributes["vulnerability_alerts"] else "DELETE"
            await self.client.rest_request(method, f"/repos/{owner}/{repo_name}/vulnerability-alerts")
        if "automated_security_fixes" in spec.attributes:
            method = "PUT" if spec.attributes["automated_security_fixes"] else "DELETE"
            await self.client.rest_request(
                method, f"/repos/{owner}/{repo_name}/automated-security-fixes"
            )
        reloaded = await self.import_resource(repo)
        assert reloaded is not None
        return reloaded

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = (spec, current)
        raise NotImplementedError("Dependabot settings cannot be deleted; disable toggles instead.")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("Dependabot settings identifier must be '<owner>/<repo>'.")
        owner, repo_name = identifier.split("/", 1)
        alerts = await self._is_enabled(owner, repo_name, "vulnerability-alerts")
        fixes = await self._is_enabled(owner, repo_name, "automated-security-fixes")
        return RemoteResource(
            remote_id=identifier,
            node_id=None,
            attributes={
                "repository": identifier,
                "vulnerability_alerts": alerts,
                "automated_security_fixes": fixes,
            },
        )

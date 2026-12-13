"""GitHub Actions Organization & Repository Secrets providers (Libsodium SealedBox).

REST fallback: GitHub's GraphQL API does not expose Actions Secrets endpoints.
All secret payloads are resolved from `env:` references and encrypted locally
via `pynacl` SealedBox (`encrypt_secret_value_async`) before transmission.
"""

from __future__ import annotations

import os
from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.core.secrets import MASKED_VALUE, encrypt_secret_value_async
from gh_iac.providers.base import RemoteResource


def _resolve_secret_plaintext(spec: ResourceSpec) -> str:
    value_from = spec.attributes.get("value_from")
    if isinstance(value_from, str) and value_from.startswith("env:"):
        env_var = value_from.removeprefix("env:")
        val = os.environ.get(env_var)
        if not val:
            raise ValueError(
                f"Secret '{spec.resource_id}' references missing environment variable '{env_var}'."
            )
        return val
    raw = spec.attributes.get("value")
    if isinstance(raw, str) and raw:
        return raw
    raise ValueError(
        f"Secret '{spec.resource_id}' must specify 'value_from = \"env:VAR\"' or 'value'."
    )


class OrganizationSecretProvider:
    """Manages GitHub Organization Actions Secrets with local libsodium encryption."""

    kind: ResourceKind = "organization_secret"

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
        pk = await self.client.rest_request("GET", f"/orgs/{org}/actions/secrets/public-key")
        encrypted = await encrypt_secret_value_async(str(pk["key"]), plaintext)
        payload = {
            "encrypted_value": encrypted,
            "key_id": pk["key_id"],
            "visibility": spec.attributes.get("visibility", "private"),
        }
        await self.client.rest_request("PUT", f"/orgs/{org}/actions/secrets/{name}", json=payload)
        return self._from_rest(org, {"name": name, "visibility": payload["visibility"]})

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self.create(spec)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        org, name = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/orgs/{org}/actions/secrets/{name}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("Organization secret identifier must be '<org>/<secret_name>'.")
        org, name = identifier.split("/", 1)
        try:
            data = await self.client.rest_request("GET", f"/orgs/{org}/actions/secrets/{name}")
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(org, data)


class RepositorySecretProvider:
    """Manages GitHub Repository Actions Secrets with local libsodium encryption."""

    kind: ResourceKind = "repository_secret"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, repo: str, data: dict[str, Any]) -> RemoteResource:
        name = str(data["name"])
        return RemoteResource(
            remote_id=f"{repo}/{name}",
            node_id=None,
            attributes={
                "repository": repo,
                "name": name,
                "value": MASKED_VALUE,
            },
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
            "GET", f"/repos/{owner}/{repo_name}/actions/secrets/public-key"
        )
        encrypted = await encrypt_secret_value_async(str(pk["key"]), plaintext)
        payload = {"encrypted_value": encrypted, "key_id": pk["key_id"]}
        await self.client.rest_request(
            "PUT", f"/repos/{owner}/{repo_name}/actions/secrets/{name}", json=payload
        )
        return self._from_rest(repo, {"name": name})

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        _ = current
        return await self.create(spec)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        owner, repo_name, name = current.remote_id.split("/", 2)
        await self.client.rest_request(
            "DELETE", f"/repos/{owner}/{repo_name}/actions/secrets/{name}"
        )

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        parts = identifier.split("/")
        if len(parts) != 3:
            raise ValueError("Repository secret identifier must be '<owner>/<repo>/<secret_name>'.")
        owner, repo_name, name = parts
        try:
            data = await self.client.rest_request(
                "GET", f"/repos/{owner}/{repo_name}/actions/secrets/{name}"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(f"{owner}/{repo_name}", data)

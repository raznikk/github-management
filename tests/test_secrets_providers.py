"""Unit tests for Phase 3.2.1: Org & Repo Actions Secrets with libsodium encryption."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.core.secrets import MASKED_VALUE
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_org_and_repo_secrets_encrypt_and_never_leak_plaintext(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEPLOY_TOKEN", "super-secret-deploy-value")
    project = ProjectConfig(name="sec-test", target=TargetConfig(mock=True))

    async with GitHubClient.from_project(project) as client:
        registry = build_provider_registry(client)
        org_sec = registry["organization_secret"]
        repo_sec = registry["repository_secret"]
        assert isinstance(org_sec, ResourceProvider)
        assert isinstance(repo_sec, ResourceProvider)

        # Org secret
        org_spec = ResourceSpec(
            kind="organization_secret",
            key="deploy-token",
            attributes={
                "org": "acme",
                "name": "DEPLOY_TOKEN",
                "visibility": "private",
                "value_from": "env:DEPLOY_TOKEN",
            },
            source_file=Path("secrets.toml"),
        )
        assert await org_sec.read(org_spec) is None
        created_org = await org_sec.create(org_spec)
        assert created_org.remote_id == "acme/DEPLOY_TOKEN"
        assert created_org.attributes["value"] == MASKED_VALUE
        assert "super-secret-deploy-value" not in str(created_org.attributes)

        fetched_org = await org_sec.read(org_spec)
        assert fetched_org is not None
        await org_sec.delete(org_spec, fetched_org)
        assert await org_sec.read(org_spec) is None

        # Repo secret
        repo_spec = ResourceSpec(
            kind="repository_secret",
            key="billing-key",
            attributes={
                "repository": "acme/svc-billing",
                "name": "BILLING_API_KEY",
                "value_from": "env:DEPLOY_TOKEN",
            },
            source_file=Path("secrets.toml"),
        )
        created_repo = await repo_sec.create(repo_spec)
        assert created_repo.remote_id == "acme/svc-billing/BILLING_API_KEY"
        assert created_repo.attributes["value"] == MASKED_VALUE

        await repo_sec.delete(repo_spec, created_repo)
        assert await repo_sec.read(repo_spec) is None

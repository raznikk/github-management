"""Unit tests for Phase 3.2.2: Repository Deployment Environments provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_repository_environment_full_lifecycle() -> None:
    project = ProjectConfig(name="env-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        provider = build_provider_registry(client)["repository_environment"]
        assert isinstance(provider, ResourceProvider)

        spec = ResourceSpec(
            kind="repository_environment",
            key="production",
            attributes={
                "repository": "acme/svc-billing",
                "name": "production",
                "wait_timer": 15,
                "prevent_self_review": True,
                "reviewers": [{"type": "Team", "id": 2001}],
                "deployment_branch_policy": {"protected_branches": True, "custom_branch_policies": False},
            },
            source_file=Path("envs.toml"),
        )
        assert await provider.read(spec) is None

        created = await provider.create(spec)
        assert created.remote_id == "acme/svc-billing/production"
        assert created.attributes["wait_timer"] == 15

        imported = await provider.import_resource("acme/svc-billing/production")
        assert imported is not None
        assert imported.attributes["prevent_self_review"] is True

        updated = await provider.update(
            spec.model_copy(update={"attributes": {**spec.attributes, "wait_timer": 30}}),
            created,
        )
        assert updated.attributes["wait_timer"] == 30

        await provider.delete(spec, updated)
        assert await provider.read(spec) is None

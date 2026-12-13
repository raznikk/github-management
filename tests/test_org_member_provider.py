"""Unit tests for Phase 4.2: Organization Memberships Provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_organization_member_full_lifecycle() -> None:
    project = ProjectConfig(name="org-member-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        provider = build_provider_registry(client)["organization_member"]
        assert isinstance(provider, ResourceProvider)

        spec = ResourceSpec(
            kind="organization_member",
            key="octocat",
            attributes={"org": "acme", "username": "octocat", "role": "member"},
            source_file=Path("members.toml"),
        )
        assert await provider.read(spec) is None

        created = await provider.create(spec)
        assert created.remote_id == "acme/octocat"
        assert created.attributes["role"] == "member"

        imported = await provider.import_resource("acme/octocat")
        assert imported is not None
        assert imported.attributes["role"] == "member"

        updated = await provider.update(
            spec.model_copy(update={"attributes": {**spec.attributes, "role": "admin"}}),
            created,
        )
        assert updated.attributes["role"] == "admin"

        await provider.delete(spec, updated)
        assert await provider.read(spec) is None

"""Unit tests for Phase 12: GitHub Packages / GHCR Provider (GraphQL-first reads)."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_organization_package_read_import_and_delete() -> None:
    project = ProjectConfig(name="pkg-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        provider = build_provider_registry(client)["organization_package"]
        assert isinstance(provider, ResourceProvider)

        spec = ResourceSpec(
            kind="organization_package",
            key="svc-billing",
            attributes={"org": "acme", "package_type": "container", "name": "svc-billing"},
            source_file=Path("packages.toml"),
        )
        found = await provider.read(spec)
        assert found is not None
        assert found.remote_id == "acme/container/svc-billing"
        assert found.node_id == "PKG_mock_1"

        imported = await provider.import_resource("acme/container/svc-billing")
        assert imported is not None
        assert imported.remote_id == found.remote_id

        await provider.delete(spec, found)
        assert await provider.read(spec) is None

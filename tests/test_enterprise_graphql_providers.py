"""Unit tests for Phase 2.2: 100% GraphQL-first Enterprise Admin providers."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_enterprise_policy_provider_read_and_update() -> None:
    project = ProjectConfig(name="ent-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        provider = build_provider_registry(client)["enterprise_policy"]
        assert isinstance(provider, ResourceProvider)

        spec = ResourceSpec(
            kind="enterprise_policy",
            key="acme-corp",
            attributes={
                "enterprise": "acme-corp",
                "default_repository_permission": "NONE",
                "two_factor_required": "ENABLED",
                "members_can_create_repositories": "DISABLED",
            },
            source_file=Path("ent.toml"),
        )
        current = await provider.read(spec)
        assert current is not None
        assert current.attributes["default_repository_permission"] == "READ"

        updated = await provider.update(spec, current)
        assert updated.attributes["default_repository_permission"] == "NONE"
        assert updated.attributes["members_can_create_repositories"] == "DISABLED"


@pytest.mark.asyncio
async def test_enterprise_ip_allow_list_provider_full_lifecycle() -> None:
    project = ProjectConfig(name="ent-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        provider = build_provider_registry(client)["enterprise_ip_allow_list"]
        assert isinstance(provider, ResourceProvider)

        spec = ResourceSpec(
            kind="enterprise_ip_allow_list",
            key="office-cidr",
            attributes={
                "enterprise": "acme-corp",
                "name": "HQ Office",
                "allow_list_value": "198.51.100.0/24",
                "is_active": True,
            },
            source_file=Path("ip.toml"),
        )
        assert await provider.read(spec) is None

        created = await provider.create(spec)
        assert created.remote_id.startswith("acme-corp#")
        assert created.attributes["allow_list_value"] == "198.51.100.0/24"

        imported = await provider.import_resource("acme-corp:HQ Office")
        assert imported is not None
        assert imported.node_id == created.node_id

        updated = await provider.update(
            spec.model_copy(update={"attributes": {**spec.attributes, "is_active": False}}),
            created,
        )
        assert updated.attributes["is_active"] is False

        await provider.delete(spec, updated)
        assert await provider.read(spec) is None


@pytest.mark.asyncio
async def test_enterprise_organization_provider_create_and_import() -> None:
    project = ProjectConfig(name="ent-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        provider = build_provider_registry(client)["enterprise_organization"]
        assert isinstance(provider, ResourceProvider)

        spec = ResourceSpec(
            kind="enterprise_organization",
            key="acme-labs",
            attributes={
                "enterprise": "acme-corp",
                "login": "acme-labs",
                "profile_name": "Acme Labs",
                "billing_email": "billing@acme.example",
            },
            source_file=Path("ent.toml"),
        )
        assert await provider.read(spec) is None

        created = await provider.create(spec)
        assert created.remote_id == "acme-corp/acme-labs"
        assert created.attributes["login"] == "acme-labs"

        imported = await provider.import_resource("acme-corp/acme-labs")
        assert imported is not None
        assert imported.node_id == created.node_id

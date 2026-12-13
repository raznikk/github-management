"""Unit tests for the four core MVP providers against MockGitHubTransport."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_organization_provider_read_update_import() -> None:
    project = ProjectConfig(name="test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        provider = build_provider_registry(client)["organization"]
        spec = ResourceSpec(
            kind="organization",
            key="acme",
            attributes={"login": "acme", "description": "Acme Platform Org"},
            source_file=Path("org.toml"),
        )
        current = await provider.read(spec)
        assert current is not None
        assert current.remote_id == "acme"

        updated = await provider.update(spec, current)
        assert updated.attributes["description"] == "Acme Platform Org"

        imported = await provider.import_resource("acme")
        assert imported is not None
        assert imported.attributes["description"] == "Acme Platform Org"
        assert await provider.import_resource("nonexistent") is None


@pytest.mark.asyncio
async def test_team_provider_full_lifecycle() -> None:
    project = ProjectConfig(name="test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        provider = build_provider_registry(client)["team"]
        spec = ResourceSpec(
            kind="team",
            key="infra",
            attributes={
                "org": "acme",
                "name": "Infra Core",
                "privacy": "closed",
                "repos": {"acme/svc-billing": "maintain"},
            },
            source_file=Path("teams.toml"),
        )
        assert await provider.read(spec) is None

        created = await provider.create(spec)
        assert created.remote_id == "acme/infra-core"
        assert created.attributes["repos"]["acme/svc-billing"] == "maintain"

        spec_updated = spec.model_copy(
            update={"attributes": {**spec.attributes, "description": "Updated team"}}
        )
        updated = await provider.update(spec_updated, created)
        assert updated.attributes["description"] == "Updated team"

        await provider.delete(spec_updated, updated)
        assert await provider.read(spec_updated) is None


@pytest.mark.asyncio
async def test_repository_and_ruleset_providers_full_lifecycle() -> None:
    project = ProjectConfig(name="test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        registry = build_provider_registry(client)
        repo_provider = registry["repository"]
        rs_provider = registry["ruleset"]

        repo_spec = ResourceSpec(
            kind="repository",
            key="gateway",
            attributes={
                "org": "acme",
                "name": "svc-gateway",
                "visibility": "private",
                "delete_branch_on_merge": True,
                "topics": ["gateway", "edge"],
            },
            source_file=Path("repos.toml"),
        )
        assert await repo_provider.read(repo_spec) is None
        created_repo = await repo_provider.create(repo_spec)
        assert created_repo.remote_id == "acme/svc-gateway"
        assert created_repo.attributes["topics"] == ["gateway", "edge"]

        rs_spec = ResourceSpec(
            kind="ruleset",
            key="protect-main",
            attributes={
                "repository": "acme/svc-gateway",
                "name": "protect-main",
                "target": "branch",
                "enforcement": "active",
                "rules": [{"type": "non_fast_forward"}],
            },
            source_file=Path("rulesets.toml"),
        )
        assert await rs_provider.read(rs_spec) is None
        created_rs = await rs_provider.create(rs_spec)
        assert created_rs.remote_id.startswith("acme/svc-gateway#")

        imported_by_name = await rs_provider.import_resource("acme/svc-gateway:protect-main")
        assert imported_by_name is not None
        assert imported_by_name.remote_id == created_rs.remote_id

        rs_updated = await rs_provider.update(
            rs_spec.model_copy(
                update={"attributes": {**rs_spec.attributes, "enforcement": "evaluate"}}
            ),
            created_rs,
        )
        assert rs_updated.attributes["enforcement"] == "evaluate"

        await rs_provider.delete(rs_spec, rs_updated)
        assert await rs_provider.read(rs_spec) is None

        await repo_provider.delete(repo_spec, created_repo)
        assert await repo_provider.read(repo_spec) is None

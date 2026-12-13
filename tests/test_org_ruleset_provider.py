"""Unit tests for Phase 4.1: Organization Rulesets Provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_organization_ruleset_full_lifecycle() -> None:
    project = ProjectConfig(name="org-rs-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        provider = build_provider_registry(client)["organization_ruleset"]
        assert isinstance(provider, ResourceProvider)

        spec = ResourceSpec(
            kind="organization_ruleset",
            key="org-protect-main",
            attributes={
                "org": "acme",
                "name": "org-protect-main",
                "target": "branch",
                "enforcement": "active",
                "rules": [{"type": "non_fast_forward"}],
            },
            source_file=Path("org_rulesets.toml"),
        )
        assert await provider.read(spec) is None

        created = await provider.create(spec)
        assert created.remote_id.startswith("acme#")
        assert created.attributes["enforcement"] == "active"

        imported = await provider.import_resource("acme:org-protect-main")
        assert imported is not None
        assert imported.remote_id == created.remote_id

        updated = await provider.update(
            spec.model_copy(update={"attributes": {**spec.attributes, "enforcement": "evaluate"}}),
            created,
        )
        assert updated.attributes["enforcement"] == "evaluate"

        await provider.delete(spec, updated)
        assert await provider.read(spec) is None

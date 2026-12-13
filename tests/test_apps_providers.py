"""Unit tests for Phase 10: Enterprise & Organization GitHub App Installation providers."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_org_and_enterprise_app_installations_lifecycle() -> None:
    project = ProjectConfig(name="apps-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        reg = build_provider_registry(client)

        # Org App Installation
        org_app = reg["organization_app_installation"]
        assert isinstance(org_app, ResourceProvider)
        o_spec = ResourceSpec(
            kind="organization_app_installation",
            key="renovate",
            attributes={
                "org": "acme",
                "app_slug": "renovate",
                "client_id": "Iv1.mock123",
                "repository_selection": "selected",
                "repositories": ["svc-billing"],
            },
            source_file=Path("apps.toml"),
        )
        assert await org_app.read(o_spec) is None
        o_created = await org_app.create(o_spec)
        assert o_created.remote_id.startswith("acme#")
        o_upd = await org_app.update(
            o_spec.model_copy(
                update={"attributes": {**o_spec.attributes, "repository_selection": "all"}}
            ),
            o_created,
        )
        assert o_upd.attributes["repository_selection"] == "all"
        await org_app.delete(o_spec, o_upd)
        assert await org_app.read(o_spec) is None

        # Enterprise App Installation
        ent_app = reg["enterprise_app_installation"]
        assert isinstance(ent_app, ResourceProvider)
        e_spec = ResourceSpec(
            kind="enterprise_app_installation",
            key="gh-iac-bot",
            attributes={
                "enterprise": "acme-corp",
                "org": "acme",
                "app_slug": "gh-iac-bot",
                "client_id": "Iv1.ent456",
                "repository_selection": "all",
            },
            source_file=Path("apps.toml"),
        )
        assert await ent_app.read(e_spec) is None
        e_created = await ent_app.create(e_spec)
        assert e_created.remote_id.startswith("acme-corp/acme#")
        await ent_app.delete(e_spec, e_created)
        assert await ent_app.read(e_spec) is None

"""Tests for Phase 7: `managed = false` (Okta/IdP teams/groups) & Custom Organization Roles."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.core.diff import PlanAction, plan_resource
from gh_iac.core.loader import load_workspace
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


def test_managed_false_okta_team_is_read_only_and_never_created(tmp_path: Path) -> None:
    (tmp_path / "gh-iac.toml").write_text('name = "okta-test"\n', encoding="utf-8")
    (tmp_path / "teams.toml").write_text(
        '[team.okta-platform]\nmanaged = false\norg = "acme"\nslug = "platform"\n',
        encoding="utf-8",
    )

    ws = load_workspace(tmp_path)
    spec = ws.resources[0]
    assert spec.managed is False
    assert "managed" not in spec.attributes

    # When Okta team exists on GitHub -> NOOP (never UPDATE/CREATE)
    plan_ok = plan_resource(spec, {"org": "acme", "slug": "platform", "description": "Okta owned"})
    assert plan_ok.action == PlanAction.NOOP

    # When Okta team is missing on GitHub -> raises ValueError instead of trying to CREATE
    with pytest.raises(ValueError, match="managed = false"):
        plan_resource(spec, None)


@pytest.mark.asyncio
async def test_custom_organization_role_full_lifecycle() -> None:
    project = ProjectConfig(name="org-role-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        provider = build_provider_registry(client)["custom_organization_role"]
        assert isinstance(provider, ResourceProvider)

        spec = ResourceSpec(
            kind="custom_organization_role",
            key="ci-admin",
            attributes={
                "org": "acme",
                "name": "ci-admin",
                "description": "Manage org Actions & webhooks",
                "base_role": "none",
                "permissions": ["manage_organization_webhooks", "manage_actions_settings"],
            },
            source_file=Path("org_roles.toml"),
        )
        assert await provider.read(spec) is None
        created = await provider.create(spec)
        assert created.remote_id.startswith("acme#")
        assert "manage_organization_webhooks" in created.attributes["permissions"]

        updated = await provider.update(
            spec.model_copy(
                update={"attributes": {**spec.attributes, "description": "Updated CI admin"}}
            ),
            created,
        )
        assert updated.attributes["description"] == "Updated CI admin"

        await provider.delete(spec, updated)
        assert await provider.read(spec) is None

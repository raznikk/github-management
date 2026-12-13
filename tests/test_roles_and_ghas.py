"""Unit tests for Phase 3.2.3: Custom Repository Roles & GHAS Security Analysis."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_custom_repository_role_and_security_analysis_lifecycle() -> None:
    project = ProjectConfig(name="gov-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        registry = build_provider_registry(client)
        role_p = registry["custom_repository_role"]
        ghas_p = registry["security_analysis"]
        assert isinstance(role_p, ResourceProvider)
        assert isinstance(ghas_p, ResourceProvider)

        # Custom Repository Role
        role_spec = ResourceSpec(
            kind="custom_repository_role",
            key="release-manager",
            attributes={
                "org": "acme",
                "name": "release-manager",
                "base_role": "write",
                "permissions": ["manage_webhooks", "create_tag"],
            },
            source_file=Path("roles.toml"),
        )
        assert await role_p.read(role_spec) is None
        created = await role_p.create(role_spec)
        assert created.remote_id.startswith("acme#")
        assert created.attributes["base_role"] == "write"

        updated = await role_p.update(
            role_spec.model_copy(
                update={"attributes": {**role_spec.attributes, "base_role": "maintain"}}
            ),
            created,
        )
        assert updated.attributes["base_role"] == "maintain"

        await role_p.delete(role_spec, updated)
        assert await role_p.read(role_spec) is None

        # GHAS Security Analysis
        ghas_spec = ResourceSpec(
            kind="security_analysis",
            key="billing-ghas",
            attributes={
                "repository": "acme/svc-billing",
                "advanced_security": "enabled",
                "secret_scanning": "enabled",
                "secret_scanning_push_protection": "enabled",
            },
            source_file=Path("security.toml"),
        )
        current = await ghas_p.read(ghas_spec)
        assert current is not None
        assert current.attributes["secret_scanning"] == "disabled"

        enabled = await ghas_p.update(ghas_spec, current)
        assert enabled.attributes["advanced_security"] == "enabled"
        assert enabled.attributes["secret_scanning_push_protection"] == "enabled"

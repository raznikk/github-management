"""Unit tests for Phase 2.3: Enterprise Audit Stream & EMU/SCIM 2.0 providers."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.core.secrets import MASKED_VALUE
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_audit_stream_provider_crud_and_secret_masking() -> None:
    project = ProjectConfig(name="ent-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        provider = build_provider_registry(client)["enterprise_audit_stream"]
        assert isinstance(provider, ResourceProvider)

        spec = ResourceSpec(
            kind="enterprise_audit_stream",
            key="splunk",
            attributes={
                "enterprise": "acme-corp",
                "stream_type": "Splunk",
                "enabled": True,
                "vendor_specific": {
                    "domain": "splunk.acme.example",
                    "token": "splunk-hec-secret-token",
                },
            },
            source_file=Path("audit.toml"),
        )
        assert await provider.read(spec) is None

        created = await provider.create(spec)
        assert created.remote_id.startswith("acme-corp#")
        assert created.attributes["vendor_specific"]["token"] == MASKED_VALUE

        updated = await provider.update(
            spec.model_copy(update={"attributes": {**spec.attributes, "enabled": False}}),
            created,
        )
        assert updated.attributes["enabled"] is False

        await provider.delete(spec, updated)
        assert await provider.read(spec) is None


@pytest.mark.asyncio
async def test_emu_scim_user_group_and_team_mapping_lifecycle() -> None:
    project = ProjectConfig(name="ent-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        registry = build_provider_registry(client)
        user_p = registry["emu_scim_user"]
        group_p = registry["emu_external_group"]
        map_p = registry["emu_team_mapping"]
        assert isinstance(user_p, ResourceProvider)
        assert isinstance(group_p, ResourceProvider)
        assert isinstance(map_p, ResourceProvider)

        # SCIM User
        u_spec = ResourceSpec(
            kind="emu_scim_user",
            key="bob",
            attributes={
                "enterprise": "acme-corp",
                "user_name": "bob_acme",
                "display_name": "Bob Engineer",
                "active": True,
            },
            source_file=Path("emu.toml"),
        )
        u_created = await user_p.create(u_spec)
        assert u_created.attributes["user_name"] == "bob_acme"
        u_updated = await user_p.update(
            u_spec.model_copy(update={"attributes": {**u_spec.attributes, "active": False}}),
            u_created,
        )
        assert u_updated.attributes["active"] is False
        await user_p.delete(u_spec, u_updated)
        assert await user_p.read(u_spec) is None

        # SCIM Group
        g_spec = ResourceSpec(
            kind="emu_external_group",
            key="idp-sec",
            attributes={"enterprise": "acme-corp", "display_name": "idp-security"},
            source_file=Path("emu.toml"),
        )
        g_created = await group_p.create(g_spec)
        assert g_created.attributes["display_name"] == "idp-security"

        # Team Mapping
        m_spec = ResourceSpec(
            kind="emu_team_mapping",
            key="sec-link",
            attributes={
                "org": "acme",
                "team_slug": "security",
                "group_id": g_created.node_id,
                "group_name": "idp-security",
            },
            source_file=Path("emu.toml"),
        )
        m_created = await map_p.create(m_spec)
        assert m_created.attributes["group_name"] == "idp-security"
        await map_p.delete(m_spec, m_created)
        assert await map_p.read(m_spec) is None

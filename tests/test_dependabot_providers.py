"""Unit tests for Phase 11: Dependabot Secrets (Libsodium) & Repository Settings."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.core.secrets import MASKED_VALUE
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_dependabot_secrets_and_settings_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NPM_REGISTRY_TOKEN", "npm-super-secret")
    project = ProjectConfig(name="dep-test", target=TargetConfig(mock=True))

    async with GitHubClient.from_project(project) as client:
        reg = build_provider_registry(client)

        # Dependabot Org Secret
        dos = reg["dependabot_org_secret"]
        assert isinstance(dos, ResourceProvider)
        dos_spec = ResourceSpec(
            kind="dependabot_org_secret",
            key="npm-token",
            attributes={
                "org": "acme",
                "name": "NPM_TOKEN",
                "visibility": "private",
                "value_from": "env:NPM_REGISTRY_TOKEN",
            },
            source_file=Path("dependabot.toml"),
        )
        dos_created = await dos.create(dos_spec)
        assert dos_created.attributes["value"] == MASKED_VALUE
        assert "npm-super-secret" not in str(dos_created.attributes)
        await dos.delete(dos_spec, dos_created)
        assert await dos.read(dos_spec) is None

        # Dependabot Repo Secret
        drs = reg["dependabot_repo_secret"]
        assert isinstance(drs, ResourceProvider)
        drs_spec = ResourceSpec(
            kind="dependabot_repo_secret",
            key="pypi-token",
            attributes={
                "repository": "acme/svc-billing",
                "name": "PYPI_TOKEN",
                "value_from": "env:NPM_REGISTRY_TOKEN",
            },
            source_file=Path("dependabot.toml"),
        )
        drs_created = await drs.create(drs_spec)
        assert drs_created.attributes["value"] == MASKED_VALUE
        await drs.delete(drs_spec, drs_created)
        assert await drs.read(drs_spec) is None

        # Dependabot Settings (vulnerability alerts & automated security fixes)
        ds = reg["dependabot_settings"]
        assert isinstance(ds, ResourceProvider)
        ds_spec = ResourceSpec(
            kind="dependabot_settings",
            key="billing-dep",
            attributes={
                "repository": "acme/svc-billing",
                "vulnerability_alerts": True,
                "automated_security_fixes": True,
            },
            source_file=Path("dependabot.toml"),
        )
        cur = await ds.read(ds_spec)
        assert cur is not None
        assert cur.attributes["vulnerability_alerts"] is False

        enabled = await ds.update(ds_spec, cur)
        assert enabled.attributes["vulnerability_alerts"] is True
        assert enabled.attributes["automated_security_fixes"] is True

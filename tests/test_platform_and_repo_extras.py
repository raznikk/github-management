"""Unit tests for Phase 8: Copilot Enterprise, Codespaces, Repo Webhooks & Deploy Keys."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.core.secrets import MASKED_VALUE
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_copilot_codespaces_repo_webhook_and_deploy_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPO_HOOK_SECRET", "repo-hmac-secret")
    project = ProjectConfig(name="platform-test", target=TargetConfig(mock=True))

    async with GitHubClient.from_project(project) as client:
        reg = build_provider_registry(client)

        # Copilot Enterprise Policy
        cp = reg["copilot_enterprise_policy"]
        assert isinstance(cp, ResourceProvider)
        cp_spec = ResourceSpec(
            kind="copilot_enterprise_policy",
            key="acme-corp",
            attributes={
                "enterprise": "acme-corp",
                "seat_management_setting": "assign_all",
                "public_code_suggestions": "block",
            },
            source_file=Path("copilot.toml"),
        )
        cp_cur = await cp.read(cp_spec)
        assert cp_cur is not None
        cp_upd = await cp.update(cp_spec, cp_cur)
        assert cp_upd.attributes["seat_management_setting"] == "assign_all"

        # Codespaces Org Policy
        cs = reg["codespaces_policy"]
        assert isinstance(cs, ResourceProvider)
        cs_spec = ResourceSpec(
            kind="codespaces_policy",
            key="acme",
            attributes={"org": "acme", "visibility": "all_members", "idle_timeout_minutes": 15},
            source_file=Path("codespaces.toml"),
        )
        cs_cur = await cs.read(cs_spec)
        assert cs_cur is not None
        cs_upd = await cs.update(cs_spec, cs_cur)
        assert cs_upd.attributes["idle_timeout_minutes"] == 15

        # Repo Webhook
        rw = reg["repository_webhook"]
        assert isinstance(rw, ResourceProvider)
        rw_spec = ResourceSpec(
            kind="repository_webhook",
            key="deploy-hook",
            attributes={
                "repository": "acme/svc-billing",
                "url": "https://deploy.acme.example/hook",
                "events": ["release"],
                "secret_from": "env:REPO_HOOK_SECRET",
            },
            source_file=Path("hooks.toml"),
        )
        rw_created = await rw.create(rw_spec)
        assert rw_created.attributes["secret"] == MASKED_VALUE
        assert "repo-hmac-secret" not in str(rw_created.attributes)
        await rw.delete(rw_spec, rw_created)
        assert await rw.read(rw_spec) is None

        # Repo Deploy Key
        dk = reg["repository_deploy_key"]
        assert isinstance(dk, ResourceProvider)
        dk_spec = ResourceSpec(
            kind="repository_deploy_key",
            key="ci-ro",
            attributes={
                "repository": "acme/svc-billing",
                "title": "CI Read-Only",
                "key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMockKey ci@acme",
                "read_only": True,
            },
            source_file=Path("keys.toml"),
        )
        dk_created = await dk.create(dk_spec)
        assert dk_created.attributes["read_only"] is True
        await dk.delete(dk_spec, dk_created)
        assert await dk.read(dk_spec) is None

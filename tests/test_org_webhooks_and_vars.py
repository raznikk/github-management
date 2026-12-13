"""Unit tests for Phase 4.3: Organization Webhooks & Actions Variables."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.core.secrets import MASKED_VALUE
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_org_webhook_and_variable_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORG_HOOK_SECRET", "hmac-top-secret")
    project = ProjectConfig(name="org-hv-test", target=TargetConfig(mock=True))

    async with GitHubClient.from_project(project) as client:
        registry = build_provider_registry(client)
        hook_p = registry["organization_webhook"]
        var_p = registry["organization_variable"]
        assert isinstance(hook_p, ResourceProvider)
        assert isinstance(var_p, ResourceProvider)

        # Org Webhook
        h_spec = ResourceSpec(
            kind="organization_webhook",
            key="ci-hook",
            attributes={
                "org": "acme",
                "url": "https://hooks.acme.example/github",
                "events": ["push", "pull_request"],
                "secret_from": "env:ORG_HOOK_SECRET",
            },
            source_file=Path("hooks.toml"),
        )
        assert await hook_p.read(h_spec) is None
        h_created = await hook_p.create(h_spec)
        assert h_created.remote_id.startswith("acme#")
        assert h_created.attributes["secret"] == MASKED_VALUE
        assert "hmac-top-secret" not in str(h_created.attributes)

        h_updated = await hook_p.update(
            h_spec.model_copy(update={"attributes": {**h_spec.attributes, "active": False}}),
            h_created,
        )
        assert h_updated.attributes["active"] is False
        await hook_p.delete(h_spec, h_updated)
        assert await hook_p.read(h_spec) is None

        # Org Actions Variable
        v_spec = ResourceSpec(
            kind="organization_variable",
            key="default-region",
            attributes={
                "org": "acme",
                "name": "DEFAULT_REGION",
                "value": "us-east-1",
                "visibility": "private",
            },
            source_file=Path("vars.toml"),
        )
        assert await var_p.read(v_spec) is None
        v_created = await var_p.create(v_spec)
        assert v_created.remote_id == "acme/DEFAULT_REGION"
        assert v_created.attributes["value"] == "us-east-1"

        v_updated = await var_p.update(
            v_spec.model_copy(update={"attributes": {**v_spec.attributes, "value": "us-west-2"}}),
            v_created,
        )
        assert v_updated.attributes["value"] == "us-west-2"
        await var_p.delete(v_spec, v_updated)
        assert await var_p.read(v_spec) is None

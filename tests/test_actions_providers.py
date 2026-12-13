"""Unit tests for Phase 9: GitHub Actions Policies, Runner Groups & Repo Variables."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_actions_policies_runner_groups_and_repo_variables() -> None:
    project = ProjectConfig(name="actions-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        reg = build_provider_registry(client)

        # Enterprise / Org / Repo Actions policies
        for kind, attr_key, attr_val in (
            ("enterprise_actions_policy", "enterprise", "acme-corp"),
            ("organization_actions_policy", "org", "acme"),
            ("repository_actions_policy", "repository", "acme/svc-billing"),
        ):
            p = reg[kind]  # type: ignore[index]
            assert isinstance(p, ResourceProvider)
            spec = ResourceSpec(
                kind=kind,  # type: ignore[arg-type]
                key="policy",
                attributes={attr_key: attr_val, "enabled": True, "allowed_actions": "selected"},
                source_file=Path("actions.toml"),
            )
            cur = await p.read(spec)
            assert cur is not None
            upd = await p.update(spec, cur)
            assert upd.attributes["allowed_actions"] == "selected"

        # Enterprise & Org Runner Groups
        for kind, attr_key, attr_val in (
            ("enterprise_runner_group", "enterprise", "acme-corp"),
            ("organization_runner_group", "org", "acme"),
        ):
            rg = reg[kind]  # type: ignore[index]
            assert isinstance(rg, ResourceProvider)
            rg_spec = ResourceSpec(
                kind=kind,  # type: ignore[arg-type]
                key="linux-runners",
                attributes={
                    attr_key: attr_val,
                    "name": "linux-runners",
                    "visibility": "selected",
                    "allows_public_repositories": False,
                },
                source_file=Path("runners.toml"),
            )
            created = await rg.create(rg_spec)
            assert created.attributes["name"] == "linux-runners"
            await rg.delete(rg_spec, created)
            assert await rg.read(rg_spec) is None

        # Repo Actions Variable
        rv = reg["repository_variable"]
        assert isinstance(rv, ResourceProvider)
        rv_spec = ResourceSpec(
            kind="repository_variable",
            key="deploy-env",
            attributes={"repository": "acme/svc-billing", "name": "DEPLOY_ENV", "value": "prod"},
            source_file=Path("vars.toml"),
        )
        rv_created = await rv.create(rv_spec)
        assert rv_created.attributes["value"] == "prod"
        rv_upd = await rv.update(
            rv_spec.model_copy(update={"attributes": {**rv_spec.attributes, "value": "staging"}}),
            rv_created,
        )
        assert rv_upd.attributes["value"] == "staging"
        await rv.delete(rv_spec, rv_upd)
        assert await rv.read(rv_spec) is None

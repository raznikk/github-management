"""Unit tests for Phase 13: Repository Collaborators, Autolinks & GitHub Pages."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry


@pytest.mark.asyncio
async def test_repo_collaborator_autolink_and_pages_lifecycle() -> None:
    project = ProjectConfig(name="repo-extras-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        reg = build_provider_registry(client)

        # Collaborator (GraphQL reads)
        cp = reg["repository_collaborator"]
        assert isinstance(cp, ResourceProvider)
        c_spec = ResourceSpec(
            kind="repository_collaborator",
            key="octocat",
            attributes={"repository": "acme/svc-billing", "username": "octocat", "permission": "push"},
            source_file=Path("collab.toml"),
        )
        assert await cp.read(c_spec) is None
        c_created = await cp.create(c_spec)
        assert c_created.attributes["permission"] == "push"
        assert await cp.import_resource("acme/svc-billing/octocat") is not None
        await cp.delete(c_spec, c_created)
        assert await cp.read(c_spec) is None

        # Autolink
        ap = reg["repository_autolink"]
        assert isinstance(ap, ResourceProvider)
        a_spec = ResourceSpec(
            kind="repository_autolink",
            key="jira",
            attributes={
                "repository": "acme/svc-billing",
                "key_prefix": "JIRA-",
                "url_template": "https://jira.acme.example/browse/JIRA-<num>",
            },
            source_file=Path("autolinks.toml"),
        )
        a_created = await ap.create(a_spec)
        assert a_created.attributes["key_prefix"] == "JIRA-"
        await ap.delete(a_spec, a_created)
        assert await ap.read(a_spec) is None

        # GitHub Pages
        pp = reg["repository_pages"]
        assert isinstance(pp, ResourceProvider)
        p_spec = ResourceSpec(
            kind="repository_pages",
            key="billing-docs",
            attributes={
                "repository": "acme/svc-billing",
                "branch": "main",
                "path": "/docs",
                "cname": "billing.acme.example",
                "https_enforced": True,
            },
            source_file=Path("pages.toml"),
        )
        assert await pp.read(p_spec) is None
        p_created = await pp.create(p_spec)
        assert p_created.attributes["cname"] == "billing.acme.example"
        p_upd = await pp.update(
            p_spec.model_copy(update={"attributes": {**p_spec.attributes, "path": "/"}}),
            p_created,
        )
        assert p_upd.attributes["path"] == "/"
        await pp.delete(p_spec, p_upd)
        assert await pp.read(p_spec) is None

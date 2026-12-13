"""Unit tests for the seeded local mock GitHub API transport and fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ProjectConfig, TargetConfig


@pytest.mark.asyncio
async def test_mock_org_team_repo_ruleset_crud() -> None:
    project = ProjectConfig(name="sandbox", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        # Read & update seeded org
        org = await client.rest_request("GET", "/orgs/acme")
        assert org["login"] == "acme"
        assert org["two_factor_requirement_enabled"] is True

        updated_org = await client.rest_request(
            "PATCH", "/orgs/acme", json={"description": "Updated Acme"}
        )
        assert updated_org["description"] == "Updated Acme"

        # Create, read, update, assign repo, delete team
        created_team = await client.rest_request(
            "POST", "/orgs/acme/teams", json={"name": "Data Platform", "privacy": "closed"}
        )
        assert created_team["slug"] == "data-platform"
        await client.rest_request(
            "PUT",
            "/orgs/acme/teams/data-platform/repos/acme/svc-billing",
            json={"permission": "push"},
        )
        fetched_team = await client.rest_request("GET", "/orgs/acme/teams/data-platform")
        assert fetched_team["repos"]["acme/svc-billing"] == "push"
        await client.rest_request("DELETE", "/orgs/acme/teams/data-platform")
        with pytest.raises(GitHubAPIError) as exc_info:
            await client.rest_request("GET", "/orgs/acme/teams/data-platform")
        assert exc_info.value.status_code == 404

        # Create repo, update topics, create/update/delete ruleset
        repo = await client.rest_request(
            "POST",
            "/orgs/acme/repos",
            json={"name": "svc-payments", "visibility": "private"},
        )
        assert repo["full_name"] == "acme/svc-payments"
        topics = await client.rest_request(
            "PUT",
            "/repos/acme/svc-payments/topics",
            json={"names": ["payments", "pci"]},
        )
        assert topics["names"] == ["payments", "pci"]

        rs = await client.rest_request(
            "POST",
            "/repos/acme/svc-payments/rulesets",
            json={"name": "protect-main", "target": "branch", "enforcement": "active"},
        )
        rs_id = rs["id"]
        updated_rs = await client.rest_request(
            "PUT",
            f"/repos/acme/svc-payments/rulesets/{rs_id}",
            json={"enforcement": "evaluate"},
        )
        assert updated_rs["enforcement"] == "evaluate"
        await client.rest_request("DELETE", f"/repos/acme/svc-payments/rulesets/{rs_id}")
        assert await client.rest_request("GET", "/repos/acme/svc-payments/rulesets") == []


@pytest.mark.asyncio
async def test_mock_graphql_and_rate_limit_headers() -> None:
    project = ProjectConfig(name="sandbox", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        data = await client.graphql(
            "query($login: String!, $owner: String!, $name: String!) "
            "{ viewer { login } organization(login: $login) { login } "
            "repository(owner: $owner, name: $name) { name } rateLimit { remaining cost } }",
            variables={"login": "acme", "owner": "acme", "name": "svc-billing"},
        )
        assert data["viewer"]["login"] == "gh-iac-mock-bot"
        assert data["organization"]["login"] == "acme"
        assert data["repository"]["name"] == "svc-billing"
        assert client.rate_limit.remaining is not None
        assert client.rate_limit.last_cost == 1


@pytest.mark.asyncio
async def test_mock_state_file_persists_across_sessions(tmp_path: Path) -> None:
    state_file = tmp_path / "mock-db.json"
    project = ProjectConfig(name="sandbox")

    # Session 1: create a repo with mock_override=True
    async with GitHubClient.from_project(
        project, mock_override=True, mock_state_file=state_file
    ) as client1:
        await client1.rest_request(
            "POST", "/orgs/acme/repos", json={"name": "svc-persisted", "visibility": "internal"}
        )

    assert state_file.is_file()

    # Session 2: verify repo persisted across client restart
    async with GitHubClient.from_project(
        project, mock_override=True, mock_state_file=state_file
    ) as client2:
        repo = await client2.rest_request("GET", "/repos/acme/svc-persisted")
        assert repo["visibility"] == "internal"

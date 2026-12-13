"""Unit tests for Phase 2.1: Enterprise schema, DAG hierarchy, and mock GraphQL/SCIM."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.core.dag import infer_dependencies


def test_enterprise_dag_hierarchy_ordering() -> None:
    resources = [
        ResourceSpec(
            kind="emu_team_mapping",
            key="platform-link",
            attributes={"org": "acme", "team_slug": "platform", "group_name": "idp-platform-eng"},
            source_file=Path("emu.toml"),
        ),
        ResourceSpec(
            kind="team",
            key="platform",
            attributes={"org": "acme", "slug": "platform"},
            source_file=Path("teams.toml"),
        ),
        ResourceSpec(
            kind="emu_external_group",
            key="idp-platform",
            attributes={"enterprise": "acme-corp", "display_name": "idp-platform-eng"},
            source_file=Path("emu.toml"),
        ),
        ResourceSpec(
            kind="organization",
            key="acme",
            attributes={"login": "acme"},
            source_file=Path("orgs.toml"),
        ),
        ResourceSpec(
            kind="enterprise_organization",
            key="acme",
            attributes={"enterprise": "acme-corp", "login": "acme"},
            source_file=Path("ent.toml"),
        ),
        ResourceSpec(
            kind="enterprise_policy",
            key="acme-corp",
            attributes={"enterprise": "acme-corp"},
            source_file=Path("ent.toml"),
        ),
    ]
    batches = infer_dependencies(resources).topological_batches()
    flat = [item for batch in batches for item in batch]
    assert flat.index("enterprise_policy.acme-corp") < flat.index("enterprise_organization.acme")
    assert flat.index("enterprise_organization.acme") < flat.index("organization.acme")
    assert flat.index("organization.acme") < flat.index("team.platform")
    assert flat.index("team.platform") < flat.index("emu_team_mapping.platform-link")
    assert flat.index("emu_external_group.idp-platform") < flat.index(
        "emu_team_mapping.platform-link"
    )


@pytest.mark.asyncio
async def test_mock_enterprise_graphql_queries_and_mutations() -> None:
    project = ProjectConfig(name="ent-sandbox", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        data = await client.graphql(
            "query($slug: String!) { enterprise(slug: $slug) { id slug ownerInfo { "
            "defaultRepositoryPermissionSetting ipAllowListEntries(first: 10) { nodes { id name } } "
            "} } }",
            variables={"slug": "acme-corp"},
        )
        ent = data["enterprise"]
        ent_id = ent["id"]
        assert ent["slug"] == "acme-corp"
        assert ent["ownerInfo"]["defaultRepositoryPermissionSetting"] == "READ"

        # Update enterprise policy setting
        upd = await client.graphql(
            "mutation($input: UpdateEnterpriseDefaultRepositoryPermissionSettingInput!) { "
            "updateEnterpriseDefaultRepositoryPermissionSetting(input: $input) { enterprise { "
            "ownerInfo { defaultRepositoryPermissionSetting } } } }",
            variables={"input": {"enterpriseId": ent_id, "settingValue": "NONE"}},
        )
        assert (
            upd["updateEnterpriseDefaultRepositoryPermissionSetting"]["enterprise"]["ownerInfo"][
                "defaultRepositoryPermissionSetting"
            ]
            == "NONE"
        )

        # Create, update, delete IP allow list entry
        created = await client.graphql(
            "mutation($input: CreateIpAllowListEntryInput!) { "
            "createIpAllowListEntry(input: $input) { ipAllowListEntry { id name allowListValue isActive } } }",
            variables={
                "input": {
                    "ownerId": ent_id,
                    "allowListValue": "198.51.100.0/24",
                    "name": "Office",
                    "isActive": True,
                }
            },
        )
        entry_id = created["createIpAllowListEntry"]["ipAllowListEntry"]["id"]

        updated = await client.graphql(
            "mutation($input: UpdateIpAllowListEntryInput!) { "
            "updateIpAllowListEntry(input: $input) { ipAllowListEntry { id isActive } } }",
            variables={"input": {"ipAllowListEntryId": entry_id, "isActive": False}},
        )
        assert updated["updateIpAllowListEntry"]["ipAllowListEntry"]["isActive"] is False

        await client.graphql(
            "mutation($input: DeleteIpAllowListEntryInput!) { "
            "deleteIpAllowListEntry(input: $input) { ipAllowListEntry { id } } }",
            variables={"input": {"ipAllowListEntryId": entry_id}},
        )

        # Create enterprise organization
        org_res = await client.graphql(
            "mutation($input: CreateEnterpriseOrganizationInput!) { "
            "createEnterpriseOrganization(input: $input) { organization { id login } } }",
            variables={
                "input": {
                    "enterpriseId": ent_id,
                    "login": "acme-labs",
                    "profileName": "Acme Labs",
                    "billingEmail": "billing@acme.example",
                }
            },
        )
        assert org_res["createEnterpriseOrganization"]["organization"]["login"] == "acme-labs"


@pytest.mark.asyncio
async def test_mock_audit_streams_and_emu_scim() -> None:
    project = ProjectConfig(name="ent-sandbox", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        # Audit stream CRUD
        streams = await client.rest_request("GET", "/enterprises/acme-corp/audit-log/streams")
        assert len(streams) == 1
        created = await client.rest_request(
            "POST",
            "/enterprises/acme-corp/audit-log/streams",
            json={"stream_type": "Splunk", "enabled": True, "vendor_specific": {"domain": "splunk.acme"}},
        )
        sid = created["id"]
        await client.rest_request("DELETE", f"/enterprises/acme-corp/audit-log/streams/{sid}")

        # SCIM Users & Groups
        user = await client.rest_request(
            "POST",
            "/scim/v2/enterprises/acme-corp/Users",
            json={"userName": "bob_acme", "displayName": "Bob", "active": True},
        )
        assert user["userName"] == "bob_acme"
        await client.rest_request("DELETE", f"/scim/v2/enterprises/acme-corp/Users/{user['id']}")

        # EMU Team External Group mapping
        mapped = await client.rest_request(
            "PATCH",
            "/orgs/acme/teams/security/external-groups",
            json={"group_id": "scim-grp-1", "group_name": "idp-platform-eng"},
        )
        assert mapped["group_name"] == "idp-platform-eng"

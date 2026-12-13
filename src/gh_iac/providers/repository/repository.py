"""GitHub Repository resource provider (GraphQL-first for read/create/update, REST for delete)."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.providers.base import RemoteResource

_GET_ORG_ID_QUERY = """
query GetOrgId($login: String!) {
  organization(login: $login) { id }
  rateLimit { limit remaining cost }
}
"""

_REPO_FIELDS_FRAGMENT = """
id
databaseId
name
nameWithOwner
description
visibility
defaultBranchRef { name }
deleteBranchOnMerge
squashMergeAllowed
mergeCommitAllowed
rebaseMergeAllowed
hasIssuesEnabled
hasWikiEnabled
isArchived
repositoryTopics(first: 50) { nodes { topic { name } } }
"""

_GET_REPO_QUERY = f"""
query GetRepository($owner: String!, $name: String!) {{
  repository(owner: $owner, name: $name) {{
    {_REPO_FIELDS_FRAGMENT}
  }}
  rateLimit {{ limit remaining cost }}
}}
"""

_CREATE_REPO_MUTATION = f"""
mutation CreateRepository($input: CreateRepositoryInput!) {{
  createRepository(input: $input) {{
    repository {{ {_REPO_FIELDS_FRAGMENT} }}
  }}
  rateLimit {{ limit remaining cost }}
}}
"""

_UPDATE_REPO_MUTATION = f"""
mutation UpdateRepository($input: UpdateRepositoryInput!) {{
  updateRepository(input: $input) {{
    repository {{ {_REPO_FIELDS_FRAGMENT} }}
  }}
  rateLimit {{ limit remaining cost }}
}}
"""

_UPDATE_TOPICS_MUTATION = f"""
mutation UpdateTopics($input: UpdateTopicsInput!) {{
  updateTopics(input: $input) {{
    repository {{ {_REPO_FIELDS_FRAGMENT} }}
  }}
  rateLimit {{ limit remaining cost }}
}}
"""


class RepositoryProvider:
    """Manages GitHub Repositories via GraphQL (with REST fallback only for DELETE)."""

    kind: ResourceKind = "repository"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _owner_and_name(self, spec: ResourceSpec) -> tuple[str, str]:
        org = str(spec.attributes["org"])
        name = str(spec.attributes.get("name", spec.key))
        return org, name

    def _from_graphql(self, data: dict[str, Any]) -> RemoteResource:
        full_name = str(data["nameWithOwner"])
        org = full_name.split("/", 1)[0]
        topics = [
            str(n["topic"]["name"])
            for n in data.get("repositoryTopics", {}).get("nodes", [])
            if n.get("topic")
        ]
        default_branch = (data.get("defaultBranchRef") or {}).get("name", "main")
        return RemoteResource(
            remote_id=full_name,
            node_id=data.get("id"),
            attributes={
                "org": org,
                "name": data.get("name"),
                "description": data.get("description") or "",
                "visibility": str(data.get("visibility", "PRIVATE")).lower(),
                "default_branch": default_branch,
                "delete_branch_on_merge": data.get("deleteBranchOnMerge", False),
                "allow_squash_merge": data.get("squashMergeAllowed", True),
                "allow_merge_commit": data.get("mergeCommitAllowed", True),
                "allow_rebase_merge": data.get("rebaseMergeAllowed", True),
                "has_issues": data.get("hasIssuesEnabled", True),
                "has_wiki": data.get("hasWikiEnabled", True),
                "archived": data.get("isArchived", False),
                "topics": topics,
            },
        )

    def _build_update_input(self, node_id: str, attrs: dict[str, Any]) -> dict[str, Any]:
        mapping = {
            "description": "description",
            "has_issues": "hasIssuesEnabled",
            "has_wiki": "hasWikiEnabled",
            "delete_branch_on_merge": "deleteBranchOnMerge",
            "allow_squash_merge": "squashMergeAllowed",
            "allow_merge_commit": "mergeCommitAllowed",
            "allow_rebase_merge": "rebaseMergeAllowed",
        }
        payload: dict[str, Any] = {"repositoryId": node_id}
        for toml_key, gql_key in mapping.items():
            if toml_key in attrs:
                payload[gql_key] = attrs[toml_key]
        return payload

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        org, name = self._owner_and_name(spec)
        return await self.import_resource(f"{org}/{name}")

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        org, name = self._owner_and_name(spec)
        org_data = await self.client.graphql(_GET_ORG_ID_QUERY, variables={"login": org})
        owner_id = (org_data.get("organization") or {}).get("id")
        if not owner_id:
            raise ValueError(f"Organization '{org}' not found when creating repository '{name}'.")

        create_input: dict[str, Any] = {
            "ownerId": owner_id,
            "name": name,
            "visibility": str(spec.attributes.get("visibility", "private")).upper(),
            "description": spec.attributes.get("description", ""),
            "hasIssuesEnabled": spec.attributes.get("has_issues", True),
            "hasWikiEnabled": spec.attributes.get("has_wiki", True),
        }
        created_data = await self.client.graphql(
            _CREATE_REPO_MUTATION, variables={"input": create_input}
        )
        repo_gql = created_data["createRepository"]["repository"]
        node_id = str(repo_gql["id"])

        # Apply merge/branch settings via updateRepository if specified
        update_input = self._build_update_input(node_id, spec.attributes)
        if len(update_input) > 1:
            upd = await self.client.graphql(
                _UPDATE_REPO_MUTATION, variables={"input": update_input}
            )
            repo_gql = upd["updateRepository"]["repository"]

        # Apply topics via updateTopics if specified
        topics = spec.attributes.get("topics")
        if isinstance(topics, list) and topics:
            top = await self.client.graphql(
                _UPDATE_TOPICS_MUTATION,
                variables={"input": {"repositoryId": node_id, "topicNames": topics}},
            )
            repo_gql = top["updateTopics"]["repository"]

        return self._from_graphql(repo_gql)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        if not current.node_id:
            raise ValueError(f"Repository '{current.remote_id}' is missing GraphQL node_id.")
        repo_gql: dict[str, Any] | None = None

        update_input = self._build_update_input(current.node_id, spec.attributes)
        if len(update_input) > 1:
            upd = await self.client.graphql(
                _UPDATE_REPO_MUTATION, variables={"input": update_input}
            )
            repo_gql = upd["updateRepository"]["repository"]

        if "topics" in spec.attributes and isinstance(spec.attributes["topics"], list):
            top = await self.client.graphql(
                _UPDATE_TOPICS_MUTATION,
                variables={
                    "input": {
                        "repositoryId": current.node_id,
                        "topicNames": spec.attributes["topics"],
                    }
                },
            )
            repo_gql = top["updateTopics"]["repository"]

        if repo_gql is not None:
            return self._from_graphql(repo_gql)
        reloaded = await self.import_resource(current.remote_id)
        assert reloaded is not None
        return reloaded

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        # REST fallback: GitHub GraphQL intentionally does not expose deleteRepository.
        _ = spec
        owner, name = current.remote_id.split("/", 1)
        await self.client.rest_request("DELETE", f"/repos/{owner}/{name}")

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        if "/" not in identifier:
            raise ValueError("Repository identifier must be in '<owner>/<name>' format.")
        owner, name = identifier.split("/", 1)
        data = await self.client.graphql(
            _GET_REPO_QUERY, variables={"owner": owner, "name": name}
        )
        repo = data.get("repository")
        if repo is None:
            return None
        return self._from_graphql(repo)

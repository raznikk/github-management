"""Stateful in-memory mock GitHub API transport for `--mock` sandbox and tests."""

from __future__ import annotations

import json
import re
import time
from base64 import b64encode
from pathlib import Path
from typing import Any

import httpx
from nacl import public

from gh_iac.core.secrets import SecretString
from gh_iac.mock.fixtures import default_seed_data


class MockAuthProvider:
    """Auth provider for `--mock` mode that requires no live credentials."""

    async def get_token(self, client: httpx.AsyncClient) -> SecretString:
        _ = client
        return SecretString("ghp_mock_sandbox_token")


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


class MockGitHubTransport(httpx.AsyncBaseTransport):
    """In-memory stateful `httpx.AsyncBaseTransport` simulating GitHub REST & GraphQL APIs."""

    def __init__(
        self,
        *,
        seed_data: dict[str, Any] | None = None,
        state_file: Path | None = None,
    ) -> None:
        self.state_file = state_file
        if state_file is not None and state_file.is_file():
            self.db: dict[str, Any] = json.loads(state_file.read_text(encoding="utf-8"))
        else:
            self.db = seed_data if seed_data is not None else default_seed_data()
        self.remaining = 5000
        self._mock_priv_key = public.PrivateKey.generate()
        self._mock_pub_key_b64 = b64encode(bytes(self._mock_priv_key.public_key)).decode("ascii")

    def _persist(self) -> None:
        if self.state_file is None:
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(self.db, indent=2), encoding="utf-8")

    def _next_id(self) -> int:
        val = int(self.db.get("next_id", 5000))
        self.db["next_id"] = val + 1
        return val

    def _response(self, status_code: int, payload: Any = None) -> httpx.Response:
        self.remaining = max(0, self.remaining - 1)
        headers = {
            "X-RateLimit-Limit": "5000",
            "X-RateLimit-Remaining": str(self.remaining),
            "X-RateLimit-Reset": str(int(time.time()) + 3600),
            "Content-Type": "application/json",
        }
        if status_code == 204 or payload is None:
            return httpx.Response(status_code, headers=headers)
        return httpx.Response(status_code, json=payload, headers=headers)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        method = request.method.upper()
        path = request.url.path
        # Strip GHES /api/v3 prefix if present
        if path.startswith("/api/v3"):
            path = path[len("/api/v3") :]
        body: dict[str, Any] = {}
        if request.content:
            try:
                body = json.loads(request.content.decode("utf-8"))
            except json.JSONDecodeError:
                return self._response(400, {"message": "Invalid JSON body"})

        if path in {"/graphql", "/api/graphql"} and method == "POST":
            return self._handle_graphql(body)

        # Organizations: /orgs/{org}
        m = re.fullmatch(r"/orgs/([^/]+)", path)
        if m:
            return self._handle_org(method, m.group(1), body)

        # Teams list/create: /orgs/{org}/teams
        m = re.fullmatch(r"/orgs/([^/]+)/teams", path)
        if m:
            return self._handle_teams_collection(method, m.group(1), body)

        # Single team: /orgs/{org}/teams/{slug}
        m = re.fullmatch(r"/orgs/([^/]+)/teams/([^/]+)", path)
        if m:
            return self._handle_team(method, m.group(1), m.group(2), body)

        # Team repo permission: /orgs/{org}/teams/{slug}/repos/{owner}/{repo}
        m = re.fullmatch(r"/orgs/([^/]+)/teams/([^/]+)/repos/([^/]+)/([^/]+)", path)
        if m:
            return self._handle_team_repo(
                method, m.group(1), m.group(2), f"{m.group(3)}/{m.group(4)}", body
            )

        # Org repos list/create: /orgs/{org}/repos
        m = re.fullmatch(r"/orgs/([^/]+)/repos", path)
        if m:
            return self._handle_org_repos(method, m.group(1), body)

        # Single repo: /repos/{owner}/{repo}
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)", path)
        if m:
            return self._handle_repo(method, m.group(1), m.group(2), body)

        # Repo topics: /repos/{owner}/{repo}/topics
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/topics", path)
        if m:
            return self._handle_repo_topics(method, m.group(1), m.group(2), body)

        # Repo rulesets collection: /repos/{owner}/{repo}/rulesets
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/rulesets", path)
        if m:
            return self._handle_rulesets_collection(method, m.group(1), m.group(2), body)

        # Single ruleset: /repos/{owner}/{repo}/rulesets/{id}
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/rulesets/(\d+)", path)
        if m:
            return self._handle_ruleset(method, m.group(1), m.group(2), int(m.group(3)), body)

        # Enterprise Audit Log Streams: /enterprises/{slug}/audit-log/streams[/{id}]
        m = re.fullmatch(r"/enterprises/([^/]+)/audit-log/streams", path)
        if m:
            return self._handle_audit_streams(method, m.group(1), body)
        m = re.fullmatch(r"/enterprises/([^/]+)/audit-log/streams/(\d+)", path)
        if m:
            return self._handle_audit_stream(method, m.group(1), int(m.group(2)), body)

        # EMU SCIM 2.0 Users & Groups: /scim/v2/enterprises/{slug}/Users|Groups[/{id}]
        m = re.fullmatch(r"/scim/v2/enterprises/([^/]+)/(Users|Groups)", path)
        if m:
            return self._handle_scim_collection(method, m.group(1), m.group(2), body)
        m = re.fullmatch(r"/scim/v2/enterprises/([^/]+)/(Users|Groups)/([^/]+)", path)
        if m:
            return self._handle_scim_item(method, m.group(1), m.group(2), m.group(3), body)

        # EMU Team External Group Mapping: /orgs/{org}/teams/{slug}/external-groups
        m = re.fullmatch(r"/orgs/([^/]+)/teams/([^/]+)/external-groups", path)
        if m:
            return self._handle_team_external_group(method, m.group(1), m.group(2), body)

        # Actions Secrets Public Key & CRUD (Org & Repo)
        m = re.fullmatch(r"/orgs/([^/]+)/actions/secrets/public-key", path)
        if m and method == "GET":
            return self._response(200, {"key_id": "mock-org-key-1", "key": self._mock_pub_key_b64})
        m = re.fullmatch(r"/orgs/([^/]+)/actions/secrets/([^/]+)", path)
        if m:
            return self._handle_actions_secret(method, f"org:{m.group(1)}", m.group(2), body)

        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/actions/secrets/public-key", path)
        if m and method == "GET":
            return self._response(200, {"key_id": "mock-repo-key-1", "key": self._mock_pub_key_b64})
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/actions/secrets/([^/]+)", path)
        if m:
            return self._handle_actions_secret(
                method, f"repo:{m.group(1)}/{m.group(2)}", m.group(3), body
            )

        # Dependabot Secrets Public Key & CRUD (Org & Repo)
        m = re.fullmatch(r"/orgs/([^/]+)/dependabot/secrets/public-key", path)
        if m and method == "GET":
            return self._response(200, {"key_id": "mock-dep-org-key", "key": self._mock_pub_key_b64})
        m = re.fullmatch(r"/orgs/([^/]+)/dependabot/secrets/([^/]+)", path)
        if m:
            return self._handle_actions_secret(method, f"dep-org:{m.group(1)}", m.group(2), body)

        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/dependabot/secrets/public-key", path)
        if m and method == "GET":
            return self._response(200, {"key_id": "mock-dep-repo-key", "key": self._mock_pub_key_b64})
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/dependabot/secrets/([^/]+)", path)
        if m:
            return self._handle_actions_secret(
                method, f"dep-repo:{m.group(1)}/{m.group(2)}", m.group(3), body
            )

        # Dependabot Vulnerability Alerts & Automated Security Fixes
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/(vulnerability-alerts|automated-security-fixes)", path)
        if m:
            return self._handle_dependabot_toggle(
                method, f"{m.group(1)}/{m.group(2)}", m.group(3)
            )

        # Org Packages: /orgs/{org}/packages/{package_type}/{package_name}
        m = re.fullmatch(r"/orgs/([^/]+)/packages/([^/]+)/([^/]+)", path)
        if m:
            return self._handle_org_package(method, m.group(1), m.group(2), m.group(3))

        # Repo Collaborators: /repos/{owner}/{repo}/collaborators/{username}
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/collaborators/([^/]+)", path)
        if m:
            return self._handle_repo_collaborator(
                method, f"{m.group(1)}/{m.group(2)}", m.group(3), body
            )

        # Repo Autolinks: /repos/{owner}/{repo}/autolinks[/{id}]
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/autolinks", path)
        if m:
            return self._handle_repo_autolinks(method, f"{m.group(1)}/{m.group(2)}", body)
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/autolinks/(\d+)", path)
        if m:
            return self._handle_repo_autolink(
                method, f"{m.group(1)}/{m.group(2)}", int(m.group(3))
            )

        # Repo Pages: /repos/{owner}/{repo}/pages
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/pages", path)
        if m:
            return self._handle_repo_pages(method, f"{m.group(1)}/{m.group(2)}", body)

        # Repository Deployment Environments: /repos/{owner}/{repo}/environments/{env_name}
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/environments/([^/]+)", path)
        if m:
            return self._handle_environment(method, f"{m.group(1)}/{m.group(2)}", m.group(3), body)

        # Custom Repository Roles: /orgs/{org}/custom-repository-roles[/{id}]
        m = re.fullmatch(r"/orgs/([^/]+)/custom-repository-roles", path)
        if m:
            return self._handle_custom_roles(method, m.group(1), body)
        m = re.fullmatch(r"/orgs/([^/]+)/custom-repository-roles/(\d+)", path)
        if m:
            return self._handle_custom_role(method, m.group(1), int(m.group(2)), body)

        # Org Rulesets: /orgs/{org}/rulesets[/{id}]
        m = re.fullmatch(r"/orgs/([^/]+)/rulesets", path)
        if m:
            return self._handle_org_rulesets_collection(method, m.group(1), body)
        m = re.fullmatch(r"/orgs/([^/]+)/rulesets/(\d+)", path)
        if m:
            return self._handle_org_ruleset(method, m.group(1), int(m.group(2)), body)

        # Org Memberships: /orgs/{org}/memberships/{username}
        m = re.fullmatch(r"/orgs/([^/]+)/memberships/([^/]+)", path)
        if m:
            return self._handle_org_membership(method, m.group(1), m.group(2), body)

        # Org Webhooks: /orgs/{org}/hooks[/{id}]
        m = re.fullmatch(r"/orgs/([^/]+)/hooks", path)
        if m:
            return self._handle_org_hooks(method, m.group(1), body)
        m = re.fullmatch(r"/orgs/([^/]+)/hooks/(\d+)", path)
        if m:
            return self._handle_org_hook(method, m.group(1), int(m.group(2)), body)

        # Org Actions Variables: /orgs/{org}/actions/variables[/{name}]
        m = re.fullmatch(r"/orgs/([^/]+)/actions/variables", path)
        if m:
            return self._handle_org_variables(method, m.group(1), body)
        m = re.fullmatch(r"/orgs/([^/]+)/actions/variables/([^/]+)", path)
        if m:
            return self._handle_org_variable(method, m.group(1), m.group(2), body)

        # Org Security Manager Teams: /orgs/{org}/security-managers[/teams/{slug}]
        m = re.fullmatch(r"/orgs/([^/]+)/security-managers", path)
        if m and method == "GET":
            teams = self.db.setdefault("security_managers", {}).get(m.group(1), [])
            return self._response(200, teams)
        m = re.fullmatch(r"/orgs/([^/]+)/security-managers/teams/([^/]+)", path)
        if m:
            return self._handle_security_manager(method, m.group(1), m.group(2))

        # Enterprise Custom Roles: /enterprises/{slug}/custom-roles[/{id}]
        m = re.fullmatch(r"/enterprises/([^/]+)/custom-roles", path)
        if m:
            return self._handle_enterprise_custom_roles(method, m.group(1), body)
        m = re.fullmatch(r"/enterprises/([^/]+)/custom-roles/(\d+)", path)
        if m:
            return self._handle_enterprise_custom_role(method, m.group(1), int(m.group(2)), body)

        # Custom Organization Roles: /orgs/{org}/organization-roles[/{id}]
        m = re.fullmatch(r"/orgs/([^/]+)/organization-roles", path)
        if m:
            return self._handle_org_custom_roles(method, m.group(1), body)
        m = re.fullmatch(r"/orgs/([^/]+)/organization-roles/(\d+)", path)
        if m:
            return self._handle_org_custom_role(method, m.group(1), int(m.group(2)), body)

        # Copilot Enterprise Policy: /enterprises/{slug}/copilot/billing
        m = re.fullmatch(r"/enterprises/([^/]+)/copilot/billing", path)
        if m:
            return self._handle_copilot_policy(method, m.group(1), body)

        # Org Codespaces Policy: /orgs/{org}/codespaces/access
        m = re.fullmatch(r"/orgs/([^/]+)/codespaces/access", path)
        if m:
            return self._handle_codespaces_policy(method, m.group(1), body)

        # Repo Webhooks: /repos/{owner}/{repo}/hooks[/{id}]
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/hooks", path)
        if m:
            return self._handle_repo_hooks(method, f"{m.group(1)}/{m.group(2)}", body)
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/hooks/(\d+)", path)
        if m:
            return self._handle_repo_hook(method, f"{m.group(1)}/{m.group(2)}", int(m.group(3)), body)

        # Repo Deploy Keys: /repos/{owner}/{repo}/keys[/{id}]
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/keys", path)
        if m:
            return self._handle_deploy_keys(method, f"{m.group(1)}/{m.group(2)}", body)
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/keys/(\d+)", path)
        if m:
            return self._handle_deploy_key(method, f"{m.group(1)}/{m.group(2)}", int(m.group(3)))

        # Actions Permissions (Enterprise / Org / Repo)
        m = re.fullmatch(r"/enterprises/([^/]+)/actions/permissions", path)
        if m:
            return self._handle_actions_permissions(method, f"ent:{m.group(1)}", body)
        m = re.fullmatch(r"/orgs/([^/]+)/actions/permissions", path)
        if m:
            return self._handle_actions_permissions(method, f"org:{m.group(1)}", body)
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/actions/permissions", path)
        if m:
            return self._handle_actions_permissions(method, f"repo:{m.group(1)}/{m.group(2)}", body)

        # Runner Groups (Enterprise / Org)
        m = re.fullmatch(r"/enterprises/([^/]+)/actions/runner-groups", path)
        if m:
            return self._handle_runner_groups(method, f"ent:{m.group(1)}", body)
        m = re.fullmatch(r"/enterprises/([^/]+)/actions/runner-groups/(\d+)", path)
        if m:
            return self._handle_runner_group(method, f"ent:{m.group(1)}", int(m.group(2)), body)
        m = re.fullmatch(r"/orgs/([^/]+)/actions/runner-groups", path)
        if m:
            return self._handle_runner_groups(method, f"org:{m.group(1)}", body)
        m = re.fullmatch(r"/orgs/([^/]+)/actions/runner-groups/(\d+)", path)
        if m:
            return self._handle_runner_group(method, f"org:{m.group(1)}", int(m.group(2)), body)

        # Repo Actions Variables: /repos/{owner}/{repo}/actions/variables[/{name}]
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/actions/variables", path)
        if m:
            return self._handle_repo_variables(method, f"{m.group(1)}/{m.group(2)}", body)
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/actions/variables/([^/]+)", path)
        if m:
            return self._handle_repo_variable(
                method, f"{m.group(1)}/{m.group(2)}", m.group(3), body
            )

        # GitHub App Installations (Org & Enterprise)
        m = re.fullmatch(r"/orgs/([^/]+)/installations", path)
        if m:
            return self._handle_app_installations(method, f"org:{m.group(1)}", body)
        m = re.fullmatch(r"/orgs/([^/]+)/installations/(\d+)", path)
        if m:
            return self._handle_app_installation(method, f"org:{m.group(1)}", int(m.group(2)), body)
        m = re.fullmatch(r"/enterprises/([^/]+)/apps/organizations/([^/]+)/installations", path)
        if m:
            return self._handle_app_installations(
                method, f"ent:{m.group(1)}/{m.group(2)}", body
            )
        m = re.fullmatch(
            r"/enterprises/([^/]+)/apps/organizations/([^/]+)/installations/(\d+)", path
        )
        if m:
            return self._handle_app_installation(
                method, f"ent:{m.group(1)}/{m.group(2)}", int(m.group(3)), body
            )

        # Repo Contents API (used by GitHubStateBackend): /repos/{owner}/{repo}/contents/{path}
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/contents/(.+)", path)
        if m:
            branch = request.url.params.get("ref") or str(body.get("branch", "main"))
            return self._handle_repo_contents(
                method, f"{m.group(1)}/{m.group(2)}", branch, m.group(3), body
            )

        return self._response(404, {"message": f"Mock endpoint not found: {method} {path}"})

    def _handle_org(self, method: str, org: str, body: dict[str, Any]) -> httpx.Response:
        orgs: dict[str, Any] = self.db["organizations"]
        if org not in orgs:
            return self._response(404, {"message": "Not Found"})
        if method == "GET":
            return self._response(200, orgs[org])
        if method == "PATCH":
            orgs[org].update(body)
            self._persist()
            return self._response(200, orgs[org])
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_teams_collection(
        self, method: str, org: str, body: dict[str, Any]
    ) -> httpx.Response:
        teams: dict[str, Any] = self.db["teams"]
        if method == "GET":
            items = [t for t in teams.values() if t.get("org") == org]
            return self._response(200, items)
        if method == "POST":
            name = body.get("name", "")
            slug = _slugify(name)
            key = f"{org}/{slug}"
            if key in teams:
                return self._response(422, {"message": "Team already exists"})
            tid = self._next_id()
            team = {
                "id": tid,
                "node_id": f"T_mock_{tid}",
                "org": org,
                "slug": slug,
                "name": name,
                "description": body.get("description", ""),
                "privacy": body.get("privacy", "closed"),
                "permission": body.get("permission", "pull"),
                "parent": body.get("parent_team_id"),
                "repos": {},
            }
            teams[key] = team
            self._persist()
            return self._response(201, team)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_team(
        self, method: str, org: str, slug: str, body: dict[str, Any]
    ) -> httpx.Response:
        teams: dict[str, Any] = self.db["teams"]
        key = f"{org}/{slug}"
        if key not in teams:
            return self._response(404, {"message": "Not Found"})
        if method == "GET":
            return self._response(200, teams[key])
        if method == "PATCH":
            teams[key].update(body)
            self._persist()
            return self._response(200, teams[key])
        if method == "DELETE":
            del teams[key]
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_team_repo(
        self, method: str, org: str, slug: str, full_repo: str, body: dict[str, Any]
    ) -> httpx.Response:
        teams: dict[str, Any] = self.db["teams"]
        key = f"{org}/{slug}"
        if key not in teams:
            return self._response(404, {"message": "Not Found"})
        if method == "PUT":
            teams[key].setdefault("repos", {})[full_repo] = body.get("permission", "pull")
            self._persist()
            return self._response(204)
        if method == "DELETE":
            teams[key].setdefault("repos", {}).pop(full_repo, None)
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_org_repos(self, method: str, org: str, body: dict[str, Any]) -> httpx.Response:
        repos: dict[str, Any] = self.db["repositories"]
        if method == "GET":
            items = [r for r in repos.values() if r.get("org") == org]
            return self._response(200, items)
        if method == "POST":
            name = body.get("name", "")
            full_name = f"{org}/{name}"
            if full_name in repos:
                return self._response(422, {"message": "Repository already exists"})
            rid = self._next_id()
            visibility = body.get("visibility", "private" if body.get("private", True) else "public")
            repo = {
                "id": rid,
                "node_id": f"R_mock_{rid}",
                "org": org,
                "name": name,
                "full_name": full_name,
                "description": body.get("description", ""),
                "private": visibility != "public",
                "visibility": visibility,
                "default_branch": body.get("default_branch", "main"),
                "delete_branch_on_merge": body.get("delete_branch_on_merge", False),
                "allow_squash_merge": body.get("allow_squash_merge", True),
                "allow_merge_commit": body.get("allow_merge_commit", True),
                "allow_rebase_merge": body.get("allow_rebase_merge", True),
                "has_issues": body.get("has_issues", True),
                "has_wiki": body.get("has_wiki", True),
                "archived": body.get("archived", False),
                "topics": body.get("topics", []),
            }
            repos[full_name] = repo
            self._persist()
            return self._response(201, repo)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_repo(
        self, method: str, owner: str, name: str, body: dict[str, Any]
    ) -> httpx.Response:
        repos: dict[str, Any] = self.db["repositories"]
        full_name = f"{owner}/{name}"
        if full_name not in repos:
            return self._response(404, {"message": "Not Found"})
        if method == "GET":
            return self._response(200, repos[full_name])
        if method == "PATCH":
            repos[full_name].update(body)
            if "visibility" in body:
                repos[full_name]["private"] = body["visibility"] != "public"
            self._persist()
            return self._response(200, repos[full_name])
        if method == "DELETE":
            del repos[full_name]
            self.db["rulesets"].pop(full_name, None)
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_repo_topics(
        self, method: str, owner: str, name: str, body: dict[str, Any]
    ) -> httpx.Response:
        repos: dict[str, Any] = self.db["repositories"]
        full_name = f"{owner}/{name}"
        if full_name not in repos:
            return self._response(404, {"message": "Not Found"})
        if method == "PUT":
            names = list(body.get("names", []))
            repos[full_name]["topics"] = names
            self._persist()
            return self._response(200, {"names": names})
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_rulesets_collection(
        self, method: str, owner: str, name: str, body: dict[str, Any]
    ) -> httpx.Response:
        full_name = f"{owner}/{name}"
        rulesets_by_repo: dict[str, list[dict[str, Any]]] = self.db["rulesets"]
        if method == "GET":
            return self._response(200, rulesets_by_repo.get(full_name, []))
        if method == "POST":
            rs_id = self._next_id()
            ruleset = {
                "id": rs_id,
                "name": body.get("name", ""),
                "target": body.get("target", "branch"),
                "enforcement": body.get("enforcement", "active"),
                "conditions": body.get("conditions", {}),
                "rules": body.get("rules", []),
                "bypass_actors": body.get("bypass_actors", []),
            }
            rulesets_by_repo.setdefault(full_name, []).append(ruleset)
            self._persist()
            return self._response(201, ruleset)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_ruleset(
        self, method: str, owner: str, name: str, ruleset_id: int, body: dict[str, Any]
    ) -> httpx.Response:
        full_name = f"{owner}/{name}"
        items = self.db["rulesets"].get(full_name, [])
        for idx, rs in enumerate(items):
            if rs["id"] == ruleset_id:
                if method == "GET":
                    return self._response(200, rs)
                if method == "PUT":
                    rs.update(body)
                    rs["id"] = ruleset_id
                    self._persist()
                    return self._response(200, rs)
                if method == "DELETE":
                    items.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Not Found"})

    def _repo_to_graphql(self, repo: dict[str, Any]) -> dict[str, Any]:
        full_name = str(repo["full_name"])
        rulesets = self.db["rulesets"].get(full_name, [])
        return {
            "id": repo["node_id"],
            "databaseId": repo["id"],
            "name": repo["name"],
            "nameWithOwner": full_name,
            "description": repo.get("description", ""),
            "visibility": str(repo.get("visibility", "private")).upper(),
            "defaultBranchRef": {"name": repo.get("default_branch", "main")},
            "deleteBranchOnMerge": repo.get("delete_branch_on_merge", False),
            "squashMergeAllowed": repo.get("allow_squash_merge", True),
            "mergeCommitAllowed": repo.get("allow_merge_commit", True),
            "rebaseMergeAllowed": repo.get("allow_rebase_merge", True),
            "hasIssuesEnabled": repo.get("has_issues", True),
            "hasWikiEnabled": repo.get("has_wiki", True),
            "isArchived": repo.get("archived", False),
            "repositoryTopics": {
                "nodes": [{"topic": {"name": t}} for t in repo.get("topics", [])]
            },
            "rulesets": {
                "nodes": [
                    {
                        "databaseId": rs["id"],
                        "name": rs["name"],
                        "target": str(rs.get("target", "branch")).upper(),
                        "enforcement": str(rs.get("enforcement", "active")).upper(),
                        "conditions": rs.get("conditions", {}),
                        "rules": rs.get("rules", []),
                        "bypassActors": rs.get("bypass_actors", []),
                    }
                    for rs in rulesets
                ]
            },
            "environments": {
                "nodes": [
                    {
                        "id": env["node_id"],
                        "databaseId": env["id"],
                        "name": env["name"],
                        "waitTimer": env.get("wait_timer", 0),
                        "preventSelfReview": env.get("prevent_self_review", False),
                        "reviewers": env.get("reviewers", []),
                        "deploymentBranchPolicy": env.get("deployment_branch_policy"),
                    }
                    for env in self.db.get("environments", {}).get(full_name, {}).values()
                ]
            },
            "collaborators": {
                "edges": [
                    {"permission": str(perm).upper(), "node": {"login": uname}}
                    for uname, perm in self.db.get("repo_collaborators", {})
                    .get(full_name, {})
                    .items()
                ]
            },
        }

    def _find_repo_by_node_id(self, node_id: str) -> dict[str, Any] | None:
        repos: dict[str, dict[str, Any]] = self.db["repositories"]
        for repo in repos.values():
            if repo.get("node_id") == node_id:
                return repo
        return None

    def _find_enterprise_by_node_id(self, node_id: str) -> dict[str, Any] | None:
        enterprises: dict[str, dict[str, Any]] = self.db.get("enterprises", {})
        for ent in enterprises.values():
            if ent.get("node_id") == node_id:
                return ent
        return None

    def _enterprise_to_graphql(self, ent: dict[str, Any]) -> dict[str, Any]:
        orgs = [
            {"id": o["node_id"], "databaseId": o["id"], "login": o["login"], "name": o.get("name")}
            for o in self.db.get("organizations", {}).values()
        ]
        return {
            "id": ent["node_id"],
            "databaseId": ent["id"],
            "slug": ent["slug"],
            "name": ent["name"],
            "ownerInfo": {
                "defaultRepositoryPermissionSetting": ent.get(
                    "default_repository_permission_setting", "READ"
                ),
                "twoFactorRequiredSetting": ent.get("two_factor_required_setting", "ENABLED"),
                "membersCanCreateRepositoriesSetting": ent.get(
                    "members_can_create_repositories_setting", "PRIVATE"
                ),
                "ipAllowListEnabledSetting": ent.get("ip_allow_list_enabled_setting", "ENABLED"),
                "ipAllowListEntries": {"nodes": list(ent.get("ip_allow_list_entries", []))},
            },
            "organizations": {"nodes": orgs},
        }

    def _handle_audit_streams(
        self, method: str, slug: str, body: dict[str, Any]
    ) -> httpx.Response:
        ent = self.db.get("enterprises", {}).get(slug)
        if ent is None:
            return self._response(404, {"message": "Enterprise not found"})
        streams: list[dict[str, Any]] = ent.setdefault("audit_streams", [])
        if method == "GET":
            return self._response(200, streams)
        if method == "POST":
            sid = self._next_id()
            stream = {
                "id": sid,
                "stream_type": body.get("stream_type", "Amazon S3"),
                "enabled": body.get("enabled", True),
                "vendor_specific": body.get("vendor_specific", {}),
            }
            streams.append(stream)
            self._persist()
            return self._response(201, stream)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_audit_stream(
        self, method: str, slug: str, stream_id: int, body: dict[str, Any]
    ) -> httpx.Response:
        ent = self.db.get("enterprises", {}).get(slug)
        if ent is None:
            return self._response(404, {"message": "Enterprise not found"})
        streams: list[dict[str, Any]] = ent.setdefault("audit_streams", [])
        for idx, st in enumerate(streams):
            if st["id"] == stream_id:
                if method == "GET":
                    return self._response(200, st)
                if method == "PUT":
                    st.update(body)
                    st["id"] = stream_id
                    self._persist()
                    return self._response(200, st)
                if method == "DELETE":
                    streams.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Audit stream not found"})

    def _handle_scim_collection(
        self, method: str, slug: str, resource: str, body: dict[str, Any]
    ) -> httpx.Response:
        ent = self.db.get("enterprises", {}).get(slug)
        if ent is None:
            return self._response(404, {"message": "Enterprise not found"})
        bucket_key = "scim_users" if resource == "Users" else "scim_groups"
        bucket: dict[str, dict[str, Any]] = ent.setdefault(bucket_key, {})
        if method == "GET":
            return self._response(
                200, {"Resources": list(bucket.values()), "totalResults": len(bucket)}
            )
        if method == "POST":
            item_id = f"scim-{resource.lower()}-{self._next_id()}"
            item = {"id": item_id, **body}
            bucket[item_id] = item
            self._persist()
            return self._response(201, item)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_scim_item(
        self, method: str, slug: str, resource: str, item_id: str, body: dict[str, Any]
    ) -> httpx.Response:
        ent = self.db.get("enterprises", {}).get(slug)
        if ent is None:
            return self._response(404, {"message": "Enterprise not found"})
        bucket_key = "scim_users" if resource == "Users" else "scim_groups"
        bucket: dict[str, dict[str, Any]] = ent.setdefault(bucket_key, {})
        if item_id not in bucket:
            return self._response(404, {"message": "Not Found"})
        if method == "GET":
            return self._response(200, bucket[item_id])
        if method in {"PUT", "PATCH"}:
            bucket[item_id].update(body)
            bucket[item_id]["id"] = item_id
            self._persist()
            return self._response(200, bucket[item_id])
        if method == "DELETE":
            del bucket[item_id]
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_team_external_group(
        self, method: str, org: str, slug: str, body: dict[str, Any]
    ) -> httpx.Response:
        mappings: dict[str, dict[str, Any]] = self.db.setdefault("team_external_groups", {})
        key = f"{org}/{slug}"
        if method == "GET":
            if key not in mappings:
                return self._response(200, {"groups": []})
            return self._response(200, {"groups": [mappings[key]]})
        if method == "PATCH":
            group_id = str(body.get("group_id", ""))
            group_name = str(body.get("group_name", group_id))
            mappings[key] = {"group_id": group_id, "group_name": group_name}
            self._persist()
            return self._response(200, mappings[key])
        if method == "DELETE":
            mappings.pop(key, None)
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_actions_secret(
        self, method: str, scope: str, name: str, body: dict[str, Any]
    ) -> httpx.Response:
        secrets_db: dict[str, dict[str, dict[str, Any]]] = self.db.setdefault("actions_secrets", {})
        bucket = secrets_db.setdefault(scope, {})
        if method == "GET":
            if name not in bucket:
                return self._response(404, {"message": "Secret not found"})
            return self._response(200, bucket[name])
        if method == "PUT":
            existed = name in bucket
            entry = {
                "name": name,
                "visibility": body.get("visibility", "private"),
                "key_id": body.get("key_id"),
                "has_encrypted_value": bool(body.get("encrypted_value")),
            }
            bucket[name] = entry
            self._persist()
            return self._response(204 if existed else 201)
        if method == "DELETE":
            if name not in bucket:
                return self._response(404, {"message": "Secret not found"})
            del bucket[name]
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_dependabot_toggle(
        self, method: str, full_repo: str, feature: str
    ) -> httpx.Response:
        db: dict[str, dict[str, bool]] = self.db.setdefault("dependabot_toggles", {})
        bucket = db.setdefault(full_repo, {})
        if method == "GET":
            return self._response(204 if bucket.get(feature, False) else 404)
        if method == "PUT":
            bucket[feature] = True
            self._persist()
            return self._response(204)
        if method == "DELETE":
            bucket[feature] = False
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_org_package(
        self, method: str, org: str, package_type: str, package_name: str
    ) -> httpx.Response:
        pkgs: list[dict[str, Any]] = self.db.setdefault("org_packages", {}).get(org, [])
        for idx, pkg in enumerate(pkgs):
            if (
                pkg.get("name") == package_name
                and str(pkg.get("packageType", "")).lower() == package_type.lower()
            ):
                if method == "GET":
                    return self._response(200, pkg)
                if method == "DELETE":
                    pkgs.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Package not found"})

    def _handle_repo_collaborator(
        self, method: str, full_repo: str, username: str, body: dict[str, Any]
    ) -> httpx.Response:
        bucket: dict[str, str] = self.db.setdefault("repo_collaborators", {}).setdefault(
            full_repo, {}
        )
        if method == "PUT":
            bucket[username] = str(body.get("permission", "push"))
            self._persist()
            return self._response(204)
        if method == "DELETE":
            bucket.pop(username, None)
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_repo_autolinks(
        self, method: str, full_repo: str, body: dict[str, Any]
    ) -> httpx.Response:
        items: list[dict[str, Any]] = self.db.setdefault("repo_autolinks", {}).setdefault(
            full_repo, []
        )
        if method == "GET":
            return self._response(200, items)
        if method == "POST":
            aid = self._next_id()
            link = {
                "id": aid,
                "key_prefix": body.get("key_prefix", ""),
                "url_template": body.get("url_template", ""),
                "is_alphanumeric": bool(body.get("is_alphanumeric", True)),
            }
            items.append(link)
            self._persist()
            return self._response(201, link)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_repo_autolink(
        self, method: str, full_repo: str, link_id: int
    ) -> httpx.Response:
        items: list[dict[str, Any]] = self.db.setdefault("repo_autolinks", {}).get(full_repo, [])
        for idx, link in enumerate(items):
            if link["id"] == link_id:
                if method == "GET":
                    return self._response(200, link)
                if method == "DELETE":
                    items.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Autolink not found"})

    def _handle_repo_pages(
        self, method: str, full_repo: str, body: dict[str, Any]
    ) -> httpx.Response:
        pages_db: dict[str, dict[str, Any]] = self.db.setdefault("repo_pages", {})
        if method == "GET":
            if full_repo not in pages_db:
                return self._response(404, {"message": "Pages not enabled"})
            return self._response(200, pages_db[full_repo])
        if method in {"POST", "PUT"}:
            entry = pages_db.setdefault(
                full_repo,
                {"source": {"branch": "main", "path": "/"}, "cname": None, "https_enforced": True},
            )
            entry.update(body)
            self._persist()
            return self._response(201 if method == "POST" else 204, entry if method == "POST" else None)
        if method == "DELETE":
            pages_db.pop(full_repo, None)
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_environment(
        self, method: str, full_repo: str, env_name: str, body: dict[str, Any]
    ) -> httpx.Response:
        envs_db: dict[str, dict[str, dict[str, Any]]] = self.db.setdefault("environments", {})
        bucket = envs_db.setdefault(full_repo, {})
        if method == "GET":
            if env_name not in bucket:
                return self._response(404, {"message": "Environment not found"})
            return self._response(200, bucket[env_name])
        if method == "PUT":
            eid = bucket[env_name]["id"] if env_name in bucket else self._next_id()
            env = {
                "id": eid,
                "node_id": f"EN_mock_{eid}",
                "name": env_name,
                "wait_timer": body.get("wait_timer", 0),
                "prevent_self_review": body.get("prevent_self_review", False),
                "reviewers": body.get("reviewers", []),
                "deployment_branch_policy": body.get("deployment_branch_policy"),
            }
            bucket[env_name] = env
            self._persist()
            return self._response(200, env)
        if method == "DELETE":
            if env_name not in bucket:
                return self._response(404, {"message": "Environment not found"})
            del bucket[env_name]
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_custom_roles(
        self, method: str, org: str, body: dict[str, Any]
    ) -> httpx.Response:
        roles_db: dict[str, list[dict[str, Any]]] = self.db.setdefault("custom_roles", {})
        roles = roles_db.setdefault(org, [])
        if method == "GET":
            return self._response(200, {"total_count": len(roles), "custom_roles": roles})
        if method == "POST":
            rid = self._next_id()
            role = {
                "id": rid,
                "name": body.get("name", ""),
                "description": body.get("description", ""),
                "base_role": body.get("base_role", "read"),
                "permissions": list(body.get("permissions", [])),
            }
            roles.append(role)
            self._persist()
            return self._response(201, role)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_custom_role(
        self, method: str, org: str, role_id: int, body: dict[str, Any]
    ) -> httpx.Response:
        roles_db: dict[str, list[dict[str, Any]]] = self.db.setdefault("custom_roles", {})
        roles = roles_db.setdefault(org, [])
        for idx, role in enumerate(roles):
            if role["id"] == role_id:
                if method == "GET":
                    return self._response(200, role)
                if method == "PATCH":
                    role.update(body)
                    role["id"] = role_id
                    self._persist()
                    return self._response(200, role)
                if method == "DELETE":
                    roles.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Custom role not found"})

    def _handle_org_rulesets_collection(
        self, method: str, org: str, body: dict[str, Any]
    ) -> httpx.Response:
        db: dict[str, list[dict[str, Any]]] = self.db.setdefault("org_rulesets", {})
        items = db.setdefault(org, [])
        if method == "GET":
            return self._response(200, items)
        if method == "POST":
            rs_id = self._next_id()
            rs = {
                "id": rs_id,
                "name": body.get("name", ""),
                "target": body.get("target", "branch"),
                "enforcement": body.get("enforcement", "active"),
                "conditions": body.get("conditions", {}),
                "rules": body.get("rules", []),
                "bypass_actors": body.get("bypass_actors", []),
            }
            items.append(rs)
            self._persist()
            return self._response(201, rs)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_org_ruleset(
        self, method: str, org: str, ruleset_id: int, body: dict[str, Any]
    ) -> httpx.Response:
        items = self.db.setdefault("org_rulesets", {}).get(org, [])
        for idx, rs in enumerate(items):
            if rs["id"] == ruleset_id:
                if method == "GET":
                    return self._response(200, rs)
                if method == "PUT":
                    rs.update(body)
                    rs["id"] = ruleset_id
                    self._persist()
                    return self._response(200, rs)
                if method == "DELETE":
                    items.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Org ruleset not found"})

    def _handle_org_membership(
        self, method: str, org: str, username: str, body: dict[str, Any]
    ) -> httpx.Response:
        db: dict[str, dict[str, dict[str, Any]]] = self.db.setdefault("org_memberships", {})
        bucket = db.setdefault(org, {})
        if method == "GET":
            if username not in bucket:
                return self._response(404, {"message": "Membership not found"})
            return self._response(200, bucket[username])
        if method == "PUT":
            role = str(body.get("role", "member"))
            entry = {
                "username": username,
                "role": role,
                "state": "active",
                "user": {"login": username},
            }
            bucket[username] = entry
            self._persist()
            return self._response(200, entry)
        if method == "DELETE":
            if username not in bucket:
                return self._response(404, {"message": "Membership not found"})
            del bucket[username]
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_org_hooks(self, method: str, org: str, body: dict[str, Any]) -> httpx.Response:
        hooks: list[dict[str, Any]] = self.db.setdefault("org_hooks", {}).setdefault(org, [])
        if method == "GET":
            return self._response(200, hooks)
        if method == "POST":
            hid = self._next_id()
            cfg = dict(body.get("config") or {})
            if "secret" in cfg:
                cfg["secret"] = "********"
            hook = {
                "id": hid,
                "name": body.get("name", "web"),
                "active": body.get("active", True),
                "events": list(body.get("events", ["push"])),
                "config": cfg,
            }
            hooks.append(hook)
            self._persist()
            return self._response(201, hook)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_org_hook(
        self, method: str, org: str, hook_id: int, body: dict[str, Any]
    ) -> httpx.Response:
        hooks: list[dict[str, Any]] = self.db.setdefault("org_hooks", {}).get(org, [])
        for idx, hook in enumerate(hooks):
            if hook["id"] == hook_id:
                if method == "GET":
                    return self._response(200, hook)
                if method == "PATCH":
                    if "config" in body and isinstance(body["config"], dict):
                        cfg = dict(body["config"])
                        if "secret" in cfg:
                            cfg["secret"] = "********"
                        hook["config"] = cfg
                    for k in ("active", "events"):
                        if k in body:
                            hook[k] = body[k]
                    self._persist()
                    return self._response(200, hook)
                if method == "DELETE":
                    hooks.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Hook not found"})

    def _handle_org_variables(self, method: str, org: str, body: dict[str, Any]) -> httpx.Response:
        bucket: dict[str, dict[str, Any]] = self.db.setdefault("org_variables", {}).setdefault(
            org, {}
        )
        if method == "GET":
            return self._response(
                200, {"total_count": len(bucket), "variables": list(bucket.values())}
            )
        if method == "POST":
            name = str(body.get("name", ""))
            var = {
                "name": name,
                "value": str(body.get("value", "")),
                "visibility": str(body.get("visibility", "private")),
            }
            bucket[name] = var
            self._persist()
            return self._response(201, var)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_org_variable(
        self, method: str, org: str, name: str, body: dict[str, Any]
    ) -> httpx.Response:
        bucket: dict[str, dict[str, Any]] = self.db.setdefault("org_variables", {}).setdefault(
            org, {}
        )
        if name not in bucket:
            return self._response(404, {"message": "Variable not found"})
        if method == "GET":
            return self._response(200, bucket[name])
        if method == "PATCH":
            for k in ("value", "visibility"):
                if k in body:
                    bucket[name][k] = body[k]
            self._persist()
            return self._response(204)
        if method == "DELETE":
            del bucket[name]
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_app_installations(
        self, method: str, scope: str, body: dict[str, Any]
    ) -> httpx.Response:
        items: list[dict[str, Any]] = self.db.setdefault("app_installations", {}).setdefault(
            scope, []
        )
        if method == "GET":
            return self._response(200, {"total_count": len(items), "installations": items})
        if method == "POST":
            iid = self._next_id()
            inst = {
                "id": iid,
                "app_slug": body.get("app_slug", ""),
                "client_id": body.get("client_id", ""),
                "repository_selection": body.get("repository_selection", "selected"),
                "repositories": list(body.get("repositories", [])),
            }
            items.append(inst)
            self._persist()
            return self._response(201, inst)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_app_installation(
        self, method: str, scope: str, inst_id: int, body: dict[str, Any]
    ) -> httpx.Response:
        items: list[dict[str, Any]] = self.db.setdefault("app_installations", {}).get(scope, [])
        for idx, inst in enumerate(items):
            if inst["id"] == inst_id:
                if method == "GET":
                    return self._response(200, inst)
                if method == "PATCH":
                    for k in ("repository_selection", "repositories"):
                        if k in body:
                            inst[k] = body[k]
                    self._persist()
                    return self._response(200, inst)
                if method == "DELETE":
                    items.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "App installation not found"})

    def _handle_security_manager(self, method: str, org: str, team_slug: str) -> httpx.Response:
        items: list[dict[str, Any]] = self.db.setdefault("security_managers", {}).setdefault(
            org, []
        )
        if method == "PUT":
            if not any(t.get("slug") == team_slug for t in items):
                items.append({"slug": team_slug, "name": team_slug})
                self._persist()
            return self._response(204)
        if method == "DELETE":
            self.db["security_managers"][org] = [t for t in items if t.get("slug") != team_slug]
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_enterprise_custom_roles(
        self, method: str, slug: str, body: dict[str, Any]
    ) -> httpx.Response:
        roles: list[dict[str, Any]] = self.db.setdefault("enterprise_custom_roles", {}).setdefault(
            slug, []
        )
        if method == "GET":
            return self._response(200, {"total_count": len(roles), "custom_roles": roles})
        if method == "POST":
            rid = self._next_id()
            role = {
                "id": rid,
                "name": body.get("name", ""),
                "description": body.get("description", ""),
                "base_role": body.get("base_role", "read"),
                "permissions": list(body.get("permissions", [])),
            }
            roles.append(role)
            self._persist()
            return self._response(201, role)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_enterprise_custom_role(
        self, method: str, slug: str, role_id: int, body: dict[str, Any]
    ) -> httpx.Response:
        roles: list[dict[str, Any]] = self.db.setdefault("enterprise_custom_roles", {}).get(
            slug, []
        )
        for idx, role in enumerate(roles):
            if role["id"] == role_id:
                if method == "GET":
                    return self._response(200, role)
                if method == "PATCH":
                    role.update(body)
                    role["id"] = role_id
                    self._persist()
                    return self._response(200, role)
                if method == "DELETE":
                    roles.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Enterprise custom role not found"})

    def _handle_org_custom_roles(
        self, method: str, org: str, body: dict[str, Any]
    ) -> httpx.Response:
        roles: list[dict[str, Any]] = self.db.setdefault("org_custom_roles", {}).setdefault(org, [])
        if method == "GET":
            return self._response(200, {"total_count": len(roles), "roles": roles})
        if method == "POST":
            rid = self._next_id()
            role = {
                "id": rid,
                "name": body.get("name", ""),
                "description": body.get("description", ""),
                "base_role": body.get("base_role", "none"),
                "permissions": list(body.get("permissions", [])),
            }
            roles.append(role)
            self._persist()
            return self._response(201, role)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_org_custom_role(
        self, method: str, org: str, role_id: int, body: dict[str, Any]
    ) -> httpx.Response:
        roles: list[dict[str, Any]] = self.db.setdefault("org_custom_roles", {}).get(org, [])
        for idx, role in enumerate(roles):
            if role["id"] == role_id:
                if method == "GET":
                    return self._response(200, role)
                if method == "PATCH":
                    role.update(body)
                    role["id"] = role_id
                    self._persist()
                    return self._response(200, role)
                if method == "DELETE":
                    roles.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Organization custom role not found"})

    def _handle_copilot_policy(
        self, method: str, slug: str, body: dict[str, Any]
    ) -> httpx.Response:
        policies: dict[str, dict[str, Any]] = self.db.setdefault("copilot_policies", {})
        if method == "GET":
            policy = policies.get(
                slug,
                {
                    "seat_management_setting": "assign_selected",
                    "public_code_suggestions": "block",
                    "ide_chat": "enabled",
                    "cli": "enabled",
                },
            )
            return self._response(200, policy)
        if method in {"PUT", "PATCH"}:
            current = policies.setdefault(slug, {})
            current.update(body)
            self._persist()
            return self._response(200, current)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_codespaces_policy(
        self, method: str, org: str, body: dict[str, Any]
    ) -> httpx.Response:
        policies: dict[str, dict[str, Any]] = self.db.setdefault("codespaces_policies", {})
        if method == "GET":
            policy = policies.get(
                org,
                {
                    "visibility": "selected_members",
                    "idle_timeout_minutes": 30,
                    "retention_period_minutes": 43200,
                },
            )
            return self._response(200, policy)
        if method in {"PUT", "PATCH"}:
            current = policies.setdefault(org, {})
            current.update(body)
            self._persist()
            return self._response(200, current)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_repo_hooks(
        self, method: str, full_repo: str, body: dict[str, Any]
    ) -> httpx.Response:
        hooks: list[dict[str, Any]] = self.db.setdefault("repo_hooks", {}).setdefault(full_repo, [])
        if method == "GET":
            return self._response(200, hooks)
        if method == "POST":
            hid = self._next_id()
            cfg = dict(body.get("config") or {})
            if "secret" in cfg:
                cfg["secret"] = "********"
            hook = {
                "id": hid,
                "name": "web",
                "active": body.get("active", True),
                "events": list(body.get("events", ["push"])),
                "config": cfg,
            }
            hooks.append(hook)
            self._persist()
            return self._response(201, hook)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_repo_hook(
        self, method: str, full_repo: str, hook_id: int, body: dict[str, Any]
    ) -> httpx.Response:
        hooks: list[dict[str, Any]] = self.db.setdefault("repo_hooks", {}).get(full_repo, [])
        for idx, hook in enumerate(hooks):
            if hook["id"] == hook_id:
                if method == "GET":
                    return self._response(200, hook)
                if method == "PATCH":
                    if "config" in body and isinstance(body["config"], dict):
                        cfg = dict(body["config"])
                        if "secret" in cfg:
                            cfg["secret"] = "********"
                        hook["config"] = cfg
                    for k in ("active", "events"):
                        if k in body:
                            hook[k] = body[k]
                    self._persist()
                    return self._response(200, hook)
                if method == "DELETE":
                    hooks.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Repo hook not found"})

    def _handle_deploy_keys(
        self, method: str, full_repo: str, body: dict[str, Any]
    ) -> httpx.Response:
        keys: list[dict[str, Any]] = self.db.setdefault("deploy_keys", {}).setdefault(full_repo, [])
        if method == "GET":
            return self._response(200, keys)
        if method == "POST":
            kid = self._next_id()
            key_obj = {
                "id": kid,
                "title": body.get("title", ""),
                "key": body.get("key", ""),
                "read_only": bool(body.get("read_only", True)),
            }
            keys.append(key_obj)
            self._persist()
            return self._response(201, key_obj)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_deploy_key(self, method: str, full_repo: str, key_id: int) -> httpx.Response:
        keys: list[dict[str, Any]] = self.db.setdefault("deploy_keys", {}).get(full_repo, [])
        for idx, k in enumerate(keys):
            if k["id"] == key_id:
                if method == "GET":
                    return self._response(200, k)
                if method == "DELETE":
                    keys.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Deploy key not found"})

    def _handle_actions_permissions(
        self, method: str, scope: str, body: dict[str, Any]
    ) -> httpx.Response:
        db: dict[str, dict[str, Any]] = self.db.setdefault("actions_permissions", {})
        if method == "GET":
            return self._response(
                200,
                db.get(scope, {"enabled": True, "allowed_actions": "all"}),
            )
        if method == "PUT":
            cur = db.setdefault(scope, {})
            cur.update(body)
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_runner_groups(
        self, method: str, scope: str, body: dict[str, Any]
    ) -> httpx.Response:
        groups: list[dict[str, Any]] = self.db.setdefault("runner_groups", {}).setdefault(scope, [])
        if method == "GET":
            return self._response(200, {"total_count": len(groups), "runner_groups": groups})
        if method == "POST":
            gid = self._next_id()
            grp = {
                "id": gid,
                "name": body.get("name", ""),
                "visibility": body.get("visibility", "selected"),
                "allows_public_repositories": bool(body.get("allows_public_repositories", False)),
            }
            groups.append(grp)
            self._persist()
            return self._response(201, grp)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_runner_group(
        self, method: str, scope: str, group_id: int, body: dict[str, Any]
    ) -> httpx.Response:
        groups: list[dict[str, Any]] = self.db.setdefault("runner_groups", {}).get(scope, [])
        for idx, grp in enumerate(groups):
            if grp["id"] == group_id:
                if method == "GET":
                    return self._response(200, grp)
                if method == "PATCH":
                    grp.update(body)
                    grp["id"] = group_id
                    self._persist()
                    return self._response(200, grp)
                if method == "DELETE":
                    groups.pop(idx)
                    self._persist()
                    return self._response(204)
                return self._response(405, {"message": "Method Not Allowed"})
        return self._response(404, {"message": "Runner group not found"})

    def _handle_repo_variables(
        self, method: str, full_repo: str, body: dict[str, Any]
    ) -> httpx.Response:
        bucket: dict[str, dict[str, Any]] = self.db.setdefault("repo_variables", {}).setdefault(
            full_repo, {}
        )
        if method == "GET":
            return self._response(
                200, {"total_count": len(bucket), "variables": list(bucket.values())}
            )
        if method == "POST":
            name = str(body.get("name", ""))
            var = {"name": name, "value": str(body.get("value", ""))}
            bucket[name] = var
            self._persist()
            return self._response(201, var)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_repo_variable(
        self, method: str, full_repo: str, name: str, body: dict[str, Any]
    ) -> httpx.Response:
        bucket: dict[str, dict[str, Any]] = self.db.setdefault("repo_variables", {}).setdefault(
            full_repo, {}
        )
        if name not in bucket:
            return self._response(404, {"message": "Variable not found"})
        if method == "GET":
            return self._response(200, bucket[name])
        if method == "PATCH":
            if "value" in body:
                bucket[name]["value"] = str(body["value"])
            self._persist()
            return self._response(204)
        if method == "DELETE":
            del bucket[name]
            self._persist()
            return self._response(204)
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_repo_contents(
        self, method: str, full_repo: str, branch: str, file_path: str, body: dict[str, Any]
    ) -> httpx.Response:
        contents_db: dict[str, dict[str, dict[str, Any]]] = self.db.setdefault("repo_contents", {})
        bucket = contents_db.setdefault(f"{full_repo}@{branch}", {})
        if method == "GET":
            if file_path not in bucket:
                return self._response(404, {"message": "Not Found"})
            return self._response(200, bucket[file_path])
        if method == "PUT":
            existing = bucket.get(file_path)
            if existing is not None and body.get("sha") != existing["sha"]:
                return self._response(409, {"message": "SHA mismatch"})
            new_sha = f"sha_{self._next_id()}"
            entry = {
                "path": file_path,
                "sha": new_sha,
                "content": body.get("content", ""),
                "encoding": "base64",
            }
            bucket[file_path] = entry
            self._persist()
            return self._response(200 if existing else 201, {"content": entry})
        if method == "DELETE":
            existing = bucket.get(file_path)
            if existing is None:
                return self._response(404, {"message": "Not Found"})
            if body.get("sha") != existing["sha"]:
                return self._response(409, {"message": "SHA mismatch"})
            del bucket[file_path]
            self._persist()
            return self._response(200, {"commit": {"sha": f"del_{self._next_id()}"}})
        return self._response(405, {"message": "Method Not Allowed"})

    def _handle_graphql(self, body: dict[str, Any]) -> httpx.Response:
        query = str(body.get("query", ""))
        variables = body.get("variables") or {}
        data: dict[str, Any] = {
            "rateLimit": {"limit": 5000, "remaining": self.remaining, "cost": 1}
        }

        # Enterprise Admin GraphQL Mutations
        if "updateEnterpriseDefaultRepositoryPermissionSetting" in query:
            inp = variables.get("input", {})
            ent = self._find_enterprise_by_node_id(str(inp.get("enterpriseId", "")))
            if ent is None:
                return self._response(200, {"errors": [{"message": "Enterprise not found"}]})
            ent["default_repository_permission_setting"] = inp.get("settingValue")
            self._persist()
            data["updateEnterpriseDefaultRepositoryPermissionSetting"] = {
                "enterprise": self._enterprise_to_graphql(ent)
            }
            return self._response(200, {"data": data})

        if "updateEnterpriseTwoFactorAuthenticationRequiredSetting" in query:
            inp = variables.get("input", {})
            ent = self._find_enterprise_by_node_id(str(inp.get("enterpriseId", "")))
            if ent is None:
                return self._response(200, {"errors": [{"message": "Enterprise not found"}]})
            ent["two_factor_required_setting"] = inp.get("settingValue")
            self._persist()
            data["updateEnterpriseTwoFactorAuthenticationRequiredSetting"] = {
                "enterprise": self._enterprise_to_graphql(ent)
            }
            return self._response(200, {"data": data})

        if "updateEnterpriseMembersCanCreateRepositoriesSetting" in query:
            inp = variables.get("input", {})
            ent = self._find_enterprise_by_node_id(str(inp.get("enterpriseId", "")))
            if ent is None:
                return self._response(200, {"errors": [{"message": "Enterprise not found"}]})
            ent["members_can_create_repositories_setting"] = inp.get("settingValue")
            self._persist()
            data["updateEnterpriseMembersCanCreateRepositoriesSetting"] = {
                "enterprise": self._enterprise_to_graphql(ent)
            }
            return self._response(200, {"data": data})

        if "createIpAllowListEntry" in query:
            inp = variables.get("input", {})
            ent = self._find_enterprise_by_node_id(str(inp.get("ownerId", "")))
            if ent is None:
                return self._response(200, {"errors": [{"message": "Enterprise not found"}]})
            entry = {
                "id": f"IALE_mock_{self._next_id()}",
                "allowListValue": inp.get("allowListValue", ""),
                "name": inp.get("name", ""),
                "isActive": inp.get("isActive", True),
            }
            ent.setdefault("ip_allow_list_entries", []).append(entry)
            self._persist()
            data["createIpAllowListEntry"] = {"ipAllowListEntry": entry}
            return self._response(200, {"data": data})

        if "updateIpAllowListEntry" in query:
            inp = variables.get("input", {})
            entry_id = str(inp.get("ipAllowListEntryId", ""))
            for ent in self.db.get("enterprises", {}).values():
                for entry in ent.get("ip_allow_list_entries", []):
                    if entry["id"] == entry_id:
                        for k in ("allowListValue", "name", "isActive"):
                            if k in inp and inp[k] is not None:
                                entry[k] = inp[k]
                        self._persist()
                        data["updateIpAllowListEntry"] = {"ipAllowListEntry": entry}
                        return self._response(200, {"data": data})
            return self._response(200, {"errors": [{"message": "IP allow list entry not found"}]})

        if "deleteIpAllowListEntry" in query:
            inp = variables.get("input", {})
            entry_id = str(inp.get("ipAllowListEntryId", ""))
            for ent in self.db.get("enterprises", {}).values():
                entries: list[dict[str, Any]] = ent.get("ip_allow_list_entries", [])
                for idx, entry in enumerate(entries):
                    if entry["id"] == entry_id:
                        removed = entries.pop(idx)
                        self._persist()
                        data["deleteIpAllowListEntry"] = {"ipAllowListEntry": removed}
                        return self._response(200, {"data": data})
            return self._response(200, {"errors": [{"message": "IP allow list entry not found"}]})

        if "createEnterpriseOrganization" in query:
            inp = variables.get("input", {})
            ent = self._find_enterprise_by_node_id(str(inp.get("enterpriseId", "")))
            if ent is None:
                return self._response(200, {"errors": [{"message": "Enterprise not found"}]})
            login = str(inp.get("login", ""))
            oid = self._next_id()
            org = {
                "id": oid,
                "node_id": f"O_mock_{oid}",
                "login": login,
                "name": inp.get("profileName", login),
                "description": "",
                "email": inp.get("billingEmail", ""),
                "two_factor_requirement_enabled": True,
            }
            self.db.setdefault("organizations", {})[login] = org
            self._persist()
            data["createEnterpriseOrganization"] = {
                "organization": {
                    "id": org["node_id"],
                    "databaseId": org["id"],
                    "login": org["login"],
                    "name": org["name"],
                }
            }
            return self._response(200, {"data": data})

        # Repository Mutations
        if "createRepository" in query:
            inp = variables.get("input", {})
            owner_id = inp.get("ownerId")
            org_login = next(
                (k for k, o in self.db["organizations"].items() if o["node_id"] == owner_id),
                "acme",
            )
            name = str(inp.get("name", ""))
            full_name = f"{org_login}/{name}"
            rid = self._next_id()
            vis = str(inp.get("visibility", "PRIVATE")).lower()
            repo = {
                "id": rid,
                "node_id": f"R_mock_{rid}",
                "org": org_login,
                "name": name,
                "full_name": full_name,
                "description": inp.get("description", ""),
                "private": vis != "public",
                "visibility": vis,
                "default_branch": "main",
                "delete_branch_on_merge": False,
                "allow_squash_merge": True,
                "allow_merge_commit": True,
                "allow_rebase_merge": True,
                "has_issues": inp.get("hasIssuesEnabled", True),
                "has_wiki": inp.get("hasWikiEnabled", True),
                "archived": False,
                "topics": [],
            }
            self.db["repositories"][full_name] = repo
            self._persist()
            data["createRepository"] = {"repository": self._repo_to_graphql(repo)}
            return self._response(200, {"data": data})

        if "updateRepository" in query:
            inp = variables.get("input", {})
            found_repo = self._find_repo_by_node_id(str(inp.get("repositoryId", "")))
            if found_repo is None:
                return self._response(200, {"errors": [{"message": "Repository not found"}]})
            mapping = {
                "description": "description",
                "hasIssuesEnabled": "has_issues",
                "hasWikiEnabled": "has_wiki",
                "deleteBranchOnMerge": "delete_branch_on_merge",
                "squashMergeAllowed": "allow_squash_merge",
                "mergeCommitAllowed": "allow_merge_commit",
                "rebaseMergeAllowed": "allow_rebase_merge",
            }
            for gql_key, rest_key in mapping.items():
                if gql_key in inp and inp[gql_key] is not None:
                    found_repo[rest_key] = inp[gql_key]
            self._persist()
            data["updateRepository"] = {"repository": self._repo_to_graphql(found_repo)}
            return self._response(200, {"data": data})

        if "updateTopics" in query:
            inp = variables.get("input", {})
            found_repo = self._find_repo_by_node_id(str(inp.get("repositoryId", "")))
            if found_repo is None:
                return self._response(200, {"errors": [{"message": "Repository not found"}]})
            found_repo["topics"] = list(inp.get("topicNames", []))
            self._persist()
            data["updateTopics"] = {"repository": self._repo_to_graphql(found_repo)}
            return self._response(200, {"data": data})

        # Queries
        if "viewer" in query:
            data["viewer"] = {"login": "gh-iac-mock-bot"}

        if "enterprise(" in query:
            ent_slug = str(variables.get("slug", "acme-corp"))
            ent = self.db.get("enterprises", {}).get(ent_slug)
            data["enterprise"] = self._enterprise_to_graphql(ent) if ent is not None else None

        if "organization" in query:
            login = str(variables.get("login", "acme"))
            org = self.db["organizations"].get(login)
            if org is None:
                data["organization"] = None
            else:
                org_gql: dict[str, Any] = {
                    "id": org["node_id"],
                    "databaseId": org["id"],
                    "login": org["login"],
                    "name": org.get("name"),
                    "description": org.get("description"),
                    "email": org.get("email"),
                    "requiresTwoFactorAuthentication": org.get("two_factor_requirement_enabled"),
                    "rulesets": {
                        "nodes": [
                            {
                                "databaseId": rs["id"],
                                "name": rs["name"],
                                "target": str(rs.get("target", "branch")).upper(),
                                "enforcement": str(rs.get("enforcement", "active")).upper(),
                                "conditions": rs.get("conditions", {}),
                                "rules": rs.get("rules", []),
                                "bypassActors": rs.get("bypass_actors", []),
                            }
                            for rs in self.db.get("org_rulesets", {}).get(login, [])
                        ]
                    },
                    "membersWithRole": {
                        "edges": [
                            {
                                "role": str(m.get("role", "member")).upper(),
                                "node": {"login": uname},
                            }
                            for uname, m in self.db.get("org_memberships", {})
                            .get(login, {})
                            .items()
                        ]
                    },
                    "packages": {
                        "nodes": list(self.db.get("org_packages", {}).get(login, []))
                    },
                }
                if "team(" in query:
                    slug = str(variables.get("slug", ""))
                    team = self.db["teams"].get(f"{login}/{slug}")
                    if team is None:
                        org_gql["team"] = None
                    else:
                        org_gql["team"] = {
                            "id": team["node_id"],
                            "databaseId": team["id"],
                            "slug": team["slug"],
                            "name": team["name"],
                            "description": team.get("description", ""),
                            "privacy": "SECRET"
                            if team.get("privacy") == "secret"
                            else "VISIBLE",
                            "repositories": {
                                "edges": [
                                    {
                                        "permission": str(perm).upper(),
                                        "node": {"nameWithOwner": full_repo},
                                    }
                                    for full_repo, perm in team.get("repos", {}).items()
                                ]
                            },
                        }
                data["organization"] = org_gql

        if "repository(" in query:
            owner = str(variables.get("owner", "acme"))
            name = str(variables.get("name", ""))
            repo = self.db["repositories"].get(f"{owner}/{name}")
            data["repository"] = self._repo_to_graphql(repo) if repo is not None else None

        return self._response(200, {"data": data})

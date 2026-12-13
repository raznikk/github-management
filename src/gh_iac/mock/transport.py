"""Stateful in-memory mock GitHub API transport for `--mock` sandbox and tests."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import httpx

from gh_iac.core.auth import AuthProvider
from gh_iac.core.secrets import SecretString
from gh_iac.mock.fixtures import default_seed_data


class MockAuthProvider(AuthProvider):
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

    def _handle_graphql(self, body: dict[str, Any]) -> httpx.Response:
        query = str(body.get("query", ""))
        variables = body.get("variables") or {}
        data: dict[str, Any] = {
            "rateLimit": {"limit": 5000, "remaining": self.remaining, "cost": 1}
        }
        if "viewer" in query:
            data["viewer"] = {"login": "gh-iac-mock-bot"}
        if "organization" in query:
            login = variables.get("login", "acme")
            data["organization"] = self.db["organizations"].get(login)
        if "repository" in query:
            owner = variables.get("owner", "acme")
            name = variables.get("name", "")
            data["repository"] = self.db["repositories"].get(f"{owner}/{name}")
        return self._response(200, {"data": data})

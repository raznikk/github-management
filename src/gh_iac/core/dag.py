"""Directed Acyclic Graph (DAG) dependency resolver with cycle detection."""

from __future__ import annotations

from collections import defaultdict

from gh_iac.core.config import ResourceSpec


class CyclicDependencyError(Exception):
    """Raised when a circular dependency is detected in the resource graph."""

    def __init__(self, cycle: list[str]) -> None:
        self.cycle = cycle
        super().__init__(f"Cyclic dependency detected: {' -> '.join(cycle)}")


class UnknownDependencyError(Exception):
    """Raised when a resource declares a `depends_on` target that does not exist."""

    def __init__(self, resource_id: str, missing_dep: str) -> None:
        self.resource_id = resource_id
        self.missing_dep = missing_dep
        super().__init__(
            f"Resource '{resource_id}' depends on unknown resource '{missing_dep}'."
        )


class DependencyGraph:
    """Topological DAG supporting parallel batch resolution and cycle traces."""

    def __init__(self) -> None:
        self._deps: dict[str, set[str]] = {}

    def add_node(self, node_id: str, *, depends_on: list[str] | set[str] | None = None) -> None:
        """Register `node_id` and its upstream dependencies."""
        deps = self._deps.setdefault(node_id, set())
        if depends_on:
            for dep in depends_on:
                if dep == node_id:
                    raise CyclicDependencyError([node_id, node_id])
                deps.add(dep)
                self._deps.setdefault(dep, set())

    def _find_cycle(self, remaining: set[str]) -> list[str]:
        """DFS on remaining nodes to produce a human-readable cycle trace."""
        visited: set[str] = set()
        stack: list[str] = []
        in_stack: set[str] = set()

        def dfs(node: str) -> list[str] | None:
            visited.add(node)
            stack.append(node)
            in_stack.add(node)
            for dep in sorted(self._deps.get(node, set())):
                if dep not in remaining:
                    continue
                if dep in in_stack:
                    idx = stack.index(dep)
                    return stack[idx:] + [dep]
                if dep not in visited:
                    found = dfs(dep)
                    if found:
                        return found
            stack.pop()
            in_stack.remove(node)
            return None

        for node in sorted(remaining):
            if node not in visited:
                found = dfs(node)
                if found:
                    return found
        return sorted(remaining)

    def topological_batches(self) -> list[list[str]]:
        """Return nodes grouped into parallelizable topological batches (Kahn's algorithm)."""
        in_degree: dict[str, int] = {node: len(deps) for node, deps in self._deps.items()}
        dependents: dict[str, set[str]] = defaultdict(set)
        for node, deps in self._deps.items():
            for dep in deps:
                dependents[dep].add(node)

        batches: list[list[str]] = []
        processed: set[str] = set()

        while len(processed) < len(self._deps):
            ready = sorted(
                node for node, deg in in_degree.items() if deg == 0 and node not in processed
            )
            if not ready:
                remaining = set(self._deps.keys()) - processed
                raise CyclicDependencyError(self._find_cycle(remaining))

            batches.append(ready)
            for node in ready:
                processed.add(node)
                for child in dependents[node]:
                    in_degree[child] -= 1

        return batches


def infer_dependencies(resources: list[ResourceSpec]) -> DependencyGraph:
    """Build a `DependencyGraph` from explicit `depends_on` and GitHub hierarchy rules.

    Hierarchy: `enterprise_policy` -> `enterprise_organization` -> `organization` -> `team`/`repository` -> `ruleset`,
    and `emu_external_group` + `team` -> `emu_team_mapping`.
    """
    graph = DependencyGraph()
    enterprise_policy_by_slug: dict[str, str] = {}
    enterprise_org_by_login: dict[str, str] = {}
    org_by_name: dict[str, str] = {}
    team_by_key: dict[str, str] = {}
    repo_by_full_name: dict[str, str] = {}
    emu_group_by_name: dict[str, str] = {}

    for spec in resources:
        if spec.kind == "enterprise_policy":
            slug = str(spec.attributes.get("enterprise") or spec.attributes.get("slug") or spec.key)
            enterprise_policy_by_slug[slug] = spec.resource_id
        elif spec.kind == "enterprise_organization":
            login = str(spec.attributes.get("login") or spec.key)
            enterprise_org_by_login[login] = spec.resource_id
        elif spec.kind == "organization":
            name = str(spec.attributes.get("login") or spec.attributes.get("name") or spec.key)
            org_by_name[name] = spec.resource_id
        elif spec.kind == "team":
            org = str(spec.attributes.get("org", ""))
            slug = str(spec.attributes.get("slug") or spec.attributes.get("name") or spec.key)
            if org:
                team_by_key[f"{org}/{slug}"] = spec.resource_id
        elif spec.kind == "repository":
            org = str(spec.attributes.get("org", ""))
            name = str(spec.attributes.get("name", spec.key))
            if org:
                repo_by_full_name[f"{org}/{name}"] = spec.resource_id
        elif spec.kind == "emu_external_group":
            display = str(spec.attributes.get("display_name") or spec.key)
            emu_group_by_name[display] = spec.resource_id

    known_ids = {spec.resource_id for spec in resources}
    for spec in resources:
        deps: set[str] = set()

        # Explicit depends_on list
        explicit = spec.attributes.get("depends_on")
        if isinstance(explicit, list):
            for dep in explicit:
                dep_id = str(dep)
                if dep_id not in known_ids:
                    raise UnknownDependencyError(spec.resource_id, dep_id)
                deps.add(dep_id)

        # Implicit GitHub hierarchy dependencies
        if spec.kind in {
            "enterprise_ip_allow_list",
            "enterprise_organization",
            "enterprise_audit_stream",
            "enterprise_custom_role",
            "enterprise_actions_policy",
            "enterprise_app_installation",
            "enterprise_runner_group",
            "copilot_enterprise_policy",
        }:
            ent = str(spec.attributes.get("enterprise", ""))
            if ent in enterprise_policy_by_slug:
                deps.add(enterprise_policy_by_slug[ent])
        elif spec.kind == "organization":
            login = str(spec.attributes.get("login") or spec.attributes.get("name") or spec.key)
            if login in enterprise_org_by_login:
                deps.add(enterprise_org_by_login[login])
        elif spec.kind in {
            "team",
            "repository",
            "organization_member",
            "organization_package",
            "organization_actions_policy",
            "organization_app_installation",
            "organization_runner_group",
            "organization_secret",
            "dependabot_org_secret",
            "organization_variable",
            "organization_webhook",
            "organization_ruleset",
            "custom_organization_role",
            "custom_repository_role",
            "security_manager_team",
            "codespaces_policy",
        }:
            org = str(spec.attributes.get("org", ""))
            if org in org_by_name:
                deps.add(org_by_name[org])
        elif spec.kind in {
            "ruleset",
            "repository_secret",
            "dependabot_repo_secret",
            "dependabot_settings",
            "repository_variable",
            "repository_actions_policy",
            "repository_autolink",
            "repository_collaborator",
            "repository_pages",
            "repository_environment",
            "repository_webhook",
            "repository_deploy_key",
            "security_analysis",
        }:
            repo_ref = str(spec.attributes.get("repository", ""))
            if repo_ref in repo_by_full_name:
                deps.add(repo_by_full_name[repo_ref])
        elif spec.kind == "emu_team_mapping":
            org = str(spec.attributes.get("org", ""))
            team_slug = str(spec.attributes.get("team_slug", ""))
            group_name = str(spec.attributes.get("group_name", ""))
            if f"{org}/{team_slug}" in team_by_key:
                deps.add(team_by_key[f"{org}/{team_slug}"])
            if group_name in emu_group_by_name:
                deps.add(emu_group_by_name[group_name])

        graph.add_node(spec.resource_id, depends_on=deps)

    return graph

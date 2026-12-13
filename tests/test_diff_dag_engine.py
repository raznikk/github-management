"""Unit tests for structural diffing, DAG resolution, and async execution."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from gh_iac.core.config import ResourceSpec
from gh_iac.core.dag import (
    CyclicDependencyError,
    DependencyGraph,
    UnknownDependencyError,
    infer_dependencies,
)
from gh_iac.core.diff import PlanAction, compute_diff, plan_resource, plan_unmanaged
from gh_iac.core.engine import execute_dag
from gh_iac.core.secrets import MASKED_VALUE, SecretString


def test_compute_diff_coalesces_server_defaults_and_unordered_lists() -> None:
    desired = {
        "name": "svc-billing",
        "visibility": "private",
        "topics": ["tier-1", "billing"],
    }
    current = {
        "id": 3001,
        "node_id": "R_kgDOAAALuQ",
        "name": "svc-billing",
        "visibility": "private",
        "topics": ["billing", "tier-1"],  # different order, same set
        "has_wiki": False,  # extra server default not declared in desired
    }
    assert compute_diff(desired, current) == []


def test_compute_diff_masks_sensitive_fields() -> None:
    desired = {
        "webhook_secret": "new-secret",
        "api_token": SecretString("ghp_new"),
        "description": "updated",
    }
    current = {
        "webhook_secret": "old-secret",
        "api_token": "ghp_old",
        "description": "old",
    }
    changes = {c.field: c for c in compute_diff(desired, current)}
    assert changes["webhook_secret"].before == MASKED_VALUE
    assert changes["webhook_secret"].after == MASKED_VALUE
    assert changes["webhook_secret"].sensitive is True
    assert changes["api_token"].before == MASKED_VALUE
    assert changes["api_token"].after == MASKED_VALUE
    assert changes["description"].before == "old"
    assert changes["description"].after == "updated"


def test_plan_resource_and_unmanaged_non_destructive_default() -> None:
    spec = ResourceSpec(
        kind="repository",
        key="billing",
        attributes={"org": "acme", "name": "svc-billing", "visibility": "private"},
        source_file=Path("repos.toml"),
    )
    assert plan_resource(spec, None).action == PlanAction.CREATE
    assert (
        plan_resource(spec, {"org": "acme", "name": "svc-billing", "visibility": "private"}).action
        == PlanAction.NOOP
    )
    assert (
        plan_resource(spec, {"org": "acme", "name": "svc-billing", "visibility": "public"}).action
        == PlanAction.UPDATE
    )

    assert plan_unmanaged("repository.old", "repository", {"name": "old"}).action == PlanAction.DRIFT
    assert (
        plan_unmanaged("repository.old", "repository", {"name": "old"}, prune=True).action
        == PlanAction.DELETE
    )


def test_dag_topological_batches_and_hierarchy_inference() -> None:
    resources = [
        ResourceSpec(
            kind="ruleset",
            key="protect-main",
            attributes={"repository": "acme/svc-billing"},
            source_file=Path("r.toml"),
        ),
        ResourceSpec(
            kind="repository",
            key="billing",
            attributes={"org": "acme", "name": "svc-billing"},
            source_file=Path("r.toml"),
        ),
        ResourceSpec(
            kind="team",
            key="platform",
            attributes={"org": "acme", "name": "platform"},
            source_file=Path("t.toml"),
        ),
        ResourceSpec(
            kind="organization",
            key="acme",
            attributes={"name": "acme"},
            source_file=Path("o.toml"),
        ),
    ]
    graph = infer_dependencies(resources)
    batches = graph.topological_batches()
    assert batches == [
        ["organization.acme"],
        ["repository.billing", "team.platform"],
        ["ruleset.protect-main"],
    ]


def test_dag_cycle_detection() -> None:
    graph = DependencyGraph()
    graph.add_node("a", depends_on=["b"])
    graph.add_node("b", depends_on=["c"])
    graph.add_node("c", depends_on=["a"])

    with pytest.raises(CyclicDependencyError) as exc_info:
        graph.topological_batches()
    assert len(exc_info.value.cycle) >= 3
    assert exc_info.value.cycle[0] == exc_info.value.cycle[-1]


@pytest.mark.asyncio
async def test_execute_dag_respects_order_and_concurrency_limit() -> None:
    graph = DependencyGraph()
    graph.add_node("org")
    graph.add_node("repo1", depends_on=["org"])
    graph.add_node("repo2", depends_on=["org"])
    graph.add_node("repo3", depends_on=["org"])
    graph.add_node("ruleset", depends_on=["repo1"])

    active = 0
    max_active = 0
    order: list[str] = []

    async def worker(node_id: str) -> str:
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.01)
        order.append(node_id)
        active -= 1
        return f"done:{node_id}"

    # Concurrency = 1 forces strictly sequential execution
    results = await execute_dag(graph, worker, concurrency=1)
    assert max_active == 1
    assert order[0] == "org"
    assert order[-1] == "ruleset"
    assert results["ruleset"] == "done:ruleset"

    # Concurrency = 2 allows parallelism capped at 2 across the 3 parallel repos
    active = 0
    max_active = 0
    await execute_dag(graph, worker, concurrency=2)
    assert max_active == 2


def test_nested_secret_masked_on_create_and_unknown_depends_on_rejected() -> None:
    changes = compute_diff({"auth": {"webhook_secret": "top-secret", "mode": "hmac"}}, None)
    assert changes[0].after == {"webhook_secret": MASKED_VALUE, "mode": "hmac"}

    bad_spec = ResourceSpec(
        kind="repository",
        key="billing",
        attributes={"depends_on": ["organization.nonexistent"]},
        source_file=Path("r.toml"),
    )
    with pytest.raises(UnknownDependencyError, match="organization.nonexistent"):
        infer_dependencies([bad_spec])

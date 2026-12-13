"""Async DAG execution engine with configurable concurrency worker pool."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

from gh_iac.core.dag import DependencyGraph

T = TypeVar("T")


async def execute_dag(
    graph: DependencyGraph,
    worker: Callable[[str], Awaitable[T]],
    *,
    concurrency: int = 10,
) -> dict[str, T]:
    """Execute `worker(node_id)` in topological batches bounded by `concurrency`.

    Setting `concurrency=1` forces strictly sequential execution.
    """
    semaphore = asyncio.Semaphore(max(1, concurrency))
    results: dict[str, T] = {}

    async def _run_node(node_id: str) -> tuple[str, T]:
        async with semaphore:
            return node_id, await worker(node_id)

    for batch in graph.topological_batches():
        batch_results = await asyncio.gather(*(_run_node(nid) for nid in batch))
        for nid, value in batch_results:
            results[nid] = value

    return results

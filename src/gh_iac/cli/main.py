"""Typer CLI entrypoint for `gh-iac` (`validate`, `plan`, `apply`, `drift`, `import`)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from gh_iac.cli.formatters import (
    format_imported_toml,
    format_plan_json,
    format_plan_markdown,
    render_plan_human,
)
from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import SUPPORTED_KINDS, LoadedWorkspace, ResourceKind, ResourceSpec
from gh_iac.core.dag import CyclicDependencyError, UnknownDependencyError, infer_dependencies
from gh_iac.core.diff import PlanAction, ResourcePlan, plan_resource, plan_unmanaged
from gh_iac.core.engine import execute_dag
from gh_iac.core.linter import LintSeverity, lint_workspace
from gh_iac.core.loader import ConfigLoadError, load_workspace
from gh_iac.core.state import (
    ResourceState,
    StateBackendError,
    StateFile,
    build_state_backend,
    compute_config_hash,
)
from gh_iac.providers.base import RemoteResource
from gh_iac.providers.registry import build_provider_registry

app = typer.Typer(
    name="gh-iac",
    help="Declarative Infrastructure-as-Code management engine for GitHub (GHEC, GHES, EMU).",
    no_args_is_help=True,
)
console = Console()
err_console = Console(stderr=True)


def _mock_state_path(ws: LoadedWorkspace) -> Path:
    return ws.root_dir / ".gh-iac" / "mock-remote.json"


def _load_or_exit(config_dir: Path, env: str | None) -> LoadedWorkspace:
    try:
        return load_workspace(config_dir, env=env)
    except (ConfigLoadError, CyclicDependencyError, UnknownDependencyError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1) from exc


async def _compute_plans(
    ws: LoadedWorkspace,
    *,
    mock: bool,
    concurrency: int | None,
    prune: bool = False,
) -> tuple[list[ResourcePlan], dict[str, RemoteResource | None], StateFile]:
    graph = infer_dependencies(ws.resources)
    spec_by_id = {r.resource_id: r for r in ws.resources}
    eff_concurrency = concurrency if concurrency is not None else ws.project.concurrency
    backend = build_state_backend(ws.project.state, root_dir=ws.root_dir)
    state = await backend.read()

    async with GitHubClient.from_project(
        ws.project,
        mock_override=mock,
        mock_state_file=_mock_state_path(ws) if (mock or ws.project.target.mock) else None,
    ) as client:
        registry = build_provider_registry(client)

        async def _read_node(resource_id: str) -> tuple[ResourcePlan, RemoteResource | None]:
            spec = spec_by_id[resource_id]
            remote = await registry[spec.kind].read(spec)
            current_attrs = remote.attributes if remote is not None else None
            return plan_resource(spec, current_attrs), remote

        results = await execute_dag(graph, _read_node, concurrency=eff_concurrency)

    plans: list[ResourcePlan] = []
    remotes: dict[str, RemoteResource | None] = {}
    for batch in graph.topological_batches():
        for rid in batch:
            p, rem = results[rid]
            plans.append(p)
            remotes[rid] = rem

    # Detect resources tracked in state but removed from TOML (non-destructive DRIFT by default)
    for rid, tracked in state.resources.items():
        if rid not in spec_by_id:
            plans.append(
                plan_unmanaged(rid, tracked.kind, tracked.attributes, prune=prune)
            )

    return plans, remotes, state


@app.command()
def validate(
    config: Annotated[Path, typer.Option("--config", "-c", help="Workspace directory.")] = Path("."),
    env: Annotated[str | None, typer.Option("--env", help="Optional overlay environment.")] = None,
) -> None:
    """Validate `gh-iac.toml`, resource `*.toml` files, and the dependency DAG."""
    ws = _load_or_exit(config, env)
    try:
        graph = infer_dependencies(ws.resources)
        batches = graph.topological_batches()
    except (CyclicDependencyError, UnknownDependencyError) as exc:
        err_console.print(f"[red]Validation failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    console.print(
        f"[green]Valid workspace '{ws.project.name}'[/green]: "
        f"{len(ws.resources)} resource(s) across {len(batches)} DAG stage(s)."
    )


@app.command()
def lint(
    config: Annotated[Path, typer.Option("--config", "-c", help="Workspace directory.")] = Path("."),
    env: Annotated[str | None, typer.Option("--env", help="Optional overlay environment.")] = None,
    strict: Annotated[bool, typer.Option("--strict", help="Treat warnings as errors.")] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Output machine-readable JSON.")] = False,
) -> None:
    """Run pre-flight governance and naming lint checks on TOML manifests."""
    ws = _load_or_exit(config, env)
    findings = lint_workspace(ws)
    if json_output:
        typer.echo(json.dumps([f.model_dump() for f in findings], indent=2))
    elif not findings:
        console.print(f"[green]Lint passed with 0 findings for '{ws.project.name}'.[/green]")
    else:
        for f in findings:
            color = "red" if f.severity == LintSeverity.ERROR else "yellow"
            console.print(
                f"[{color}]{f.severity.value} [{f.code}][/{color}] "
                f"{f.resource_id}: {f.message}"
            )

    has_error = any(f.severity == LintSeverity.ERROR for f in findings)
    if has_error or (strict and findings):
        raise typer.Exit(code=1)


@app.command()
def plan(
    config: Annotated[Path, typer.Option("--config", "-c", help="Workspace directory.")] = Path("."),
    env: Annotated[str | None, typer.Option("--env", help="Optional overlay environment.")] = None,
    concurrency: Annotated[int | None, typer.Option("--concurrency", help="Worker pool size.")] = None,
    mock: Annotated[bool, typer.Option("--mock", help="Use seeded local mock GitHub API.")] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Output machine-readable JSON.")] = False,
    markdown: Annotated[bool, typer.Option("--markdown", help="Output collapsible PR Markdown.")] = False,
    prune: Annotated[bool, typer.Option("--prune", help="Plan deletion of unmanaged resources.")] = False,
) -> None:
    """Compute and display the execution plan without mutating GitHub."""
    ws = _load_or_exit(config, env)
    try:
        plans, _, _ = asyncio.run(
            _compute_plans(ws, mock=mock, concurrency=concurrency, prune=prune)
        )
    except (CyclicDependencyError, UnknownDependencyError, GitHubAPIError, StateBackendError) as exc:
        err_console.print(f"[red]Plan failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if json_output:
        typer.echo(format_plan_json(plans))
    elif markdown:
        typer.echo(format_plan_markdown(plans))
    else:
        render_plan_human(plans, console)


@app.command()
def apply(
    config: Annotated[Path, typer.Option("--config", "-c", help="Workspace directory.")] = Path("."),
    env: Annotated[str | None, typer.Option("--env", help="Optional overlay environment.")] = None,
    concurrency: Annotated[int | None, typer.Option("--concurrency", help="Worker pool size.")] = None,
    mock: Annotated[bool, typer.Option("--mock", help="Use seeded local mock GitHub API.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Plan only; do not apply changes.")] = False,
    prune: Annotated[bool, typer.Option("--prune", help="Delete unmanaged resources tracked in state.")] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Output machine-readable JSON.")] = False,
) -> None:
    """Apply the declarative TOML configuration to GitHub and update state."""
    ws = _load_or_exit(config, env)
    eff_concurrency = concurrency if concurrency is not None else ws.project.concurrency

    async def _run_apply() -> list[ResourcePlan]:
        if dry_run:
            plans, _, _ = await _compute_plans(
                ws, mock=mock, concurrency=eff_concurrency, prune=prune
            )
            return plans

        spec_by_id = {r.resource_id: r for r in ws.resources}
        graph = infer_dependencies(ws.resources)
        backend = build_state_backend(ws.project.state, root_dir=ws.root_dir)

        async with backend.locked(holder="gh-iac-apply"):
            plans, remotes, state = await _compute_plans(
                ws, mock=mock, concurrency=eff_concurrency, prune=prune
            )
            plan_by_id = {p.resource_id: p for p in plans}
            state.project = ws.project.name

            async with GitHubClient.from_project(
                ws.project,
                mock_override=mock,
                mock_state_file=_mock_state_path(ws) if (mock or ws.project.target.mock) else None,
            ) as client:
                registry = build_provider_registry(client)

                async def _apply_node(rid: str) -> None:
                    p = plan_by_id[rid]
                    spec = spec_by_id[rid]
                    provider = registry[spec.kind]
                    remote = remotes.get(rid)

                    if p.action == PlanAction.CREATE:
                        created = await provider.create(spec)
                        state.resources[rid] = ResourceState(
                            resource_id=rid,
                            kind=spec.kind,
                            remote_id=created.remote_id,
                            node_id=created.node_id,
                            config_hash=compute_config_hash(spec.attributes),
                            attributes=created.attributes,
                        )
                    elif p.action == PlanAction.UPDATE and remote is not None:
                        updated = await provider.update(spec, remote)
                        state.resources[rid] = ResourceState(
                            resource_id=rid,
                            kind=spec.kind,
                            remote_id=updated.remote_id,
                            node_id=updated.node_id,
                            config_hash=compute_config_hash(spec.attributes),
                            attributes=updated.attributes,
                        )
                    elif p.action == PlanAction.NOOP and remote is not None and rid not in state.resources:
                        state.resources[rid] = ResourceState(
                            resource_id=rid,
                            kind=spec.kind,
                            remote_id=remote.remote_id,
                            node_id=remote.node_id,
                            config_hash=compute_config_hash(spec.attributes),
                            attributes=remote.attributes,
                        )

                await execute_dag(graph, _apply_node, concurrency=eff_concurrency)

                if prune:
                    for p in plans:
                        if p.action == PlanAction.DELETE and p.resource_id in state.resources:
                            tracked = state.resources[p.resource_id]
                            tracked_key = tracked.resource_id.split(".", 1)[-1]
                            tracked_spec = ResourceSpec(
                                kind=tracked.kind,
                                key=tracked_key,
                                attributes=tracked.attributes,
                                source_file=ws.root_dir / "state.json",
                            )
                            remote_obj = RemoteResource(
                                remote_id=tracked.remote_id,
                                node_id=tracked.node_id,
                                attributes=tracked.attributes,
                            )
                            await registry[tracked.kind].delete(tracked_spec, remote_obj)
                            del state.resources[p.resource_id]

            await backend.write(state)
        return plans

    plans = asyncio.run(_run_apply())
    if json_output:
        typer.echo(format_plan_json(plans))
    else:
        render_plan_human(plans, console)
        if dry_run:
            console.print("[dim](dry-run: no changes were applied)[/dim]")
        else:
            console.print("[green]Apply complete.[/green]")


@app.command()
def drift(
    config: Annotated[Path, typer.Option("--config", "-c", help="Workspace directory.")] = Path("."),
    env: Annotated[str | None, typer.Option("--env", help="Optional overlay environment.")] = None,
    concurrency: Annotated[int | None, typer.Option("--concurrency", help="Worker pool size.")] = None,
    mock: Annotated[bool, typer.Option("--mock", help="Use seeded local mock GitHub API.")] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Output machine-readable JSON.")] = False,
) -> None:
    """Detect drift between TOML manifests, state, and live GitHub reality."""
    ws = _load_or_exit(config, env)
    plans, _, _ = asyncio.run(
        _compute_plans(ws, mock=mock, concurrency=concurrency, prune=False)
    )
    drifted = [p for p in plans if p.action != PlanAction.NOOP]
    if json_output:
        typer.echo(format_plan_json(drifted))
        if drifted:
            raise typer.Exit(code=2)
    elif not drifted:
        console.print("[green]No drift detected.[/green]")
    else:
        render_plan_human(drifted, console)
        raise typer.Exit(code=2)


@app.command(name="import")
def import_cmd(
    kind: Annotated[str, typer.Argument(help="Resource kind (organization, team, repository, ruleset).")],
    identifier: Annotated[str, typer.Argument(help="Natural GitHub identifier (e.g. acme/svc-billing).")],
    config: Annotated[Path, typer.Option("--config", "-c", help="Workspace directory.")] = Path("."),
    mock: Annotated[bool, typer.Option("--mock", help="Use seeded local mock GitHub API.")] = False,
) -> None:
    """Import an existing GitHub resource and print a declarative TOML block."""
    if kind not in SUPPORTED_KINDS:
        err_console.print(
            f"[red]Error:[/red] Unsupported kind '{kind}'. Expected one of: {', '.join(SUPPORTED_KINDS)}."
        )
        raise typer.Exit(code=1)

    ws = _load_or_exit(config, None)
    typed_kind: ResourceKind = kind  # type: ignore[assignment]

    async def _run_import() -> RemoteResource | None:
        async with GitHubClient.from_project(
            ws.project,
            mock_override=mock,
            mock_state_file=_mock_state_path(ws) if (mock or ws.project.target.mock) else None,
        ) as client:
            registry = build_provider_registry(client)
            return await registry[typed_kind].import_resource(identifier)

    remote = asyncio.run(_run_import())
    if remote is None:
        err_console.print(f"[red]Error:[/red] {kind} '{identifier}' not found.")
        raise typer.Exit(code=1)

    key = identifier.split("/")[-1].split(":")[-1].split("#")[-1]
    typer.echo(format_imported_toml(typed_kind, key, remote.attributes))

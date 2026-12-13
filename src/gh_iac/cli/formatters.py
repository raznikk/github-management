"""Rich human-readable, JSON, and TOML formatters for gh-iac CLI output."""

from __future__ import annotations

import json
import re
from typing import Any

from rich.console import Console

from gh_iac.core.config import ResourceKind
from gh_iac.core.diff import PlanAction, ResourcePlan

_ACTION_STYLES: dict[PlanAction, tuple[str, str]] = {
    PlanAction.CREATE: ("+", "green"),
    PlanAction.UPDATE: ("~", "yellow"),
    PlanAction.DELETE: ("-", "red"),
    PlanAction.DRIFT: ("!", "magenta"),
    PlanAction.NOOP: ("=", "dim"),
}


def render_plan_human(plans: list[ResourcePlan], console: Console) -> None:
    """Render Terraform-style colorized plan output using Rich."""
    counts = {action: 0 for action in PlanAction}
    for plan in plans:
        counts[plan.action] += 1
        symbol, color = _ACTION_STYLES[plan.action]
        if plan.action == PlanAction.NOOP:
            continue
        console.print(f"[{color}]{symbol} {plan.action.value} {plan.resource_id}[/{color}]")
        for change in plan.changes:
            console.print(
                f"    [dim]{change.field}:[/dim] "
                f"[red]{change.before!r}[/red] -> [green]{change.after!r}[/green]"
            )

    console.print(
        f"\nPlan: [green]{counts[PlanAction.CREATE]} to create[/green], "
        f"[yellow]{counts[PlanAction.UPDATE]} to update[/yellow], "
        f"[red]{counts[PlanAction.DELETE]} to delete[/red], "
        f"[magenta]{counts[PlanAction.DRIFT]} drifted[/magenta], "
        f"[dim]{counts[PlanAction.NOOP]} unchanged[/dim]."
    )


def format_plan_json(plans: list[ResourcePlan]) -> str:
    """Serialize plans to machine-readable JSON (never emitting raw unmasked desired/current)."""
    payload = [
        {
            "resource_id": p.resource_id,
            "kind": p.kind,
            "action": p.action.value,
            "changes": [c.model_dump() for c in p.changes],
        }
        for p in plans
    ]
    return json.dumps(payload, indent=2)


def format_plan_markdown(plans: list[ResourcePlan]) -> str:
    """Format plans as a collapsible GitHub PR comment in Markdown."""
    counts = {action: 0 for action in PlanAction}
    for p in plans:
        counts[p.action] += 1

    lines = [
        "## `gh-iac` Execution Plan",
        "",
        "| Action | Count |",
        "| --- | ---: |",
        f"| 🟢 Create | {counts[PlanAction.CREATE]} |",
        f"| 🟡 Update | {counts[PlanAction.UPDATE]} |",
        f"| 🔴 Delete | {counts[PlanAction.DELETE]} |",
        f"| 🟣 Drift | {counts[PlanAction.DRIFT]} |",
        f"| ⚪ Unchanged | {counts[PlanAction.NOOP]} |",
        "",
    ]

    changed = [p for p in plans if p.action != PlanAction.NOOP]
    if not changed:
        lines.append("No changes required — infrastructure matches TOML configuration.")
        return "\n".join(lines) + "\n"

    lines.append(f"<details><summary>Show detailed diff ({len(changed)} resource(s))</summary>")
    lines.append("")
    lines.append("```diff")
    for p in changed:
        symbol = _ACTION_STYLES[p.action][0]
        lines.append(f"{symbol} {p.action.value} {p.resource_id}")
        for change in p.changes:
            lines.append(f"  {change.field}: {change.before!r} -> {change.after!r}")
    lines.append("```")
    lines.append("")
    lines.append("</details>")
    return "\n".join(lines) + "\n"


def _toml_key(key: str) -> str:
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else json.dumps(key)


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        pairs = ", ".join(f"{_toml_key(str(k))} = {_toml_value(v)}" for k, v in value.items())
        return "{ " + pairs + " }"
    return json.dumps(str(value))


def format_imported_toml(kind: ResourceKind, key: str, attributes: dict[str, Any]) -> str:
    """Format an imported remote resource as a clean TOML resource block."""
    safe_key = re.sub(r"[^a-zA-Z0-9_-]+", "-", key).strip("-") or "imported"
    lines = [f"[{kind}.{safe_key}]"]
    for attr_key, attr_val in attributes.items():
        if attr_val is None:
            continue
        lines.append(f"{attr_key} = {_toml_value(attr_val)}")
    return "\n".join(lines) + "\n"

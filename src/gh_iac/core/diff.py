"""Normalized structural diffing and semantic planning for gh-iac."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.core.secrets import MASKED_VALUE, SecretString
from gh_iac.core.state import sanitize_attributes

_SENSITIVE_MARKERS = ("secret", "token", "password", "private_key", "api_key")
DEFAULT_UNORDERED_LIST_FIELDS: frozenset[str] = frozenset({"topics", "bypass_actors"})


class PlanAction(StrEnum):
    """Semantic plan action for a managed resource."""

    CREATE = "CREATE"
    UPDATE = "UPDATE"
    NOOP = "NOOP"
    DRIFT = "DRIFT"
    DELETE = "DELETE"


class FieldChange(BaseModel):
    """A single attribute-level difference between current and desired state."""

    model_config = ConfigDict(extra="forbid")

    field: str
    before: Any
    after: Any
    sensitive: bool = False


class ResourcePlan(BaseModel):
    """Computed reconciliation plan for a single resource."""

    model_config = ConfigDict(extra="forbid")

    resource_id: str
    kind: ResourceKind
    action: PlanAction
    changes: list[FieldChange] = Field(default_factory=list)
    desired: dict[str, Any] = Field(default_factory=dict)
    current: dict[str, Any] | None = None


def _is_sensitive_key(key: str) -> bool:
    lower = key.lower()
    return any(marker in lower for marker in _SENSITIVE_MARKERS)


def _normalize_value(value: Any, *, unordered: bool = False) -> Any:
    if isinstance(value, SecretString):
        return value.get_secret_value()
    if isinstance(value, dict):
        return {k: _normalize_value(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        items = [_normalize_value(item) for item in value]
        if unordered:
            return sorted(items, key=lambda x: str(x))
        return items
    return value


def _safe_display(value: Any, *, sensitive: bool) -> Any:
    if sensitive or isinstance(value, SecretString):
        return MASKED_VALUE
    if isinstance(value, dict):
        return sanitize_attributes(value)
    return value


def compute_diff(
    desired: dict[str, Any],
    current: dict[str, Any] | None,
    *,
    unordered_list_fields: frozenset[str] = DEFAULT_UNORDERED_LIST_FIELDS,
    prefix: str = "",
) -> list[FieldChange]:
    """Compute normalized structural diffs for declared fields in `desired`.

    Extra server-assigned fields present only in `current` are ignored (server-default coalescing).
    """
    if current is None:
        changes: list[FieldChange] = []
        for key, value in sorted(desired.items()):
            if key == "depends_on":
                continue
            full_key = f"{prefix}{key}"
            sensitive = _is_sensitive_key(key) or isinstance(value, SecretString)
            changes.append(
                FieldChange(
                    field=full_key,
                    before=None,
                    after=_safe_display(value, sensitive=sensitive),
                    sensitive=sensitive,
                )
            )
        return changes

    changes = []
    for key, desired_val in sorted(desired.items()):
        if key == "depends_on":
            continue
        full_key = f"{prefix}{key}"
        current_val = current.get(key)
        sensitive = (
            _is_sensitive_key(key)
            or isinstance(desired_val, SecretString)
            or isinstance(current_val, SecretString)
        )

        if isinstance(desired_val, dict) and isinstance(current_val, dict):
            changes.extend(
                compute_diff(
                    desired_val,
                    current_val,
                    unordered_list_fields=unordered_list_fields,
                    prefix=f"{full_key}.",
                )
            )
            continue

        unordered = key in unordered_list_fields
        norm_desired = _normalize_value(desired_val, unordered=unordered)
        norm_current = _normalize_value(current_val, unordered=unordered)

        if norm_desired != norm_current:
            changes.append(
                FieldChange(
                    field=full_key,
                    before=_safe_display(current_val, sensitive=sensitive),
                    after=_safe_display(desired_val, sensitive=sensitive),
                    sensitive=sensitive,
                )
            )
    return changes


def plan_resource(
    spec: ResourceSpec,
    current: dict[str, Any] | None,
) -> ResourcePlan:
    """Build a `ResourcePlan` comparing a desired `ResourceSpec` against live remote state."""
    if not spec.managed:
        if current is None:
            raise ValueError(
                f"Externally managed resource '{spec.resource_id}' (managed = false) "
                "was not found on GitHub."
            )
        return ResourcePlan(
            resource_id=spec.resource_id,
            kind=spec.kind,
            action=PlanAction.NOOP,
            changes=[],
            desired=spec.attributes,
            current=current,
        )

    changes = compute_diff(spec.attributes, current)
    if current is None:
        action = PlanAction.CREATE
    elif changes:
        action = PlanAction.UPDATE
    else:
        action = PlanAction.NOOP

    return ResourcePlan(
        resource_id=spec.resource_id,
        kind=spec.kind,
        action=action,
        changes=changes,
        desired=spec.attributes,
        current=current,
    )


def plan_unmanaged(
    resource_id: str,
    kind: ResourceKind,
    current: dict[str, Any],
    *,
    prune: bool = False,
) -> ResourcePlan:
    """Plan an unmanaged resource (non-destructive `DRIFT` by default, `DELETE` if `prune=True`)."""
    return ResourcePlan(
        resource_id=resource_id,
        kind=kind,
        action=PlanAction.DELETE if prune else PlanAction.DRIFT,
        changes=[],
        desired={},
        current=current,
    )

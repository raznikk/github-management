"""Resource provider protocol and normalized remote resource model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from gh_iac.core.config import ResourceKind, ResourceSpec


@dataclass(frozen=True)
class RemoteResource:
    """Normalized representation of a live GitHub resource."""

    remote_id: str
    node_id: str | None
    attributes: dict[str, Any]


@runtime_checkable
class ResourceProvider(Protocol):
    """Structural protocol for a GitHub resource provider."""

    kind: ResourceKind

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        """Fetch live remote state for `spec`, or `None` if it does not exist."""
        ...

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        """Create the resource on GitHub and return its remote representation."""
        ...

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        """Update an existing resource on GitHub to match `spec`."""
        ...

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        """Delete an existing resource on GitHub (only invoked when `--prune` is enabled)."""
        ...

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        """Fetch an existing remote resource by natural identifier for `gh-iac import`."""
        ...

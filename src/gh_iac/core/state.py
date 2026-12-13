"""Pluggable state backend interface and Local JSON state backend."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from gh_iac.core.config import ResourceKind, StateConfig
from gh_iac.core.secrets import MASKED_VALUE, SecretString

_SENSITIVE_KEY_MARKERS = ("secret", "token", "password", "private_key", "api_key")


class StateBackendError(Exception):
    """Base error for state backend read/write failures."""


class StateLockError(StateBackendError):
    """Raised when a state lock cannot be acquired because another process holds it."""


def compute_config_hash(attributes: dict[str, Any]) -> str:
    """Return a deterministic SHA-256 hex digest for a resource's attributes."""
    canonical = json.dumps(attributes, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def sanitize_attributes(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively mask sensitive keys and `SecretString` values before writing state."""
    clean: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, SecretString) or any(
            marker in key.lower() for marker in _SENSITIVE_KEY_MARKERS
        ):
            clean[key] = MASKED_VALUE
        elif isinstance(value, dict):
            clean[key] = sanitize_attributes(value)
        elif isinstance(value, list):
            clean[key] = [
                sanitize_attributes(item)
                if isinstance(item, dict)
                else (MASKED_VALUE if isinstance(item, SecretString) else item)
                for item in value
            ]
        else:
            clean[key] = value
    return clean


class ResourceState(BaseModel):
    """Tracked state for a single managed GitHub resource."""

    model_config = ConfigDict(extra="forbid")

    resource_id: str
    kind: ResourceKind
    remote_id: str
    node_id: str | None = None
    config_hash: str
    attributes: dict[str, Any] = Field(default_factory=dict)
    updated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class StateFile(BaseModel):
    """Top-level state snapshot persisted by a `StateBackend`."""

    model_config = ConfigDict(extra="forbid")

    version: int = 1
    project: str = ""
    resources: dict[str, ResourceState] = Field(default_factory=dict)

    def sanitized(self) -> StateFile:
        """Return a copy with all resource attributes sanitized against secret leakage."""
        clean_resources = {
            rid: res.model_copy(update={"attributes": sanitize_attributes(res.attributes)})
            for rid, res in self.resources.items()
        }
        return self.model_copy(update={"resources": clean_resources})


@runtime_checkable
class StateBackend(Protocol):
    """Structural protocol for pluggable `gh-iac` state storage & distributed locking."""

    async def read(self) -> StateFile:
        """Read and return the current `StateFile` (empty `StateFile` if none exists yet)."""
        ...

    async def write(self, state: StateFile) -> None:
        """Persist `state` atomically, sanitizing sensitive fields."""
        ...

    async def lock(self, holder: str = "gh-iac") -> None:
        """Acquire an exclusive state lock or raise `StateLockError`."""
        ...

    async def unlock(self) -> None:
        """Release the state lock if held."""
        ...

    def locked(self, holder: str = "gh-iac") -> AbstractAsyncContextManager[None]:
        """Async context manager that acquires and reliably releases the state lock."""
        ...


class LocalStateBackend:
    """Local filesystem JSON state backend with atomic writes and exclusive lockfile."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.lock_path = self.path.with_suffix(f"{self.path.suffix}.lock")

    def _read_sync(self) -> StateFile:
        if not self.path.is_file():
            return StateFile()
        try:
            raw = self.path.read_text(encoding="utf-8")
            return StateFile.model_validate_json(raw)
        except Exception as exc:
            raise StateBackendError(f"Failed to read state file '{self.path}': {exc}") from exc

    def _write_sync(self, state: StateFile) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = state.sanitized().model_dump_json(indent=2) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.path.parent),
            prefix=f".{self.path.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_name, self.path)
        except Exception as exc:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise StateBackendError(f"Failed to write state file '{self.path}': {exc}") from exc

    def _lock_sync(self, holder: str) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_info = json.dumps(
            {
                "holder": holder,
                "pid": os.getpid(),
                "acquired_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        try:
            fd = os.open(
                str(self.lock_path),
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(lock_info)
        except FileExistsError as exc:
            existing = ""
            try:
                existing = self.lock_path.read_text(encoding="utf-8").strip()
            except OSError:
                pass
            raise StateLockError(
                f"State lock '{self.lock_path}' is already held: {existing or 'unknown holder'}"
            ) from exc

    def _unlock_sync(self) -> None:
        try:
            self.lock_path.unlink()
        except FileNotFoundError:
            pass

    async def read(self) -> StateFile:
        return await asyncio.to_thread(self._read_sync)

    async def write(self, state: StateFile) -> None:
        await asyncio.to_thread(self._write_sync, state)

    async def lock(self, holder: str = "gh-iac") -> None:
        await asyncio.to_thread(self._lock_sync, holder)

    async def unlock(self) -> None:
        await asyncio.to_thread(self._unlock_sync)

    @asynccontextmanager
    async def locked(self, holder: str = "gh-iac") -> AsyncIterator[None]:
        await self.lock(holder=holder)
        try:
            yield
        finally:
            await self.unlock()


def build_state_backend(
    config: StateConfig,
    *,
    root_dir: Path,
    client: Any = None,
) -> StateBackend:
    """Instantiate the configured `StateBackend` from `StateConfig`."""
    if config.backend == "local":
        state_path = Path(config.path)
        if not state_path.is_absolute():
            state_path = root_dir / state_path
        return LocalStateBackend(state_path)
    if config.backend == "github":
        from gh_iac.core.state_github import GitHubStateBackend

        if client is None:
            raise StateBackendError("GitHub state backend requires an active GitHubClient.")
        extras = config.model_extra or {}
        repo = str(extras.get("repository", ""))
        branch = str(extras.get("branch", "gh-iac-state"))
        return GitHubStateBackend(
            client=client,
            repository=repo,
            path=config.path,
            branch=branch,
        )
    if config.backend in {"s3", "gcs", "azure"}:
        from gh_iac.core.state_cloud import (
            AzureBlobStateBackend,
            GCSStateBackend,
            S3StateBackend,
        )

        extras = config.model_extra or {}
        passphrase_env = extras.get("encryption_passphrase_env")
        passphrase = os.environ.get(str(passphrase_env)) if passphrase_env else None
        if config.backend == "s3":
            return S3StateBackend(
                bucket=str(extras.get("bucket", "")),
                key=config.path,
                encryption_passphrase=passphrase,
            )
        if config.backend == "gcs":
            return GCSStateBackend(
                bucket=str(extras.get("bucket", "")),
                key=config.path,
                encryption_passphrase=passphrase,
            )
        return AzureBlobStateBackend(
            container=str(extras.get("container", "")),
            key=config.path,
            encryption_passphrase=passphrase,
        )
    raise StateBackendError(f"Unsupported state backend '{config.backend}'.")

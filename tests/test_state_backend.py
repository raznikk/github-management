"""Unit tests for the pluggable StateBackend interface and LocalStateBackend."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.config import StateConfig
from gh_iac.core.secrets import MASKED_VALUE, SecretString
from gh_iac.core.state import (
    LocalStateBackend,
    ResourceState,
    StateBackendError,
    StateFile,
    StateLockError,
    build_state_backend,
    compute_config_hash,
)


@pytest.mark.asyncio
async def test_local_state_read_write_and_sanitization(tmp_path: Path) -> None:
    backend = LocalStateBackend(tmp_path / ".gh-iac" / "state.json")

    # Reading before file exists returns empty StateFile
    initial = await backend.read()
    assert initial.resources == {}

    attrs = {
        "name": "svc-billing",
        "visibility": "private",
        "webhook_secret": "super-secret-value",
        "nested": {"api_token": "ghp_12345", "safe": "ok"},
        "raw_secret": SecretString("never-persist"),
    }
    state = StateFile(
        project="acme",
        resources={
            "repository.billing": ResourceState(
                resource_id="repository.billing",
                kind="repository",
                remote_id="acme/svc-billing",
                node_id="R_kgDOAAALuQ",
                config_hash=compute_config_hash({"name": "svc-billing", "visibility": "private"}),
                attributes=attrs,
            )
        },
    )

    await backend.write(state)
    raw_disk = backend.path.read_text(encoding="utf-8")
    assert "super-secret-value" not in raw_disk
    assert "ghp_12345" not in raw_disk
    assert "never-persist" not in raw_disk
    assert MASKED_VALUE in raw_disk

    loaded = await backend.read()
    assert loaded.project == "acme"
    res = loaded.resources["repository.billing"]
    assert res.remote_id == "acme/svc-billing"
    assert res.node_id == "R_kgDOAAALuQ"
    assert res.attributes["webhook_secret"] == MASKED_VALUE
    assert res.attributes["nested"]["api_token"] == MASKED_VALUE
    assert res.attributes["nested"]["safe"] == "ok"


@pytest.mark.asyncio
async def test_local_state_lock_contention_and_release(tmp_path: Path) -> None:
    backend = LocalStateBackend(tmp_path / "state.json")

    async with backend.locked(holder="ci-job-1"):
        assert backend.lock_path.is_file()
        with pytest.raises(StateLockError, match="ci-job-1"):
            await backend.lock(holder="ci-job-2")

    assert not backend.lock_path.exists()
    # Re-acquiring succeeds after release
    await backend.lock(holder="ci-job-2")
    await backend.unlock()
    assert not backend.lock_path.exists()


@pytest.mark.asyncio
async def test_build_state_backend_factory(tmp_path: Path) -> None:
    backend = build_state_backend(StateConfig(backend="local", path="state.json"), root_dir=tmp_path)
    assert isinstance(backend, LocalStateBackend)
    assert backend.path == tmp_path / "state.json"

    with pytest.raises(StateBackendError, match="not yet implemented"):
        build_state_backend(StateConfig(backend="s3"), root_dir=tmp_path)


def test_compute_config_hash_is_order_independent() -> None:
    h1 = compute_config_hash({"a": 1, "b": {"x": 2, "y": 3}})
    h2 = compute_config_hash({"b": {"y": 3, "x": 2}, "a": 1})
    assert h1 == h2

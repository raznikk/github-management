"""Unit tests for Phase 3.3.1: GitHub-Native State Backend."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, StateConfig, TargetConfig
from gh_iac.core.secrets import MASKED_VALUE
from gh_iac.core.state import (
    ResourceState,
    StateBackend,
    StateFile,
    StateLockError,
    build_state_backend,
    compute_config_hash,
)


@pytest.mark.asyncio
async def test_github_state_backend_read_write_lock_and_sanitization(tmp_path: Path) -> None:
    project = ProjectConfig(name="gh-state-test", target=TargetConfig(mock=True))
    state_cfg = StateConfig.model_validate(
        {
            "backend": "github",
            "repository": "acme/iac-state",
            "branch": "gh-iac-state",
            "path": "prod/state.json",
        }
    )

    async with GitHubClient.from_project(project) as client:
        backend = build_state_backend(state_cfg, root_dir=tmp_path, client=client)
        assert isinstance(backend, StateBackend)

        # Empty initial read
        initial = await backend.read()
        assert initial.resources == {}

        # Lock contention & release
        async with backend.locked(holder="gh-actions-run-42"):
            with pytest.raises(StateLockError, match="gh-actions-run-42"):
                await backend.lock(holder="other-run")

            state = StateFile(
                project="acme-prod",
                resources={
                    "repository.billing": ResourceState(
                        resource_id="repository.billing",
                        kind="repository",
                        remote_id="acme/svc-billing",
                        node_id="R_1",
                        config_hash=compute_config_hash({"name": "svc-billing"}),
                        attributes={"name": "svc-billing", "webhook_secret": "top-secret"},
                    )
                },
            )
            await backend.write(state)

        # Lock released cleanly; second lock succeeds
        await backend.lock(holder="next-run")
        await backend.unlock()

        # Verify persisted & sanitized state
        loaded = await backend.read()
        assert loaded.project == "acme-prod"
        assert loaded.resources["repository.billing"].attributes["webhook_secret"] == MASKED_VALUE

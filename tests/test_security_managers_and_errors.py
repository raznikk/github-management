"""Tests for Security Manager Teams, Enterprise Custom Roles, and CLI/Provider error paths."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from gh_iac.cli.main import app
from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ProjectConfig, ResourceSpec, TargetConfig
from gh_iac.core.state import LocalStateBackend, StateBackendError
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.registry import build_provider_registry

runner = CliRunner()


@pytest.mark.asyncio
async def test_security_manager_team_and_enterprise_custom_role_lifecycle() -> None:
    project = ProjectConfig(name="sec-mgr-test", target=TargetConfig(mock=True))
    async with GitHubClient.from_project(project) as client:
        registry = build_provider_registry(client)
        sm_p = registry["security_manager_team"]
        ecr_p = registry["enterprise_custom_role"]
        assert isinstance(sm_p, ResourceProvider)
        assert isinstance(ecr_p, ResourceProvider)

        # Org Security Manager Team
        sm_spec = ResourceSpec(
            kind="security_manager_team",
            key="sec-team",
            attributes={"org": "acme", "team_slug": "security"},
            source_file=Path("sec.toml"),
        )
        assert await sm_p.read(sm_spec) is None
        sm_created = await sm_p.create(sm_spec)
        assert sm_created.remote_id == "acme/security"
        assert await sm_p.import_resource("acme/security") is not None
        await sm_p.delete(sm_spec, sm_created)
        assert await sm_p.read(sm_spec) is None

        # Enterprise Custom Role
        ecr_spec = ResourceSpec(
            kind="enterprise_custom_role",
            key="ent-sec-auditor",
            attributes={
                "enterprise": "acme-corp",
                "name": "ent-sec-auditor",
                "base_role": "read",
                "permissions": ["read_audit_logs"],
            },
            source_file=Path("ent_roles.toml"),
        )
        assert await ecr_p.read(ecr_spec) is None
        ecr_created = await ecr_p.create(ecr_spec)
        assert ecr_created.remote_id.startswith("acme-corp#")
        ecr_updated = await ecr_p.update(
            ecr_spec.model_copy(
                update={"attributes": {**ecr_spec.attributes, "base_role": "triage"}}
            ),
            ecr_created,
        )
        assert ecr_updated.attributes["base_role"] == "triage"
        await ecr_p.delete(ecr_spec, ecr_updated)
        assert await ecr_p.read(ecr_spec) is None


def test_cli_dry_run_drift_exit_2_prune_and_error_paths(tmp_path: Path) -> None:
    (tmp_path / "gh-iac.toml").write_text(
        'name = "err-test"\n\n[target]\nmock = true\n', encoding="utf-8"
    )
    (tmp_path / "repos.toml").write_text(
        '[repository.temp]\norg = "acme"\nname = "svc-temp"\nvisibility = "private"\n',
        encoding="utf-8",
    )

    # dry-run does not create state
    res_dry = runner.invoke(app, ["apply", "--config", str(tmp_path), "--mock", "--dry-run"])
    assert res_dry.exit_code == 0
    assert "dry-run" in res_dry.output
    assert not (tmp_path / ".gh-iac" / "state.json").exists()

    # drift before apply exits 2 (both human and --json)
    res_drift = runner.invoke(app, ["drift", "--config", str(tmp_path), "--mock"])
    assert res_drift.exit_code == 2
    res_drift_json = runner.invoke(app, ["drift", "--config", str(tmp_path), "--mock", "--json"])
    assert res_drift_json.exit_code == 2
    assert json.loads(res_drift_json.output)[0]["action"] == "CREATE"

    # apply then remove from TOML -> apply --prune deletes it
    assert runner.invoke(app, ["apply", "--config", str(tmp_path), "--mock"]).exit_code == 0
    (tmp_path / "repos.toml").write_text("", encoding="utf-8")
    res_prune = runner.invoke(app, ["apply", "--config", str(tmp_path), "--mock", "--prune"])
    assert res_prune.exit_code == 0

    # import unsupported kind & 404
    assert runner.invoke(app, ["import", "bogus", "x", "--config", str(tmp_path), "--mock"]).exit_code == 1
    assert (
        runner.invoke(
            app, ["import", "repository", "acme/does-not-exist", "--config", str(tmp_path), "--mock"]
        ).exit_code
        == 1
    )

    # plan on unknown depends_on exits 1 cleanly (no traceback)
    (tmp_path / "repos.toml").write_text(
        '[repository.bad]\norg = "acme"\nname = "bad"\ndepends_on = ["organization.missing"]\n',
        encoding="utf-8",
    )
    res_bad_plan = runner.invoke(app, ["plan", "--config", str(tmp_path), "--mock"])
    assert res_bad_plan.exit_code == 1
    assert "Plan failed" in res_bad_plan.output


@pytest.mark.asyncio
async def test_corrupt_local_state_raises_backend_error(tmp_path: Path) -> None:
    state_file = tmp_path / "state.json"
    state_file.write_text("{not valid json", encoding="utf-8")
    backend = LocalStateBackend(state_file)
    with pytest.raises(StateBackendError, match="Failed to read state file"):
        await backend.read()

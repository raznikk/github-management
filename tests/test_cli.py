"""End-to-end CLI tests for `gh-iac` using Typer CliRunner and `--mock` sandbox."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from typer.testing import CliRunner

from gh_iac.cli.main import app

runner = CliRunner()


def _create_sample_workspace(tmp_path: Path) -> Path:
    (tmp_path / "gh-iac.toml").write_text(
        'name = "acme-sandbox"\nconcurrency = 4\n\n[target]\nmock = true\n',
        encoding="utf-8",
    )
    (tmp_path / "org.toml").write_text(
        '[organization.acme]\nlogin = "acme"\ndescription = "Acme Managed Org"\n',
        encoding="utf-8",
    )
    (tmp_path / "repos.toml").write_text(
        """
[repository.payments]
org = "acme"
name = "svc-payments"
visibility = "private"
delete_branch_on_merge = true
topics = ["payments", "tier-1"]

[ruleset.protect-payments]
repository = "acme/svc-payments"
name = "protect-main"
target = "branch"
enforcement = "active"
""",
        encoding="utf-8",
    )
    return tmp_path


def test_cli_validate_plan_apply_drift_lifecycle(tmp_path: Path) -> None:
    ws = _create_sample_workspace(tmp_path)

    # 1. validate
    res_val = runner.invoke(app, ["validate", "--config", str(ws)])
    assert res_val.exit_code == 0, res_val.output
    assert "Valid workspace 'acme-sandbox'" in res_val.output

    # 2. plan --json
    res_plan = runner.invoke(app, ["plan", "--config", str(ws), "--mock", "--json"])
    assert res_plan.exit_code == 0, res_plan.output
    planned = {item["resource_id"]: item["action"] for item in json.loads(res_plan.output)}
    assert planned["organization.acme"] == "UPDATE"
    assert planned["repository.payments"] == "CREATE"
    assert planned["ruleset.protect-payments"] == "CREATE"

    # 3. apply --mock
    res_apply = runner.invoke(app, ["apply", "--config", str(ws), "--mock"])
    assert res_apply.exit_code == 0, res_apply.output
    assert "Apply complete." in res_apply.output
    assert (ws / ".gh-iac" / "state.json").is_file()

    # 4. drift --mock (should report zero drift immediately after apply!)
    res_drift = runner.invoke(app, ["drift", "--config", str(ws), "--mock"])
    assert res_drift.exit_code == 0, res_drift.output
    assert "No drift detected." in res_drift.output


def test_cli_import_outputs_valid_toml(tmp_path: Path) -> None:
    ws = _create_sample_workspace(tmp_path)

    res = runner.invoke(
        app,
        ["import", "repository", "acme/svc-billing", "--config", str(ws), "--mock"],
    )
    assert res.exit_code == 0, res.output
    parsed = tomllib.loads(res.output)
    assert "repository" in parsed
    assert parsed["repository"]["svc-billing"]["name"] == "svc-billing"
    assert parsed["repository"]["svc-billing"]["visibility"] == "private"

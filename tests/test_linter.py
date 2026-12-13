"""Unit and CLI tests for the pre-flight linter and examples/acme-enterprise workspace."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from gh_iac.cli.main import app
from gh_iac.core.linter import LintSeverity, lint_workspace
from gh_iac.core.loader import load_workspace

runner = CliRunner()
EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples" / "acme-enterprise"


def test_examples_acme_enterprise_passes_validate_lint_and_mock_plan() -> None:
    res_val = runner.invoke(app, ["validate", "--config", str(EXAMPLES_DIR), "--env", "prod"])
    assert res_val.exit_code == 0, res_val.output

    res_lint = runner.invoke(app, ["lint", "--config", str(EXAMPLES_DIR), "--strict"])
    assert res_lint.exit_code == 0, res_lint.output
    assert "0 findings" in res_lint.output

    res_plan = runner.invoke(
        app, ["plan", "--config", str(EXAMPLES_DIR), "--env", "prod", "--mock", "--json"]
    )
    assert res_plan.exit_code == 0, res_plan.output
    plans = json.loads(res_plan.output)
    assert len(plans) >= 20


def test_linter_flags_nam001_gov001_gov002_sec001(tmp_path: Path) -> None:
    (tmp_path / "gh-iac.toml").write_text('name = "lint-test"\n', encoding="utf-8")
    (tmp_path / "org.toml").write_text(
        '[organization.bad]\nlogin = "bad"\ntwo_factor_requirement_enabled = false\n',
        encoding="utf-8",
    )
    (tmp_path / "repos.toml").write_text(
        '[repository.bad-name]\norg = "bad"\nname = "invalid repo!"\nvisibility = "public"\n',
        encoding="utf-8",
    )

    ws = load_workspace(tmp_path)
    findings = {f.code: f for f in lint_workspace(ws)}
    assert findings["NAM001"].severity == LintSeverity.ERROR
    assert findings["GOV001"].severity == LintSeverity.WARNING
    assert findings["GOV002"].severity == LintSeverity.WARNING
    assert findings["SEC001"].severity == LintSeverity.WARNING

    res = runner.invoke(app, ["lint", "--config", str(tmp_path), "--json"])
    assert res.exit_code == 1
    codes = {item["code"] for item in json.loads(res.output)}
    assert {"NAM001", "GOV001", "GOV002", "SEC001"} <= codes

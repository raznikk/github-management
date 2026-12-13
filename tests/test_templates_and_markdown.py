"""Unit and CLI tests for Phase 6: Reusable TOML Templates & PR Markdown Plan."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from gh_iac.cli.main import app
from gh_iac.core.loader import ConfigLoadError, load_workspace

runner = CliRunner()


def test_toml_templates_single_and_multi_inheritance(tmp_path: Path) -> None:
    (tmp_path / "gh-iac.toml").write_text('name = "tpl-test"\n', encoding="utf-8")
    (tmp_path / "templates.toml").write_text(
        """
[template.private_repo]
org = "acme"
visibility = "private"
delete_branch_on_merge = true
allow_merge_commit = false

[template.tier1]
topics = ["tier-1", "managed"]
""",
        encoding="utf-8",
    )
    (tmp_path / "repos.toml").write_text(
        """
[repository.svc-orders]
extends = ["private_repo", "tier1"]
name = "svc-orders"
description = "Orders service"
allow_merge_commit = true
""",
        encoding="utf-8",
    )

    ws = load_workspace(tmp_path)
    assert len(ws.resources) == 1
    attrs = ws.resources[0].attributes
    assert "extends" not in attrs
    assert attrs["org"] == "acme"
    assert attrs["visibility"] == "private"
    assert attrs["delete_branch_on_merge"] is True
    assert attrs["allow_merge_commit"] is True  # resource overrides template
    assert attrs["topics"] == ["tier-1", "managed"]


def test_unknown_template_raises_config_load_error(tmp_path: Path) -> None:
    (tmp_path / "gh-iac.toml").write_text('name = "tpl-err"\n', encoding="utf-8")
    (tmp_path / "repos.toml").write_text(
        '[repository.x]\nextends = "does_not_exist"\nname = "x"\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigLoadError, match="unknown template 'does_not_exist'"):
        load_workspace(tmp_path)


def test_cli_plan_markdown_output(tmp_path: Path) -> None:
    (tmp_path / "gh-iac.toml").write_text(
        'name = "md-test"\n\n[target]\nmock = true\n', encoding="utf-8"
    )
    (tmp_path / "repos.toml").write_text(
        '[repository.new-svc]\norg = "acme"\nname = "svc-new"\nvisibility = "private"\n',
        encoding="utf-8",
    )

    res = runner.invoke(app, ["plan", "--config", str(tmp_path), "--mock", "--markdown"])
    assert res.exit_code == 0, res.output
    assert "## `gh-iac` Execution Plan" in res.output
    assert "| 🟢 Create | 1 |" in res.output
    assert "<details><summary>Show detailed diff (1 resource(s))</summary>" in res.output
    assert "+ CREATE repository.new-svc" in res.output

"""Unit tests for gh-iac project config and multi-file TOML resource loader."""

from __future__ import annotations

from pathlib import Path

import pytest

from gh_iac.core.config import AuthConfig, ProjectConfig
from gh_iac.core.loader import (
    ConfigLoadError,
    DuplicateResourceError,
    load_project_config,
    load_workspace,
)


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_load_single_file_workspace(tmp_path: Path) -> None:
    _write(
        tmp_path / "gh-iac.toml",
        """
name = "acme-dev"
concurrency = 5

[target]
api_url = "https://api.github.com"
mock = true

[auth]
method = "pat"
token_env = "GH_PAT"

[state]
backend = "local"
path = ".gh-iac/dev.json"
""",
    )
    _write(
        tmp_path / "repos.toml",
        """
[repository.billing]
org = "acme"
name = "svc-billing"
visibility = "private"
""",
    )

    ws = load_workspace(tmp_path)
    assert ws.project.name == "acme-dev"
    assert ws.project.concurrency == 5
    assert ws.project.target.mock is True
    assert ws.project.auth.token_env == "GH_PAT"
    assert ws.project.state.path == ".gh-iac/dev.json"
    assert len(ws.resources) == 1
    assert ws.resources[0].resource_id == "repository.billing"
    assert ws.resources[0].attributes["visibility"] == "private"


def test_load_multi_file_recursive_workspace(tmp_path: Path) -> None:
    _write(tmp_path / "gh-iac.toml", 'name = "acme"\n')
    _write(
        tmp_path / "orgs" / "acme.toml",
        """
[organization.acme]
name = "acme"
require_2fa = true
""",
    )
    _write(
        tmp_path / "teams" / "platform.toml",
        """
[team.platform]
org = "acme"
name = "platform"
""",
    )
    _write(
        tmp_path / "repos" / "billing.toml",
        """
[repository.billing]
org = "acme"
name = "svc-billing"

[ruleset.protect-main]
repository = "acme/svc-billing"
required_approvals = 2
""",
    )

    ws = load_workspace(tmp_path)
    ids = {r.resource_id for r in ws.resources}
    assert ids == {
        "organization.acme",
        "team.platform",
        "repository.billing",
        "ruleset.protect-main",
    }


def test_env_overlay_merges_and_adds_resources(tmp_path: Path) -> None:
    _write(tmp_path / "gh-iac.toml", 'name = "acme"\n')
    _write(
        tmp_path / "repos.toml",
        """
[repository.billing]
org = "acme"
name = "svc-billing"
visibility = "private"

[repository.billing.settings]
delete_branch_on_merge = true
allow_squash_merge = true
""",
    )
    _write(
        tmp_path / "overlays" / "prod" / "repos.toml",
        """
[repository.billing]
visibility = "internal"

[repository.billing.settings]
allow_squash_merge = false

[team.prod-admins]
org = "acme"
name = "prod-admins"
""",
    )

    # Without env, overlay is ignored
    base_ws = load_workspace(tmp_path)
    assert len(base_ws.resources) == 1
    assert base_ws.resources[0].attributes["visibility"] == "private"

    # With env="prod", overlay merges nested dicts and adds new resources
    prod_ws = load_workspace(tmp_path, env="prod")
    by_id = {r.resource_id: r for r in prod_ws.resources}
    assert set(by_id.keys()) == {"repository.billing", "team.prod-admins"}
    billing = by_id["repository.billing"].attributes
    assert billing["visibility"] == "internal"
    assert billing["settings"]["delete_branch_on_merge"] is True
    assert billing["settings"]["allow_squash_merge"] is False


def test_duplicate_resource_raises_clear_error(tmp_path: Path) -> None:
    _write(tmp_path / "gh-iac.toml", 'name = "acme"\n')
    first = _write(
        tmp_path / "a.toml",
        '[repository.billing]\nname = "svc-billing"\n',
    )
    second = _write(
        tmp_path / "b.toml",
        '[repository.billing]\nname = "svc-billing-dup"\n',
    )

    with pytest.raises(DuplicateResourceError) as exc_info:
        load_workspace(tmp_path)

    assert exc_info.value.resource_id == "repository.billing"
    assert exc_info.value.first_path == first.resolve()
    assert exc_info.value.second_path == second.resolve()


def test_invalid_toml_syntax_raises_config_load_error(tmp_path: Path) -> None:
    _write(tmp_path / "gh-iac.toml", 'name = "acme"\n')
    bad = _write(tmp_path / "broken.toml", "[repository.bad\nname = 123\n")

    with pytest.raises(ConfigLoadError) as exc_info:
        load_workspace(tmp_path)

    assert exc_info.value.path == bad.resolve()
    assert "Invalid TOML syntax" in str(exc_info.value)


def test_unknown_resource_kind_raises_config_load_error(tmp_path: Path) -> None:
    _write(tmp_path / "gh-iac.toml", 'name = "acme"\n')
    bad = _write(tmp_path / "unknown.toml", '[widget.foo]\nname = "bar"\n')

    with pytest.raises(ConfigLoadError) as exc_info:
        load_workspace(tmp_path)

    assert exc_info.value.path == bad.resolve()
    assert "Unknown top-level resource kind" in str(exc_info.value)


def test_missing_project_config_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigLoadError, match="Missing required project config"):
        load_project_config(tmp_path)


def test_missing_overlay_dir_raises(tmp_path: Path) -> None:
    _write(tmp_path / "gh-iac.toml", 'name = "acme"\n')
    with pytest.raises(ConfigLoadError, match="Overlay directory for env 'staging'"):
        load_workspace(tmp_path, env="staging")


@pytest.mark.parametrize("bad_env", ["", "..", "../other", "/tmp/evil", "a/b"])
def test_invalid_env_name_rejected(tmp_path: Path, bad_env: str) -> None:
    _write(tmp_path / "gh-iac.toml", 'name = "acme"\n')
    with pytest.raises(ConfigLoadError, match="Invalid environment name"):
        load_workspace(tmp_path, env=bad_env)


def test_duplicate_resource_within_overlay_raises(tmp_path: Path) -> None:
    _write(tmp_path / "gh-iac.toml", 'name = "acme"\n')
    _write(tmp_path / "overlays" / "prod" / "a.toml", '[team.ops]\nname = "ops"\n')
    _write(tmp_path / "overlays" / "prod" / "b.toml", '[team.ops]\nname = "ops-2"\n')

    with pytest.raises(DuplicateResourceError) as exc_info:
        load_workspace(tmp_path, env="prod")
    assert exc_info.value.resource_id == "team.ops"


def test_github_app_auth_validation() -> None:
    with pytest.raises(ValueError, match="app_id"):
        AuthConfig(method="github_app")

    with pytest.raises(ValueError, match="private_key_path"):
        AuthConfig(method="github_app", app_id=123, installation_id=456)

    valid = AuthConfig(
        method="github_app",
        app_id=123,
        installation_id=456,
        private_key_env="GH_APP_PEM",
    )
    assert valid.method == "github_app"
    assert ProjectConfig(name="ok", auth=valid).auth.app_id == 123

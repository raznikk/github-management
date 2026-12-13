"""Project and resource configuration schemas for gh-iac."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ResourceKind = Literal[
    "enterprise_policy",
    "enterprise_actions_policy",
    "enterprise_app_installation",
    "enterprise_runner_group",
    "enterprise_ip_allow_list",
    "enterprise_organization",
    "enterprise_audit_stream",
    "enterprise_custom_role",
    "copilot_enterprise_policy",
    "emu_scim_user",
    "emu_external_group",
    "emu_team_mapping",
    "organization",
    "organization_actions_policy",
    "organization_app_installation",
    "organization_runner_group",
    "organization_member",
    "organization_package",
    "organization_ruleset",
    "organization_secret",
    "dependabot_org_secret",
    "organization_variable",
    "organization_webhook",
    "custom_organization_role",
    "custom_repository_role",
    "security_analysis",
    "security_manager_team",
    "codespaces_policy",
    "team",
    "repository",
    "repository_actions_policy",
    "repository_autolink",
    "repository_collaborator",
    "repository_deploy_key",
    "repository_environment",
    "repository_pages",
    "repository_secret",
    "dependabot_repo_secret",
    "dependabot_settings",
    "repository_variable",
    "repository_webhook",
    "ruleset",
]
SUPPORTED_KINDS: tuple[ResourceKind, ...] = (
    "enterprise_policy",
    "enterprise_actions_policy",
    "enterprise_app_installation",
    "enterprise_runner_group",
    "enterprise_ip_allow_list",
    "enterprise_organization",
    "enterprise_audit_stream",
    "enterprise_custom_role",
    "copilot_enterprise_policy",
    "emu_scim_user",
    "emu_external_group",
    "emu_team_mapping",
    "organization",
    "organization_actions_policy",
    "organization_app_installation",
    "organization_runner_group",
    "organization_member",
    "organization_package",
    "organization_ruleset",
    "organization_secret",
    "dependabot_org_secret",
    "organization_variable",
    "organization_webhook",
    "custom_organization_role",
    "custom_repository_role",
    "security_analysis",
    "security_manager_team",
    "codespaces_policy",
    "team",
    "repository",
    "repository_actions_policy",
    "repository_autolink",
    "repository_collaborator",
    "repository_deploy_key",
    "repository_environment",
    "repository_pages",
    "repository_secret",
    "dependabot_repo_secret",
    "dependabot_settings",
    "repository_variable",
    "repository_webhook",
    "ruleset",
)


class TargetConfig(BaseModel):
    """GitHub API target configuration (GHEC, GHES, or local mock)."""

    model_config = ConfigDict(extra="forbid")

    api_url: str = Field(
        default="https://api.github.com",
        description="Base REST API URL (e.g. https://api.github.com or GHES /api/v3).",
    )
    ca_bundle: str | None = Field(
        default=None,
        description="Optional path to custom CA bundle for air-gapped GHES instances.",
    )
    proxy: str | None = Field(
        default=None,
        description="Optional HTTP/HTTPS proxy URL for air-gapped GHES instances.",
    )
    mock: bool = Field(
        default=False,
        description="Use the built-in stateful local mock GitHub API transport.",
    )


class AuthConfig(BaseModel):
    """Authentication configuration (PAT or GitHub App)."""

    model_config = ConfigDict(extra="forbid")

    method: Literal["pat", "github_app"] = Field(
        default="pat",
        description="Authentication method: personal access token or GitHub App.",
    )
    token_env: str = Field(
        default="GITHUB_TOKEN",
        description="Environment variable holding the PAT when method='pat'.",
    )
    app_id: int | None = Field(
        default=None,
        description="GitHub App ID when method='github_app'.",
    )
    installation_id: int | None = Field(
        default=None,
        description="GitHub App Installation ID when method='github_app'.",
    )
    private_key_path: str | None = Field(
        default=None,
        description="Path to RSA PEM private key file for GitHub App auth.",
    )
    private_key_env: str | None = Field(
        default=None,
        description="Environment variable containing the RSA PEM private key.",
    )

    @model_validator(mode="after")
    def _validate_github_app_fields(self) -> AuthConfig:
        if self.method == "github_app":
            if self.app_id is None or self.installation_id is None:
                raise ValueError(
                    "github_app auth requires both 'app_id' and 'installation_id'."
                )
            if not self.private_key_path and not self.private_key_env:
                raise ValueError(
                    "github_app auth requires either 'private_key_path' or 'private_key_env'."
                )
        return self


class StateConfig(BaseModel):
    """Pluggable state backend configuration."""

    model_config = ConfigDict(extra="allow")

    backend: Literal["local", "github", "s3", "gcs", "azure"] = Field(
        default="local",
        description="State backend driver.",
    )
    path: str = Field(
        default=".gh-iac/state.json",
        description="Local state file path (for backend='local') or key/prefix.",
    )


class ProjectConfig(BaseModel):
    """Root `gh-iac.toml` project configuration."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, description="Logical project/stack name.")
    target: TargetConfig = Field(default_factory=TargetConfig)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    state: StateConfig = Field(default_factory=StateConfig)
    concurrency: int = Field(
        default=10,
        ge=1,
        le=100,
        description="Maximum concurrent API operations (use 1 for sequential execution).",
    )


class ResourceSpec(BaseModel):
    """A single declarative resource parsed from a TOML manifest file."""

    model_config = ConfigDict(extra="forbid")

    kind: ResourceKind
    key: str = Field(min_length=1, description="Logical resource key within its kind.")
    managed: bool = Field(
        default=True,
        description="Set false for externally managed resources (e.g. Okta-synced teams/groups).",
    )
    attributes: dict[str, Any] = Field(default_factory=dict)
    source_file: Path

    @property
    def resource_id(self) -> str:
        """Canonical logical resource identifier (`<kind>.<key>`)."""
        return f"{self.kind}.{self.key}"


class LoadedWorkspace(BaseModel):
    """Complete validated workspace loaded from a project directory."""

    model_config = ConfigDict(extra="forbid")

    root_dir: Path
    env: str | None = None
    project: ProjectConfig
    resources: list[ResourceSpec] = Field(default_factory=list)

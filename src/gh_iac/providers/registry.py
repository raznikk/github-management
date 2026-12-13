"""Provider registry mapping resource kinds to provider implementations."""

from __future__ import annotations

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind
from gh_iac.providers.actions import (
    EnterpriseActionsPolicyProvider,
    EnterpriseRunnerGroupProvider,
    OrganizationActionsPolicyProvider,
    OrganizationRunnerGroupProvider,
    RepositoryActionsPolicyProvider,
    RepositoryVariableProvider,
)
from gh_iac.providers.apps import (
    EnterpriseAppInstallationProvider,
    OrganizationAppInstallationProvider,
)
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.dependabot import (
    DependabotOrgSecretProvider,
    DependabotRepoSecretProvider,
    DependabotSettingsProvider,
)
from gh_iac.providers.enterprise import (
    EMUExternalGroupProvider,
    EMUSCIMUserProvider,
    EMUTeamMappingProvider,
    EnterpriseAuditStreamProvider,
    EnterpriseIPAllowListProvider,
    EnterpriseOrganizationProvider,
    EnterprisePolicyProvider,
)
from gh_iac.providers.governance import (
    CustomOrganizationRoleProvider,
    CustomRepositoryRoleProvider,
    EnterpriseCustomRoleProvider,
    OrganizationSecretProvider,
    RepositorySecretProvider,
    SecurityAnalysisProvider,
    SecurityManagerTeamProvider,
)
from gh_iac.providers.organization import (
    OrganizationMemberProvider,
    OrganizationProvider,
    OrganizationRulesetProvider,
    OrganizationVariableProvider,
    OrganizationWebhookProvider,
    TeamProvider,
)
from gh_iac.providers.platform import (
    CodespacesPolicyProvider,
    CopilotEnterprisePolicyProvider,
    OrganizationPackageProvider,
)
from gh_iac.providers.repository import (
    RepositoryAutolinkProvider,
    RepositoryCollaboratorProvider,
    RepositoryDeployKeyProvider,
    RepositoryEnvironmentProvider,
    RepositoryPagesProvider,
    RepositoryProvider,
    RepositoryRulesetProvider,
    RepositoryWebhookProvider,
)


def build_provider_registry(client: GitHubClient) -> dict[ResourceKind, ResourceProvider]:
    """Instantiate all registered resource providers bound to `client`."""
    return {
        "enterprise_policy": EnterprisePolicyProvider(client),
        "enterprise_actions_policy": EnterpriseActionsPolicyProvider(client),
        "enterprise_app_installation": EnterpriseAppInstallationProvider(client),
        "enterprise_runner_group": EnterpriseRunnerGroupProvider(client),
        "enterprise_ip_allow_list": EnterpriseIPAllowListProvider(client),
        "enterprise_organization": EnterpriseOrganizationProvider(client),
        "enterprise_audit_stream": EnterpriseAuditStreamProvider(client),
        "enterprise_custom_role": EnterpriseCustomRoleProvider(client),
        "copilot_enterprise_policy": CopilotEnterprisePolicyProvider(client),
        "emu_scim_user": EMUSCIMUserProvider(client),
        "emu_external_group": EMUExternalGroupProvider(client),
        "emu_team_mapping": EMUTeamMappingProvider(client),
        "organization": OrganizationProvider(client),
        "organization_actions_policy": OrganizationActionsPolicyProvider(client),
        "organization_app_installation": OrganizationAppInstallationProvider(client),
        "organization_runner_group": OrganizationRunnerGroupProvider(client),
        "organization_member": OrganizationMemberProvider(client),
        "organization_package": OrganizationPackageProvider(client),
        "organization_ruleset": OrganizationRulesetProvider(client),
        "organization_secret": OrganizationSecretProvider(client),
        "dependabot_org_secret": DependabotOrgSecretProvider(client),
        "organization_variable": OrganizationVariableProvider(client),
        "organization_webhook": OrganizationWebhookProvider(client),
        "custom_organization_role": CustomOrganizationRoleProvider(client),
        "custom_repository_role": CustomRepositoryRoleProvider(client),
        "security_analysis": SecurityAnalysisProvider(client),
        "security_manager_team": SecurityManagerTeamProvider(client),
        "codespaces_policy": CodespacesPolicyProvider(client),
        "team": TeamProvider(client),
        "repository": RepositoryProvider(client),
        "repository_actions_policy": RepositoryActionsPolicyProvider(client),
        "repository_autolink": RepositoryAutolinkProvider(client),
        "repository_collaborator": RepositoryCollaboratorProvider(client),
        "repository_deploy_key": RepositoryDeployKeyProvider(client),
        "repository_environment": RepositoryEnvironmentProvider(client),
        "repository_pages": RepositoryPagesProvider(client),
        "repository_secret": RepositorySecretProvider(client),
        "dependabot_repo_secret": DependabotRepoSecretProvider(client),
        "dependabot_settings": DependabotSettingsProvider(client),
        "repository_variable": RepositoryVariableProvider(client),
        "repository_webhook": RepositoryWebhookProvider(client),
        "ruleset": RepositoryRulesetProvider(client),
    }

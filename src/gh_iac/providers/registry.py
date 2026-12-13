"""Provider registry mapping resource kinds to provider implementations."""

from __future__ import annotations

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.enterprise import (
    EnterpriseIPAllowListProvider,
    EnterpriseOrganizationProvider,
    EnterprisePolicyProvider,
)
from gh_iac.providers.organization import OrganizationProvider, TeamProvider
from gh_iac.providers.repository import RepositoryProvider, RepositoryRulesetProvider


def build_provider_registry(client: GitHubClient) -> dict[ResourceKind, ResourceProvider]:
    """Instantiate all registered resource providers bound to `client`."""
    return {
        "enterprise_policy": EnterprisePolicyProvider(client),
        "enterprise_ip_allow_list": EnterpriseIPAllowListProvider(client),
        "enterprise_organization": EnterpriseOrganizationProvider(client),
        "organization": OrganizationProvider(client),
        "team": TeamProvider(client),
        "repository": RepositoryProvider(client),
        "ruleset": RepositoryRulesetProvider(client),
    }

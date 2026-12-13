"""Provider registry mapping resource kinds to provider implementations."""

from __future__ import annotations

from gh_iac.core.client import GitHubClient
from gh_iac.core.config import ResourceKind
from gh_iac.providers.base import ResourceProvider
from gh_iac.providers.organization import OrganizationProvider, TeamProvider
from gh_iac.providers.repository import RepositoryProvider, RepositoryRulesetProvider


def build_provider_registry(client: GitHubClient) -> dict[ResourceKind, ResourceProvider]:
    """Instantiate all MVP resource providers bound to `client`."""
    return {
        "organization": OrganizationProvider(client),
        "team": TeamProvider(client),
        "repository": RepositoryProvider(client),
        "ruleset": RepositoryRulesetProvider(client),
    }

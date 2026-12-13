"""Realistic GitHub REST & GraphQL seed fixtures for `--mock` sandbox and tests."""

from __future__ import annotations

import copy
from typing import Any

_DEFAULT_SEED: dict[str, Any] = {
    "enterprises": {
        "acme-corp": {
            "id": 9001,
            "node_id": "E_kgDOAAAjKQ",
            "slug": "acme-corp",
            "name": "Acme Corporation Enterprise",
            "default_repository_permission_setting": "READ",
            "two_factor_required_setting": "ENABLED",
            "members_can_create_repositories_setting": "PRIVATE",
            "ip_allow_list_enabled_setting": "ENABLED",
            "ip_allow_list_entries": [
                {
                    "id": "IALE_mock_1",
                    "allowListValue": "203.0.113.0/24",
                    "name": "Corporate VPN",
                    "isActive": True,
                }
            ],
            "audit_streams": [
                {
                    "id": 7001,
                    "stream_type": "Amazon S3",
                    "enabled": True,
                    "vendor_specific": {
                        "bucket": "acme-github-audit-logs",
                        "region": "us-east-1",
                        "authentication_type": "oidc",
                    },
                }
            ],
            "scim_users": {
                "scim-user-1": {
                    "id": "scim-user-1",
                    "userName": "alice_acme",
                    "displayName": "Alice Engineer",
                    "active": True,
                    "emails": [{"value": "alice@acme.example", "primary": True}],
                }
            },
            "scim_groups": {
                "scim-grp-1": {
                    "id": "scim-grp-1",
                    "displayName": "idp-platform-eng",
                    "members": [{"value": "scim-user-1"}],
                }
            },
        }
    },
    "team_external_groups": {
        "acme/platform": {"group_id": "scim-grp-1", "group_name": "idp-platform-eng"}
    },
    "org_packages": {
        "acme": [
            {
                "id": "PKG_mock_1",
                "name": "svc-billing",
                "packageType": "CONTAINER",
                "visibility": "private",
            }
        ]
    },
    "organizations": {
        "acme": {
            "id": 1001,
            "node_id": "O_kgDOAAAD6Q",
            "login": "acme",
            "name": "Acme Corporation",
            "description": "Acme Engineering Organization",
            "email": "github-admins@acme.example",
            "two_factor_requirement_enabled": True,
            "default_repository_permission": "read",
            "members_can_create_repositories": False,
            "members_can_create_public_repositories": False,
            "members_can_create_private_repositories": True,
        }
    },
    "teams": {
        "acme/platform": {
            "id": 2001,
            "node_id": "T_kwDOAAAH0Q",
            "org": "acme",
            "slug": "platform",
            "name": "Platform Engineering",
            "description": "Core infrastructure and platform team",
            "privacy": "closed",
            "permission": "push",
            "parent": None,
            "repos": {"acme/svc-billing": "maintain"},
        },
        "acme/security": {
            "id": 2002,
            "node_id": "T_kwDOAAAH0g",
            "org": "acme",
            "slug": "security",
            "name": "Security Engineering",
            "description": "Application and cloud security",
            "privacy": "closed",
            "permission": "pull",
            "parent": None,
            "repos": {"acme/svc-billing": "admin"},
        },
    },
    "repositories": {
        "acme/svc-billing": {
            "id": 3001,
            "node_id": "R_kgDOAAALuQ",
            "org": "acme",
            "name": "svc-billing",
            "full_name": "acme/svc-billing",
            "description": "Billing microservice",
            "private": True,
            "visibility": "private",
            "default_branch": "main",
            "delete_branch_on_merge": True,
            "allow_squash_merge": True,
            "allow_merge_commit": False,
            "allow_rebase_merge": True,
            "has_issues": True,
            "has_wiki": False,
            "archived": False,
            "topics": ["billing", "tier-1"],
        },
        "acme/svc-auth": {
            "id": 3002,
            "node_id": "R_kgDOAAALug",
            "org": "acme",
            "name": "svc-auth",
            "full_name": "acme/svc-auth",
            "description": "Authentication service",
            "private": True,
            "visibility": "private",
            "default_branch": "main",
            "delete_branch_on_merge": True,
            "allow_squash_merge": True,
            "allow_merge_commit": False,
            "allow_rebase_merge": False,
            "has_issues": True,
            "has_wiki": False,
            "archived": False,
            "topics": ["auth", "tier-1"],
        },
    },
    "rulesets": {
        "acme/svc-billing": [
            {
                "id": 4001,
                "name": "protect-main",
                "target": "branch",
                "enforcement": "active",
                "conditions": {
                    "ref_name": {
                        "include": ["refs/heads/main"],
                        "exclude": [],
                    }
                },
                "rules": [
                    {
                        "type": "pull_request",
                        "parameters": {
                            "required_approving_review_count": 2,
                            "dismiss_stale_reviews_on_push": True,
                            "require_code_owner_review": True,
                        },
                    },
                    {"type": "non_fast_forward"},
                ],
                "bypass_actors": [
                    {
                        "actor_id": 2001,
                        "actor_type": "Team",
                        "bypass_mode": "pull_request",
                    }
                ],
            }
        ]
    },
    "next_id": 5000,
}


def default_seed_data() -> dict[str, Any]:
    """Return a fresh deep copy of the default realistic GitHub seed data."""
    return copy.deepcopy(_DEFAULT_SEED)

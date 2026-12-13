"""Pre-flight governance and naming linter for gh-iac TOML workspaces."""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from gh_iac.core.config import LoadedWorkspace

_VALID_REPO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class LintSeverity(StrEnum):
    """Severity level for a linter finding."""

    ERROR = "ERROR"
    WARNING = "WARNING"


class LintFinding(BaseModel):
    """A single pre-flight governance or naming lint finding."""

    model_config = ConfigDict(extra="forbid")

    code: str
    severity: LintSeverity
    resource_id: str
    message: str


def lint_workspace(ws: LoadedWorkspace) -> list[LintFinding]:
    """Run all built-in pre-flight naming and governance checks on `ws`."""
    findings: list[LintFinding] = []

    protected_repos: set[str] = set()
    for spec in ws.resources:
        if spec.kind == "ruleset":
            repo_ref = str(spec.attributes.get("repository", ""))
            if repo_ref:
                protected_repos.add(repo_ref)

    for spec in ws.resources:
        if spec.kind == "repository":
            org = str(spec.attributes.get("org", ""))
            name = str(spec.attributes.get("name", spec.key))
            full_name = f"{org}/{name}" if org else name

            if not name or not _VALID_REPO_NAME_RE.fullmatch(name):
                findings.append(
                    LintFinding(
                        code="NAM001",
                        severity=LintSeverity.ERROR,
                        resource_id=spec.resource_id,
                        message=(
                            f"Repository name '{name}' contains invalid characters "
                            "(allowed: A-Z, a-z, 0-9, '.', '_', '-')."
                        ),
                    )
                )

            if full_name not in protected_repos:
                findings.append(
                    LintFinding(
                        code="GOV001",
                        severity=LintSeverity.WARNING,
                        resource_id=spec.resource_id,
                        message=f"Repository '{full_name}' has no matching branch protection ruleset.",
                    )
                )

            if str(spec.attributes.get("visibility", "private")).lower() == "public":
                if not spec.attributes.get("delete_branch_on_merge", False):
                    findings.append(
                        LintFinding(
                            code="SEC001",
                            severity=LintSeverity.WARNING,
                            resource_id=spec.resource_id,
                            message=(
                                f"Public repository '{full_name}' should enable "
                                "'delete_branch_on_merge = true'."
                            ),
                        )
                    )

        elif spec.kind == "organization":
            if spec.attributes.get("two_factor_requirement_enabled") is False:
                findings.append(
                    LintFinding(
                        code="GOV002",
                        severity=LintSeverity.WARNING,
                        resource_id=spec.resource_id,
                        message="Organization has 'two_factor_requirement_enabled = false'.",
                    )
                )

    return findings

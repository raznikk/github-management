# gh-iac — Declarative GitHub IaC Management Engine

A Python 3.11+ declarative Infrastructure-as-Code (IaC) CLI for managing **GitHub Enterprise Cloud (GHEC)**, **GitHub Enterprise Server (GHES)**, and **Enterprise Managed Users (EMU)** using strict **TOML** manifests, a **GraphQL-first / REST-fallback** async client, and **Protocol**-based providers and state backends.

## Highlights

- **TOML Manifests (stdlib `tomllib`):** Multi-file directory loading (`gh-iac.toml` + `*.toml`), `--env` overlays (`overlays/<env>/*.toml`), reusable `[template.<name>]` blocks (`extends`), and `managed = false` for Okta/IdP-owned teams and external groups.
- **GraphQL-First, REST-Fallback:** Async `httpx.AsyncClient` with `429`/`403` rate-limit backoff, GHES custom URL/CA/proxy support, and GitHub App RS256 JWT + automatic installation token rotation.
- **42 Resource Providers:**
  - **Enterprise & EMU (12):** `enterprise_policy`, `enterprise_ip_allow_list`, `enterprise_organization`, `enterprise_audit_stream`, `enterprise_custom_role`, `enterprise_actions_policy`, `enterprise_runner_group`, `enterprise_app_installation`, `copilot_enterprise_policy`, `emu_scim_user`, `emu_external_group`, `emu_team_mapping`
  - **Organization & Governance (16):** `organization`, `organization_member`, `organization_ruleset`, `organization_secret`, `organization_variable`, `organization_webhook`, `organization_actions_policy`, `organization_runner_group`, `organization_app_installation`, `organization_package`, `custom_organization_role`, `custom_repository_role`, `security_manager_team`, `codespaces_policy`, `dependabot_org_secret`, `team`
  - **Repository (14):** `repository`, `ruleset`, `repository_environment`, `repository_secret`, `repository_variable`, `repository_webhook`, `repository_deploy_key`, `repository_actions_policy`, `repository_collaborator`, `repository_autolink`, `repository_pages`, `security_analysis`, `dependabot_repo_secret`, `dependabot_settings`
- **Pluggable State Backends:** Local JSON (atomic writes + lockfile), GitHub-native (private repo / orphan branch), and Cloud Object Storage (S3, GCS, Azure Blob) with optional AES-256-GCM encryption at rest.
- **Built-in `--mock` Sandbox:** Stateful in-memory GitHub GraphQL/REST/SCIM mock transport for offline prototyping without live Enterprise access.
- **Non-destructive by default:** Unmanaged resources report `DRIFT` unless `--prune` is explicitly passed.

## Quick Start (Zero Credentials with `--mock`)

```bash
uv sync --extra dev

# Validate & lint the included Enterprise example workspace
uv run gh-iac validate --config examples/acme-enterprise --env prod
uv run gh-iac lint --config examples/acme-enterprise --strict

# Plan (human, JSON, or collapsible PR Markdown) & apply against --mock
uv run gh-iac plan --config examples/acme-enterprise --env prod --mock
uv run gh-iac plan --config examples/acme-enterprise --env prod --mock --markdown
uv run gh-iac apply --config examples/acme-enterprise --env prod --mock
uv run gh-iac drift --config examples/acme-enterprise --env prod --mock

# Import an existing resource as clean TOML
uv run gh-iac import repository acme/svc-billing --config examples/acme-enterprise --mock
```

## Development & Verification

```bash
uv run pytest -v
uv run ruff check src tests
uv run mypy src tests
```

## Architecture Decisions

- [ADR-0001: Core Architecture, Runtime Model, and MVP Scope](docs/adr/0001-core-architecture-and-mvp.md)
- [ADR-0002: Use `typing.Protocol` Instead of `abc.ABC` for Core Interfaces](docs/adr/0002-protocols-over-abc.md)

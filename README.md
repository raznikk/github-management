# gh-iac — Declarative GitHub IaC Management Engine

A Python 3.11+ declarative Infrastructure-as-Code (IaC) CLI for managing **GitHub Enterprise Cloud (GHEC)**, **GitHub Enterprise Server (GHES)**, and **Enterprise Managed Users (EMU)** using strict **TOML** manifests, a **GraphQL-first / REST-fallback** async client, and pluggable **Protocol**-based providers and state backends.

## Key Features

- **TOML Manifests (stdlib `tomllib`):** Multi-file directory loading (`gh-iac.toml` + `*.toml`) with `--env` overlays (`overlays/<env>/*.toml`) and Pydantic v2 validation.
- **GraphQL-first, REST-fallback:** Async `httpx.AsyncClient` with automatic rate-limit backoff (`429` / `403`), GHES custom URL/CA/proxy support, and GitHub App RS256 JWT + installation token rotation.
- **16 Resource Providers:**
  - **Enterprise & EMU:** `enterprise_policy`, `enterprise_ip_allow_list`, `enterprise_organization`, `enterprise_audit_stream`, `emu_scim_user`, `emu_external_group`, `emu_team_mapping`
  - **Governance & Secrets:** `organization_secret`, `repository_secret` (local `pynacl` libsodium SealedBox encryption), `custom_repository_role`, `security_analysis` (GHAS)
  - **Org, Team & Repo:** `organization`, `team`, `repository`, `repository_environment`, `ruleset`
- **Pluggable State Backends:** Local JSON (atomic writes + lockfile), GitHub-native (private repo / orphan branch), and Cloud Object Storage (S3, GCS, Azure Blob) with optional AES-256-GCM encryption at rest.
- **Built-in `--mock` Sandbox:** Stateful in-memory GitHub GraphQL/REST/SCIM mock transport so you can prototype `plan`, `apply`, `drift`, and `import` without live Enterprise access.
- **Non-destructive by default:** Unmanaged resources report `DRIFT` unless `--prune` is explicitly passed.

## Quick Start (Zero Credentials with `--mock`)

```bash
uv sync --extra dev

# Validate & lint the included Enterprise example workspace
uv run gh-iac validate --config examples/acme-enterprise --env prod
uv run gh-iac lint --config examples/acme-enterprise --strict

# Plan & apply interactively against the built-in stateful mock GitHub API
uv run gh-iac plan --config examples/acme-enterprise --env prod --mock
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

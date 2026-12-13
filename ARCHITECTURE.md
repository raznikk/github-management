# `gh-iac` Architecture Overview

## 1. Design Principles

1. **TOML-Only Declarative Manifests ([ADR-0001](docs/adr/0001-core-architecture-and-mvp.md)):** Parsed with Python 3.11+ stdlib `tomllib` and validated with Pydantic v2. Supports multi-file directory trees, `--env` overlays (`overlays/<env>/*.toml`), reusable `[template.<name>]` inheritance (`extends`), and `managed = false` for Okta/IdP-owned resources.
2. **GraphQL-First, REST-Fallback ([ADR-0001](docs/adr/0001-core-architecture-and-mvp.md)):** All operations default to GitHub GraphQL queries and mutations; REST/SCIM 2.0 endpoints are used only when GitHub's GraphQL API lacks the operation (documented inline).
3. **Protocols Over ABC ([ADR-0002](docs/adr/0002-protocols-over-abc.md)):** All pluggable contracts (`AuthProvider`, `StateBackend`, `ResourceProvider`, `ObjectStoreAdapter`) are `@runtime_checkable` `typing.Protocol` classes.
4. **Async-First Core:** `asyncio` + `httpx.AsyncClient` + `asyncio.Semaphore(concurrency)`, offloading blocking/sync integrations (`pynacl`, `boto3`, disk I/O) via `asyncio.to_thread(...)`.
5. **Security & Non-Destructive Defaults:** Secrets never leak into logs, errors, or state (`SecretString`, `mask_secrets`, `sanitize_attributes`). Unmanaged resources report `DRIFT` unless `--prune` is explicitly passed.

## 2. System Flow

```mermaid
flowchart TD
    CLI[Typer CLI: gh-iac] --> Loader[TOML Loader + Templates + Overlays]
    Loader --> Linter[Pre-flight Linter: NAM001/GOV/SEC]
    Loader --> DAG[Dependency Graph + Async Executor]
    DAG --> State[StateBackend Protocol: Local / GitHub / S3 / GCS / Azure]
    DAG --> Registry[Provider Registry: 42 ResourceProviders]
    Registry --> Client[Hybrid Async GitHubClient]
    Client -->|GraphQL First| GQL[GitHub GraphQL API]
    Client -->|REST / SCIM Fallback| REST[GitHub REST & SCIM 2.0 API]
    Client -->|--mock| Mock[Stateful MockGitHubTransport]
```

## 3. Package Layout

```
src/gh_iac/
├── cli/
│   ├── main.py          # validate, lint, plan, apply, drift, import
│   └── formatters.py    # Rich diffs, JSON, PR Markdown, TOML import
├── core/
│   ├── auth.py          # AuthProvider Protocol (PAT, GitHub App RS256 JWT)
│   ├── client.py        # Hybrid async GraphQL/REST client + rate-limit backoff
│   ├── config.py        # Pydantic v2 project & ResourceSpec schemas (42 kinds)
│   ├── dag.py           # DependencyGraph, cycle traces, hierarchy inference
│   ├── diff.py          # Structural diffing, sensitive masking, managed=false
│   ├── engine.py        # Async Semaphore DAG executor
│   ├── linter.py        # Pre-flight governance & naming checks
│   ├── loader.py        # Multi-file tomllib loader, overlays, templates
│   ├── secrets.py       # SecretString, mask_secrets, pynacl SealedBox
│   ├── state.py         # StateBackend Protocol & LocalStateBackend
│   ├── state_github.py  # GitHubStateBackend (Contents API + SHA locking)
│   └── state_cloud.py   # S3 / GCS / Azure Blob + AES-256-GCM encryption
├── mock/
│   ├── fixtures.py      # Realistic seeded GitHub GraphQL/REST/SCIM data
│   └── transport.py     # Stateful in-memory httpx.AsyncBaseTransport
└── providers/
    ├── base.py          # ResourceProvider Protocol & RemoteResource
    ├── registry.py      # Central 42-provider registry
    ├── actions/         # Enterprise/Org/Repo Actions policies, runners, repo vars
    ├── apps/            # Enterprise & Org GitHub App installations
    ├── dependabot/      # Dependabot secrets (libsodium) & repo settings
    ├── enterprise/      # Enterprise policies, IP allow list, orgs, audit, EMU/SCIM
    ├── governance/      # Actions secrets, custom org/repo/enterprise roles, GHAS, security managers
    ├── organization/    # Orgs, members, org rulesets, webhooks, variables, teams
    ├── platform/        # Copilot Enterprise, Codespaces, GitHub Packages (GHCR)
    └── repository/      # Repos, rulesets, environments, webhooks, deploy keys, collaborators, autolinks, pages
```

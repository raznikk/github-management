# ADR-0001: Core Architecture, Runtime Model, and MVP Scope

- **Status:** Accepted
- **Date:** 2026-12-13

## Context

We are rebuilding `gh-iac` from scratch as a declarative Infrastructure-as-Code (IaC) management engine for GitHub (GHEC, GHES, and EMU). We need a clear foundation for the manifest format, execution model, state management, concurrency, packaging, and first working milestone (MVP) while prototyping without live Enterprise access.

## Decisions

1. **Language & Runtime:** Python 3.11+ (`httpx`, `pydantic>=2.6`, `typer`, `rich`, `pyjwt`, `cryptography`, `pynacl`).
2. **Manifest Format (TOML):**
   - Multi-file TOML directory layout using Python 3.11+ stdlib `tomllib`.
   - A root `gh-iac.toml` configures the target endpoint, authentication, and state backend, alongside a directory tree of flat resource `*.toml` files (supporting `--env` / overlay directories for Dev/Staging/Prod).
   - Chosen over YAML to eliminate indentation bugs and implicit type coercion, and over a Python DSL to keep configuration declarative and reviewable.
3. **Execution Model:**
   - Stateless CLI (Terraform-style): run locally for development/import and in CI/CD (GitHub Actions: `plan` on PR, `apply` on merge).
   - **Async-first** core (`asyncio` + `httpx.AsyncClient` + `asyncio.Semaphore` worker pool) for clean shared rate-limit coordination, with synchronous integrations (e.g., `boto3`, `pynacl`, sync hooks) offloaded via `asyncio.to_thread(...)` and a `--concurrency 1` flag for strictly sequential runs.
4. **State Management:**
   - Pluggable `StateBackend` interface (`read`, `write`, `lock`, `unlock`).
   - Local JSON backend for dev/prototyping, with GitHub-native (private repo / orphan branch) and Cloud Object Storage (S3, GCS, Azure Blob) backends planned for production CI/CD.
   - Non-destructive by default: unmanaged resources generate drift reports unless `--prune` is explicitly passed.
5. **Packaging:**
   - Standard Python package (`uv` / `pipx`) first; Docker container image and Composite GitHub Action (`action.yml`) added once the CLI is working.
6. **MVP Scope (Core Vertical Slice):**
   - Auth (PAT + GitHub App JWT/installation token rotation)
   - Hybrid GraphQL-first / REST-fallback async client with rate-limit backoff & GHES custom URL/CA/proxy support
   - TOML config loader & Pydantic v2 resource schemas
   - Local JSON state backend + structural diff/plan engine + DAG executor
   - Core providers testable against a standard GitHub org/repo: `Organization`, `Team`, `Repository`, `RepositoryRuleset`
   - Built-in stateful local mock/sandbox mode (`gh-iac --mock`) + realistic GitHub API fixtures (REST/GraphQL/SCIM) for offline prototyping without Enterprise access
   - CLI commands: `gh-iac validate`, `gh-iac plan`, `gh-iac apply`, `gh-iac drift`, `gh-iac import`

## Consequences

- Existing YAML-oriented docs (`ARCHITECTURE.md`, `docs/MANIFEST_REFERENCE.md`) will be updated to reflect the TOML schema as providers are implemented.
- Enterprise/EMU/SCIM/GHAS providers will be built and unit-tested with `respx` mocks in Phase 2 once the vertical slice is solid.

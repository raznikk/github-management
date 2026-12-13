# Changelog

All notable changes to `gh-iac` are documented in this file.

## [0.1.0] - 2026-12-13

### Added
- **Core Engine & TOML Manifests:** Python 3.11+ `tomllib` multi-file loader, `--env` overlays, reusable `[template.<name>]` inheritance (`extends`), `managed = false` support for Okta/IdP-owned resources, Pydantic v2 validation, normalized structural diffing, topological DAG with cycle traces, and `asyncio.Semaphore` worker pool.
- **Auth & Hybrid Client:** PAT and GitHub App RS256 JWT + automatic installation token rotation, GraphQL-first / REST-fallback `GitHubClient` with `429`/`403` rate-limit backoff, GHES custom URL/CA/proxy support, `SecretString` masking, and local `pynacl` libsodium SealedBox encryption.
- **42 Resource Providers:** Enterprise Admin GraphQL (`enterprise_policy`, `enterprise_ip_allow_list`, `enterprise_organization`), Audit Streams, EMU/SCIM 2.0, Copilot Enterprise, Codespaces, GitHub Packages (GHCR), GitHub Actions policies/runner groups/secrets/variables, GitHub App installations, Dependabot secrets & settings, Custom Enterprise/Org/Repo roles, Security Manager teams, GHAS, Orgs, Members, Org & Repo Rulesets, Teams, Repos, Environments, Webhooks, Deploy Keys, Collaborators, Autolinks, and Pages.
- **Pluggable State Backends:** `LocalStateBackend`, `GitHubStateBackend` (zero cloud infra), and `S3StateBackend` / `GCSStateBackend` / `AzureBlobStateBackend` with AES-256-GCM encryption at rest.
- **CLI & Sandbox:** `validate`, `lint [--strict]`, `plan [--json|--markdown]`, `apply [--dry-run|--prune]`, `drift`, `import`, plus built-in stateful `--mock` sandbox and runnable `examples/acme-enterprise/` workspace.
- **CI/CD & Packaging:** `.github/workflows/ci.yml`, Composite GitHub Action (`action.yml`), and multi-stage `Dockerfile`.

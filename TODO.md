# GitHub IaC Management Engine (`gh-iac`): Implementation Roadmap & Status

## Settled Architectural Decisions

- [ADR-0001](docs/adr/0001-core-architecture-and-mvp.md) — Python 3.11+, multi-file **TOML** manifests (`tomllib`), async-first `httpx` client (**GraphQL-first, REST-fallback**), pluggable state backends, non-destructive defaults (`--prune` required for deletes), built-in `--mock` sandbox.
- [ADR-0002](docs/adr/0002-protocols-over-abc.md) — All pluggable interfaces (`AuthProvider`, `StateBackend`, `ResourceProvider`, `ObjectStoreAdapter`) use `@runtime_checkable` `typing.Protocol` instead of `abc.ABC`.

---

## Completed Milestones (v0.1.0)

- [x] **Core Foundation & TOML Engine** (#5, #6, #7, #8, #9, #10, #11)
  - [x] Multi-file TOML workspace loader (`gh-iac.toml` + `*.toml` + `overlays/<env>/*.toml`)
  - [x] Reusable `[template.<name>]` blocks with single & multi `extends` inheritance (#30)
  - [x] `managed = false` read-only support for Okta/IdP-owned teams & external groups (#31)
  - [x] Auth: PAT + GitHub App RS256 JWT signing & automatic installation token rotation
  - [x] Hybrid async `GitHubClient` (GraphQL-first, REST-fallback, `429`/`403` backoff, GHES custom URL/CA/proxy)
  - [x] `SecretString`, `mask_secrets`, `sanitize_attributes`, and local `pynacl` libsodium SealedBox encryption
  - [x] Normalized structural diffing, topological DAG with cycle traces, and `asyncio.Semaphore` worker pool
  - [x] Stateful `--mock` local GitHub API sandbox & realistic fixtures
  - [x] CLI: `validate`, `lint [--strict]`, `plan [--json|--markdown]`, `apply [--dry-run|--prune]`, `drift`, `import`

- [x] **42 Resource Providers Across 7 Domains**
  - [x] **Enterprise & EMU (#12–#15, #29, #32–#34):** `enterprise_policy`, `enterprise_ip_allow_list`, `enterprise_organization`, `enterprise_audit_stream`, `enterprise_custom_role`, `enterprise_actions_policy`, `enterprise_runner_group`, `enterprise_app_installation`, `copilot_enterprise_policy`, `emu_scim_user`, `emu_external_group`, `emu_team_mapping`
  - [x] **Organization (#10, #25–#29, #31–#36):** `organization`, `organization_member`, `organization_ruleset`, `organization_secret`, `organization_variable`, `organization_webhook`, `organization_actions_policy`, `organization_runner_group`, `organization_app_installation`, `organization_package`, `custom_organization_role`, `custom_repository_role`, `security_manager_team`, `codespaces_policy`, `dependabot_org_secret`, `team`
  - [x] **Repository (#10, #20–#22, #32–#33, #35, #37):** `repository`, `ruleset`, `repository_environment`, `repository_secret`, `repository_variable`, `repository_webhook`, `repository_deploy_key`, `repository_actions_policy`, `repository_collaborator`, `repository_autolink`, `repository_pages`, `security_analysis`, `dependabot_repo_secret`, `dependabot_settings`

- [x] **Pluggable State Backends (#8, #18, #23, #24)**
  - [x] `LocalStateBackend` (atomic writes + exclusive lockfile)
  - [x] `GitHubStateBackend` (zero external cloud infra — private repo / orphan branch)
  - [x] `S3StateBackend`, `GCSStateBackend`, `AzureBlobStateBackend` with AES-256-GCM encryption at rest

- [x] **CI/CD, Packaging & Examples (#16, #19)**
  - [x] Runnable `examples/acme-enterprise/` TOML workspace
  - [x] GitHub Actions CI workflow (`.github/workflows/ci.yml`), Composite Action (`action.yml`), and multi-stage `Dockerfile`

---

## Future Enhancements (Post-v0.1.0)

- [ ] Live Enterprise / GHES integration test pass against a dedicated sandbox instance
- [ ] Repository Custom Properties (`organization_custom_property`, `repository_custom_property`)
- [ ] Push unit test coverage from ~86% to 95%+

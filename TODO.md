---
layout: default
title: Roadmap & Implementation Tracker
---

# GitHub IaC Management Engine: Functional Roadmap & TODO

This document details the functional roadmap required to bring the GitHub IaC system from foundation to production-grade enterprise deployment across GHEC, GHES, and GHEC EMU.

---

## 0. Key Architectural Decisions (Settled via Grilling)

1. **Authentication:**
   - **GitHub App** is the primary enterprise credential model with RSA private key JWT signing and automatic installation token rotation. Fine-grained PAT is supported as a fallback for local developers.
2. **State Storage & Locking:**
   - Cloud object storage (**S3 / GCS / Azure Blob**) with distributed locking for multi-operator CI/CD pipelines, alongside local JSON file storage for testing.
3. **Deletion & Drift Safety:**
   - **Non-destructive by default**: unmanaged resources or removals generate drift reports without destructive deletion unless `--prune` / `--destroy-unmanaged` is explicitly provided with safeguard checks.
4. **Adoption & Reverse Engineering:**
   - First-class **`gh-iac import <kind> <identifier>`** command that queries GraphQL/REST remote state and automatically generates declarative YAML manifests.
5. **Secret Encryption & Resolution:**
   - **Libsodium public-key encryption** executed locally (`pynacl` / `cryptography`) before sending secrets to GitHub. Secret payloads in manifests resolve references from HashiCorp Vault, AWS Secrets Manager, 1Password CLI, or environment variables.
6. **Scale & Concurrency:**
   - **DAG Concurrency Worker Pool** (configurable concurrency, e.g., 10 parallel workers) bounded by real-time GraphQL cost and rate limit budget tracking with automatic backoff on 403/429.

---

## Phase 1: Authentication & Connection Resilience

- [x] **GitHub App Authentication (First-Class Enterprise Integration)**
  - [x] Implement Private Key PEM signing (JWT generation) with automatic installation token generation & rotation.
  - [x] Support enterprise-level GitHub App installations (GHEC & GHES).
- [x] **Credential Providers & Secret Management**
<<<<<<< Updated upstream
  - [x] Support reading secrets/tokens from environment variables (`env:` and `${VAR}`).
  - [x] Avoid logging or persisting sensitive credentials in plain state files (`SecretString`, `mask_secret`).
- [x] **Rate Limiting & Resiliency**
  - [x] Implement exponential backoff with jitter on HTTP `429 Too Many Requests` and `403 Secondary Rate Limit Exceeded`.
  - [x] Parse `X-RateLimit-Remaining`, `X-RateLimit-Reset`, and GraphQL `cost` / `rateLimit` payload metadata.
  - [x] Support custom CA bundles and proxy configurations (`HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY`, `ca_bundle`, `proxy`) for air-gapped GHES instances.
=======
  - [x] Support reading secrets/tokens from environment variables and secret references.
  - [x] Implement local Libsodium SealedBox public key encryption (`pynacl`) before sending to GitHub.
  - [x] Avoid logging or persisting sensitive credentials in plain state files.
- [x] **Rate Limiting & Resiliency**
  - [x] Implement exponential backoff with jitter on HTTP `429 Too Many Requests` and `403 Secondary Rate Limit Exceeded`.
  - [x] Parse `X-RateLimit-Remaining`, `X-RateLimit-Reset`, and GraphQL `cost` / `rateLimit` payload metadata.
  - [x] Support custom CA bundles and proxy configurations (`HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY`) for air-gapped GHES instances.
>>>>>>> Stashed changes

---

## Phase 2: Complete Construct Provider Catalog (GHEC, GHES, EMU)

<<<<<<< Updated upstream
### 2.1 Enterprise Constructs (GHEC, GHES, EMU)
- [x] **Enterprise Identity & EMU**
  - [x] Full SCIM 2.0 implementation: Users (`EMUSCIMUser`), Groups (`EMUExternalGroup`).
  - [x] IdP-to-Team external group links (`EMUTeamMapping` -> `POST/PATCH /orgs/{org}/teams/{team}/external-groups`).
- [x] **Enterprise Security & Compliance**
  - [x] Audit log streaming configuration (`EnterpriseAuditStream` for S3, Splunk, Azure, Datadog, GCS).
  - [x] Enterprise-level IP allow lists and CIDR management (`EnterpriseIPAllowList` via GraphQL queries & mutations).
  - [x] Enterprise Actions policies and runner groups (`EnterprisePolicy`, `EnterpriseRunnerGroup` -> `/enterprises/{enterprise}/actions/runner-groups`).

### 2.2 Governance & Security Constructs
- [x] **Custom Roles**
  - [x] Organization custom roles (`CustomRepositoryRole` -> `/orgs/{org}/custom-repository-roles`).
  - [x] Enterprise custom roles (`EnterpriseCustomRole` -> `/enterprises/{enterprise}/custom-roles`).
- [x] **GitHub Advanced Security (GHAS)**
  - [x] Automated security analysis toggles across repos (`EnterpriseSecuritySetting` for GHAS, secret scanning, push protection).

### 2.3 Organization & Team Constructs
- [x] **Organization Management**
  - [x] Organization lifecycle and policies (`Organization` provider).
  - [x] Organization secrets (with libsodium encryption via `pynacl` / `cryptography`: `OrganizationSecret`).
- [x] **Team Management**
  - [x] Team management (`Team` provider).
  - [x] Team sync with IdP groups (`EMUTeamMapping`).

### 2.4 Repository & Branch Constructs
- [x] **Repositories**
  - [x] Repository lifecycle (`Repository` provider).
  - [x] Repository secrets with libsodium public key encryption (`RepositorySecret`).
- [x] **Modern Rulesets & Protections**
  - [x] Repository-level rulesets (`RepositoryRuleset` provider for branch protections and status checks).
=======
### 2.1 Enterprise Constructs
- [ ] **Enterprise Identity, SAML & EMU (SCIM 2.0)**
  - [ ] Full SCIM 2.0 Client (`/scim/v2/enterprises/{slug}`): Users, Groups, Enterprise Role Assignments.
  - [ ] IdP-to-Team external group links (`POST /orgs/{org}/teams/{team}/external-groups`).
  - [ ] SAML Single Sign-On (SSO) configuration, enforced 2FA, and identity provider mapping.
- [ ] **Enterprise Security & Audit**
  - [ ] Enterprise Audit Log Streaming (`/enterprises/{slug}/audit-log/streams`) to S3, Azure Event Hub, Splunk, Datadog, and Google Cloud Storage.
  - [ ] Enterprise IP Allow Lists and CIDR subnet rule definitions.
  - [ ] Enterprise GitHub Actions Policies: Allowed actions, self-hosted runner groups, runner permissions, and runner token registration.
- [ ] **Enterprise Administration & Billing**
  - [ ] Organization creation under enterprise (`POST /enterprises/{slug}/orgs`).
  - [ ] Enterprise-level billing alerts, seat assignments, and license management.

### 2.2 Governance, Compliance & Advanced Security (GHAS)
- [ ] **Custom Roles & Granular Permissions**
  - [ ] Organization Custom Repository Roles (`/orgs/{org}/custom-repository-roles`) with fine-grained capability flags.
  - [ ] Enterprise Custom Organization Roles (`/enterprises/{enterprise}/custom-roles`).
  - [ ] Security Manager Teams (`PUT /orgs/{org}/security-managers/teams/{team_slug}`).
- [ ] **GitHub Advanced Security (GHAS) Engine**
  - [ ] Automated security analysis policies across all organization repos.
  - [ ] Code scanning default setup configuration and workflow dispatch triggers.
  - [ ] Secret scanning custom patterns, regex validation, and dry-run evaluation.
  - [ ] Dependabot auto-triage rules and security update configurations.

### 2.3 Organization & Team Constructs
- [ ] **Organization Management**
  - [ ] Organization member invitations and role management (`admin`, `member`, `security_manager`, `billing_manager`).
  - [ ] Organization Actions secrets and variables (with local libsodium public-key encryption).
  - [ ] Organization Dependabot secrets and Codespaces secrets.
  - [ ] Organization-level webhooks with HMAC-SHA256 secret signing and event filtering.
  - [ ] Organization repository creation templates, default branch policies, and interaction limits.
- [ ] **Team Management & Hierarchy**
  - [ ] Nested parent/child team structures and team maintainers.
  - [ ] Team repository permissions (explicit mapping to repos with custom roles or triage/push/maintain/admin).
  - [ ] Team membership synchronization with EMU / IdP external groups.
  - [ ] Team discussion categories and notification settings.

### 2.4 Repository & Branch Constructs
- [ ] **Repositories**
  - [ ] Full repository attributes (template repos, auto-init, topics, license templates, merge strategies: squash/rebase/merge).
  - [ ] Repository Actions secrets, variables, and deploy keys (read/write).
  - [ ] Repository webhooks with HMAC verification.
  - [ ] Pages configurations (branch, path, custom domain, HTTPS enforcement).
- [ ] **Modern Rulesets & Protections**
  - [ ] Org-level rulesets (inherited by all or targeted repos).
  - [ ] Repository-level rulesets (branch & tag rulesets).
  - [ ] Ruleset conditions: required status checks, required reviews, linear history, commit signature verification, branch name patterns.
  - [ ] Bypass actors (teams, apps, enterprise roles, repository roles).
- [ ] **Environments & Deployment Gates**
  - [ ] Environment creation (`/repos/{owner}/{repo}/environments/{env_name}`).
  - [ ] Protection rules: Required human reviewers, deployment wait timers, branch filters.
  - [ ] Environment secrets and environment-scoped variables.

### 2.5 AI & Developer Platform Constructs
- [ ] **GitHub Copilot Enterprise & Business Policies**
  - [ ] Enterprise Copilot policies (`/enterprises/{enterprise}/copilot/billing`): Seat assignments, public code match prevention, PR summaries, Copilot Chat CLI enablement.
  - [ ] Organization-level Copilot access lists and user/team seat provisioning.
- [ ] **Codespaces & Dev Containers**
  - [ ] Organization Codespaces access policies, idle timeouts, machine type restrictions, and retention periods.
  - [ ] Codespaces secrets and access controls.
- [ ] **Package Registry (GitHub Packages / GHCR)**
  - [ ] Package visibility, package-level admin tokens, and container cleanup policies.
>>>>>>> Stashed changes

---

## Phase 3: Core IaC Engine & State Management

<<<<<<< Updated upstream
- [x] **Robust Diff Engine**
  - [x] Deep structural diffing ignoring server-assigned default values and ordering differences (e.g. lists of permissions).
  - [x] Sensitive field masking in plans and output (e.g. webhook secrets, encrypted Actions secrets).
- [x] **State Backends**
  - [x] Remote state backend with state locking:
    - [x] Amazon S3 + object locking / DynamoDB locking (`S3StateBackend`).
    - [x] Google Cloud Storage (GCS) + locking (`GCSStateBackend`).
    - [x] Azure Blob Storage + lease/lockfile locking (`AzureBlobStateBackend`).
    - [x] HTTP REST state backend (`HttpRemoteBackend`).
    - [x] Local filesystem backend (`LocalStateBackend`).
  - [x] Encryption at rest for state files (AES-GCM via passphrase/KMS).
- [x] **Dependency Graph & Concurrency**
  - [x] Directed Acyclic Graph (DAG) for parallel resolution of independent resources (`DependencyGraph`).
  - [x] Cyclic dependency detection (`CyclicDependencyError`) and topological batch execution.
  - [x] Configurable worker pool (`ThreadPoolExecutor(concurrency)`) for high-speed synchronization across large enterprises (1,000+ repos).
- [x] **Resource Drift Detection & Import**
  - [x] `gh-iac drift`: Detect differences between state and actual GitHub reality.
  - [x] `gh-iac import <kind> <remote-id>`: Import pre-existing GitHub resources into declarative manifests without downtime.
=======
- [ ] **Advanced Structural Diff Engine & Immutable Construct Handling**
  - [ ] Normalized deep structural diffing (order-independent set comparisons, server default value coalescing).
  - [ ] **Immutable construct detection**: Identify fields that cannot be updated in-place (e.g., repository renaming, org rename, changing visibility to public when enterprise policy forbids) and plan explicit recreation or safe aborts.
  - [ ] Sensitive field masking in plans and CLI logs (`[SENSITIVE]`).
  - [ ] Semantic plan actions: `CREATE`, `UPDATE`, `IN-PLACE UPDATE`, `NOOP`, and `DESTRUCTION PENDING`.
- [ ] **Manifest Composition & Variable Templating**
  - [ ] Support reusable module templates (e.g. `StandardRepoTemplate` generating Repo + Rulesets + GHAS + Secrets).
  - [ ] Variable interpolation and environment overlays (Dev / Staging / Prod matrix).
- [ ] **EMU Offboarding & Orphan Reconciliation**
  - [ ] EMU user suspension vs deprovisioning reconciliation.
  - [ ] Detection of orphaned teams whose upstream IdP group was unmapped or renamed.
- [ ] **Pluggable State Backends & Distributed Locking**
  - [ ] Abstract Backend Interface: `read()`, `write()`, `lock()`, `unlock()`.
  - [ ] Local filesystem backend (JSON formatted).
  - [ ] Cloud Storage Backends:
    - [ ] AWS S3 + DynamoDB state locking.
    - [ ] Google Cloud Storage (GCS) + conditional object locking.
    - [ ] Azure Blob Storage + blob lease locking.
  - [ ] State encryption at rest (AES-256-GCM with passphrase or KMS integration).
- [ ] **DAG Concurrency & Graph Resolution**
  - [ ] Topological DAG with `NetworkX` or custom graph sorting.
  - [ ] Dependency cycle detection with friendly human-readable cycle traces.
  - [ ] Async concurrency worker pool (default: 10 parallel workers) bounded by rate-limit tokens.
- [ ] **Drift Detection & Reverse-Engineering (`import`)**
  - [ ] `gh-iac drift`: Compares recorded state, local manifest specs, and live remote GitHub reality; outputs detailed drift reports.
  - [ ] `gh-iac import <kind> <identifier>`: Queries GitHub GraphQL/REST, builds the resource model, and generates clean declarative YAML manifests.
  - [ ] Safe `--prune` / `--destroy-unmanaged` flag guarded by confirmation and protected construct list.
>>>>>>> Stashed changes

---

## Phase 4: CLI & Developer Experience

<<<<<<< Updated upstream
- [x] **Interactive TUI / Rich Enhancements**
  - [x] Detailed colorized diff output (Terraform-style green `+` / red `-` / yellow `~` via `format_plan_human`).
  - [x] Non-interactive JSON output format (`gh-iac plan --json`) for CI/CD pipelines.
  - [x] PR Markdown output format (`gh-iac plan --markdown`) for automated PR comment bots.
- [x] **Validation & Linting**
  - [x] Schema validation against GitHub API constraints before sending network requests (`NAM001`, repo name constraints).
  - [x] Linter rules (`gh-iac lint [--strict]`):
    - [x] `SEC001`: Warn if GHAS is disabled on public repositories.
    - [x] `SEC002`: Warn if secret scanning push protection is disabled.
    - [x] `GOV001`: Warn if repository has no matching branch protection ruleset.
    - [x] `GOV002`: Warn if organization has two-factor authentication disabled.
    - [x] `NAM001`: Error if repository name contains invalid characters.
- [x] **CI/CD Integration**
  - [x] GitHub Actions workflow template for Pull Request planning and automated Merge apply ([examples/workflows/gh-iac.yml](file:///home/bbritt/Code/github-management/examples/workflows/gh-iac.yml)).
  - [x] PR commenting bot posting plan summaries with collapsible diffs.
  - [x] Composite GitHub Action definition in [action.yml](file:///home/bbritt/Code/github-management/action.yml).
=======
- [ ] **CLI UX & Rich Terminal Reporting**
  - [ ] Interactive plan visualization with side-by-side colorized diffs (Green `+`, Red `-`, Yellow `~`).
  - [ ] Machine-readable JSON plan output (`gh-iac plan --json`) for automated pipeline ingestion.
  - [ ] Global flags: `--dry-run`, `--verbose`, `--parallelism <N>`, `--timeout <seconds>`.
- [ ] **Pre-Flight Linter & Policy Engine**
  - [ ] Manifest schema validation against GitHub API limits before network calls.
  - [ ] Built-in governance linter checks (e.g., flag repos without main branch protection, flag public repos missing GHAS secret scanning).
- [ ] **CI/CD Integration & GitHub Actions Workflow**
  - [ ] Reusable GitHub Action (`gh-iac-action`) for PR plan commenting and automated apply on merge.
  - [ ] Markdown PR comment summaries with foldable diff details.
>>>>>>> Stashed changes

---

## Phase 5: Testing, Documentation & Distribution

<<<<<<< Updated upstream
- [x] **Automated Testing Suite**
  - [x] Unit tests for all individual construct providers (enterprise, governance, secrets, apps, state, dag, linter, formatters).
  - [x] End-to-end integration tests using full-stack 17-manifest lifecycle ([tests/test_e2e_full_stack.py](file:///home/bbritt/Code/github-management/tests/test_e2e_full_stack.py)).
- [x] **Documentation**
  - [x] Manifest reference documentation for all 17 construct kinds ([docs/MANIFEST_REFERENCE.md](file:///home/bbritt/Code/github-management/docs/MANIFEST_REFERENCE.md)).
  - [x] EMU identity synchronization guide and best practices ([docs/EMU_GUIDE.md](file:///home/bbritt/Code/github-management/docs/EMU_GUIDE.md)).
  - [x] GHES compatibility matrix across versions 3.10–3.14+, air-gapped CA and proxy setup ([docs/GHES_COMPATIBILITY.md](file:///home/bbritt/Code/github-management/docs/GHES_COMPATIBILITY.md)).
  - [x] GitHub Apps creation, installation, and ruleset bypass guide ([docs/GITHUB_APPS.md](file:///home/bbritt/Code/github-management/docs/GITHUB_APPS.md)).
- [x] **Distribution**
  - [x] Production multi-stage Docker container image ([Dockerfile](file:///home/bbritt/Code/github-management/Dockerfile) & [.dockerignore](file:///home/bbritt/Code/github-management/.dockerignore)).
  - [x] GitHub Actions Composite Action definition ([action.yml](file:///home/bbritt/Code/github-management/action.yml)).
=======
- [ ] **Comprehensive Test Automation**
  - [ ] 100% test coverage for all resource providers via `respx` / mock GraphQL fixtures.
  - [ ] Integration test suite for GHES with self-signed SSL and custom CA certs.
  - [ ] Multi-tenant EMU SCIM integration tests.
- [ ] **Complete Reference Documentation**
  - [ ] Declarative manifest schema references for every supported `kind`.
  - [ ] EMU Identity & SCIM provisioning architecture guide.
  - [ ] GHES compatibility matrix (GHES 3.10, 3.11, 3.12, 3.13+).
- [ ] **Packaging & Delivery**
  - [ ] Standalone compiled executable builds via PyInstaller / PyOxidizer.
  - [ ] Official Docker container image for CI/CD runners (`ghcr.io/raznikk/gh-iac`).
>>>>>>> Stashed changes

## Agent skills

### Issue tracker

Issues and specs are tracked in GitHub Issues (`raznikk/github-management`) via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Uses the five default triage labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout (`GLOSSARY.md` and `docs/adr/` at the repo root). See `docs/agents/domain.md`.

## Engineering Guardrails

- **GraphQL-first, REST-fallback (ADR-0001):** Always use GitHub GraphQL queries and mutations whenever GitHub's GraphQL API exposes the operation. Only fall back to REST when GraphQL lacks the operation, and include a brief inline comment explaining why.
- **Protocols over ABC (ADR-0002):** Define all pluggable interfaces as `@runtime_checkable` `typing.Protocol` classes. Never use `abc.ABC`.
- **TOML-only manifests (ADR-0001):** Parse configuration with Python 3.11+ stdlib `tomllib`. Never add YAML manifest loaders.
- **Security & safety:** Never leak tokens/secrets into logs, exceptions, or plain state files (`SecretString`, `mask_secrets`, `sanitize_attributes`). Keep operations non-destructive by default (`--prune` required for deletions).

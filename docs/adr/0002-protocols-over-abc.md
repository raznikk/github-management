# ADR-0002: Use `typing.Protocol` Instead of `abc.ABC` for Core Interfaces

- **Status:** Accepted
- **Date:** 2026-12-13

## Context

`gh-iac` defines pluggable abstractions for authentication (`AuthProvider`), state storage (`StateBackend`), and GitHub resource providers (`ResourceProvider`). Using `abc.ABC` enforces nominal inheritance and couples concrete implementations (and test doubles) to base classes.

## Decision

All pluggable interfaces in `gh-iac` MUST be defined as `@runtime_checkable` `typing.Protocol` classes rather than `abc.ABC` subclasses:

- `AuthProvider` (`src/gh_iac/core/auth.py`)
- `StateBackend` (`src/gh_iac/core/state.py`)
- `ResourceProvider` (`src/gh_iac/providers/base.py`)

Concrete implementations (including mocks and test doubles) satisfy these contracts structurally without inheriting from a base class.

## Consequences

- Cleaner, decoupled implementations with zero base-class boilerplate.
- `mypy` verifies structural conformance statically; `@runtime_checkable` allows `isinstance(...)` checks when needed.
- New interfaces added in Phase 2+ (e.g. cloud state backends, enterprise/SCIM providers) must follow this pattern.

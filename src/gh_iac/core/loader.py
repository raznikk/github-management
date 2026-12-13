"""Multi-file TOML workspace and resource loader using Python 3.11+ stdlib `tomllib`."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from gh_iac.core.config import (
    SUPPORTED_KINDS,
    LoadedWorkspace,
    ProjectConfig,
    ResourceKind,
    ResourceSpec,
)

PROJECT_CONFIG_FILENAME = "gh-iac.toml"
OVERLAYS_DIRNAME = "overlays"


class ConfigLoadError(Exception):
    """Raised when a TOML file cannot be parsed or fails schema validation."""

    def __init__(self, message: str, *, path: Path | None = None) -> None:
        self.path = path
        full_msg = f"{path}: {message}" if path is not None else message
        super().__init__(full_msg)


class DuplicateResourceError(ConfigLoadError):
    """Raised when the same `<kind>.<key>` is declared in multiple base files."""

    def __init__(self, resource_id: str, first_path: Path, second_path: Path) -> None:
        self.resource_id = resource_id
        self.first_path = first_path
        self.second_path = second_path
        super().__init__(
            f"Duplicate resource '{resource_id}' declared in both "
            f"'{first_path}' and '{second_path}'."
        )


def _parse_toml_file(path: Path) -> dict[str, Any]:
    """Read and parse a TOML file, wrapping parse errors with the file path."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ConfigLoadError(f"Failed to read file: {exc}", path=path) from exc

    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigLoadError(f"Invalid TOML syntax: {exc}", path=path) from exc

    return data


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge `override` onto a copy of `base` (dicts merge, scalars/lists replace)."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _extract_resources(
    path: Path, data: dict[str, Any]
) -> tuple[list[ResourceSpec], dict[str, dict[str, Any]]]:
    """Extract flat `[<kind>.<key>]` resource tables and `[template.<name>]` definitions."""
    resources: list[ResourceSpec] = []
    templates: dict[str, dict[str, Any]] = {}
    for top_key, value in data.items():
        if top_key == "template":
            if not isinstance(value, dict):
                raise ConfigLoadError(
                    "Top-level section '[template]' must be a table of named templates.",
                    path=path,
                )
            for tpl_name, tpl_attrs in value.items():
                if not isinstance(tpl_attrs, dict):
                    raise ConfigLoadError(
                        f"Template '[template.{tpl_name}]' must be a TOML table.",
                        path=path,
                    )
                templates[str(tpl_name)] = tpl_attrs
            continue

        if top_key not in SUPPORTED_KINDS:
            allowed = ", ".join(SUPPORTED_KINDS)
            raise ConfigLoadError(
                f"Unknown top-level resource kind '[{top_key}]'. Expected one of: {allowed}, or template.",
                path=path,
            )
        if not isinstance(value, dict):
            raise ConfigLoadError(
                f"Top-level section '[{top_key}]' must be a table of named resources.",
                path=path,
            )

        kind: ResourceKind = top_key  # type: ignore[assignment]
        for res_key, attrs in value.items():
            if not isinstance(attrs, dict):
                raise ConfigLoadError(
                    f"Resource '[{kind}.{res_key}]' must be a TOML table.",
                    path=path,
                )
            try:
                spec = ResourceSpec(
                    kind=kind,
                    key=res_key,
                    attributes=attrs,
                    source_file=path,
                )
            except ValidationError as exc:
                raise ConfigLoadError(
                    f"Invalid resource '[{kind}.{res_key}]': {exc}",
                    path=path,
                ) from exc
            resources.append(spec)

    return resources, templates


def _discover_base_toml_files(root_dir: Path) -> list[Path]:
    """Recursively find all `*.toml` resource files excluding `gh-iac.toml` and `overlays/`."""
    overlays_dir = (root_dir / OVERLAYS_DIRNAME).resolve()
    files: list[Path] = []
    for path in sorted(root_dir.rglob("*.toml")):
        resolved = path.resolve()
        if path.name == PROJECT_CONFIG_FILENAME and path.parent.resolve() == root_dir.resolve():
            continue
        if overlays_dir in resolved.parents or resolved == overlays_dir:
            continue
        files.append(path)
    return files


def load_project_config(root_dir: Path) -> ProjectConfig:
    """Load and validate `<root_dir>/gh-iac.toml`."""
    config_path = root_dir / PROJECT_CONFIG_FILENAME
    if not config_path.is_file():
        raise ConfigLoadError(
            f"Missing required project config '{PROJECT_CONFIG_FILENAME}'.",
            path=config_path,
        )

    data = _parse_toml_file(config_path)
    try:
        return ProjectConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigLoadError(
            f"Project configuration validation failed:\n{exc}",
            path=config_path,
        ) from exc


def load_workspace(root_dir: str | Path, *, env: str | None = None) -> LoadedWorkspace:
    """Load a complete `gh-iac` workspace from `root_dir` with optional `--env` overlay."""
    root = Path(root_dir).resolve()
    if not root.is_dir():
        raise ConfigLoadError(f"Workspace directory does not exist: {root}")

    project = load_project_config(root)

    # 1. Load base resource files & templates (duplicate resource/template IDs are an error)
    by_id: dict[str, ResourceSpec] = {}
    templates: dict[str, tuple[dict[str, Any], Path]] = {}
    for toml_file in _discover_base_toml_files(root):
        parsed = _parse_toml_file(toml_file)
        file_resources, file_templates = _extract_resources(toml_file, parsed)
        for tpl_name, tpl_attrs in file_templates.items():
            if tpl_name in templates:
                raise DuplicateResourceError(
                    f"template.{tpl_name}", templates[tpl_name][1], toml_file
                )
            templates[tpl_name] = (tpl_attrs, toml_file)
        for spec in file_resources:
            if spec.resource_id in by_id:
                raise DuplicateResourceError(
                    spec.resource_id,
                    by_id[spec.resource_id].source_file,
                    spec.source_file,
                )
            by_id[spec.resource_id] = spec

    # 2. Apply optional environment overlay (`overlays/<env>/*.toml`)
    if env is not None:
        if not env or "/" in env or "\\" in env or env in {".", ".."}:
            raise ConfigLoadError(
                f"Invalid environment name '{env}': must be a single path segment."
            )
        overlays_root = (root / OVERLAYS_DIRNAME).resolve()
        overlay_dir = (overlays_root / env).resolve()
        if not overlay_dir.is_relative_to(overlays_root):
            raise ConfigLoadError(
                f"Invalid environment name '{env}': escapes '{OVERLAYS_DIRNAME}/'.",
                path=overlay_dir,
            )
        if not overlay_dir.is_dir():
            raise ConfigLoadError(
                f"Overlay directory for env '{env}' does not exist.",
                path=overlay_dir,
            )
        seen_in_overlay: dict[str, Path] = {}
        for overlay_file in sorted(overlay_dir.rglob("*.toml")):
            parsed = _parse_toml_file(overlay_file)
            ov_resources, ov_templates = _extract_resources(overlay_file, parsed)
            for tpl_name, tpl_attrs in ov_templates.items():
                base_tpl = templates[tpl_name][0] if tpl_name in templates else {}
                templates[tpl_name] = (_deep_merge(base_tpl, tpl_attrs), overlay_file)
            for spec in ov_resources:
                if spec.resource_id in seen_in_overlay:
                    raise DuplicateResourceError(
                        spec.resource_id,
                        seen_in_overlay[spec.resource_id],
                        spec.source_file,
                    )
                seen_in_overlay[spec.resource_id] = spec.source_file
                if spec.resource_id in by_id:
                    existing = by_id[spec.resource_id]
                    merged_attrs = _deep_merge(existing.attributes, spec.attributes)
                    by_id[spec.resource_id] = ResourceSpec(
                        kind=existing.kind,
                        key=existing.key,
                        attributes=merged_attrs,
                        source_file=spec.source_file,
                    )
                else:
                    by_id[spec.resource_id] = spec

    # 3. Resolve `extends = "<template>"` (or list of templates) and `managed` flag on each resource
    resolved_resources: list[ResourceSpec] = []
    for spec in by_id.values():
        attrs = dict(spec.attributes)
        managed = bool(attrs.pop("managed", spec.managed))
        extends = attrs.pop("extends", None)
        if extends is not None:
            tpl_names = [extends] if isinstance(extends, str) else list(extends)
            merged_base: dict[str, Any] = {}
            for tpl_name in tpl_names:
                if tpl_name not in templates:
                    raise ConfigLoadError(
                        f"Resource '{spec.resource_id}' extends unknown template '{tpl_name}'.",
                        path=spec.source_file,
                    )
                merged_base = _deep_merge(merged_base, templates[tpl_name][0])
            attrs = _deep_merge(merged_base, attrs)
        resolved_resources.append(
            spec.model_copy(update={"managed": managed, "attributes": attrs})
        )

    return LoadedWorkspace(
        root_dir=root,
        env=env,
        project=project,
        resources=resolved_resources,
    )

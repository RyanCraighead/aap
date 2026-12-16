"""
Config-driven sidecar runtime and repo inspector.

The sidecar makes an existing app look like an AAP-compatible agent without
rewriting the target app. It does that by exposing explicit capabilities that
map onto adapters such as CLI commands, HTTP endpoints, and file reads.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Literal

import requests
from pydantic import BaseModel, Field

DEFAULT_CONFIG_FILES = (
    "aap.sidecar.json",
    "aap.integration.json",
    ".aap/sidecar.json",
)
IGNORED_DIRS = {
    ".git",
    ".idea",
    ".vscode",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "coverage",
    "target",
}
MAX_INSPECTED_FILES = 400
_PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


class SidecarTarget(BaseModel):
    name: str = "Wrapped Application"
    description: str = ""
    root: str = "."
    icon: str = "🧩"
    tags: list[str] = Field(default_factory=lambda: ["sidecar"])


class SidecarOperation(BaseModel):
    name: str
    description: str = ""
    command: list[str] = Field(default_factory=list)
    method: str = "GET"
    path: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    body: dict[str, Any] | list[Any] | str | None = None
    env: dict[str, str] = Field(default_factory=dict)
    read_path: str = ""
    parse_as: Literal["text", "json"] = "text"
    timeout_seconds: int = 60


class SidecarAdapter(BaseModel):
    name: str
    type: Literal["cli", "http", "filesystem"]
    working_directory: str = "."
    base_url: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    env: dict[str, str] = Field(default_factory=dict)
    operations: list[SidecarOperation] = Field(default_factory=list)


class SidecarCapability(BaseModel):
    name: str
    description: str
    adapter: str
    operation: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    examples: list[str] = Field(default_factory=list)
    requires_approval: bool = True


class SidecarConfig(BaseModel):
    version: str = "0.1"
    target: SidecarTarget = Field(default_factory=SidecarTarget)
    adapters: list[SidecarAdapter] = Field(default_factory=list)
    capabilities: list[SidecarCapability] = Field(default_factory=list)


class InspectionEntryPoint(BaseModel):
    name: str
    kind: str
    command: str = ""
    file: str = ""
    evidence: str = ""


class InspectionSurface(BaseModel):
    type: str
    evidence: str
    details: dict[str, Any] = Field(default_factory=dict)


class RepositoryInspectionReport(BaseModel):
    root: str
    repo_name: str
    files_inspected: int
    detected_ecosystems: list[str] = Field(default_factory=list)
    detected_frameworks: list[str] = Field(default_factory=list)
    entrypoints: list[InspectionEntryPoint] = Field(default_factory=list)
    surfaces: list[InspectionSurface] = Field(default_factory=list)
    suggested_capabilities: list[dict[str, Any]] = Field(default_factory=list)
    suggested_config: dict[str, Any] = Field(default_factory=dict)
    config_candidates: list[str] = Field(default_factory=list)


class SidecarStatus(BaseModel):
    enabled: bool
    config_path: str | None = None
    target_root: str
    target_name: str
    capabilities_count: int = 0
    adapter_count: int = 0
    inspector_ready: bool = True


_CONFIG_CACHE: SidecarConfig | None = None
_CONFIG_PATH_CACHE: str | None = None
_CONFIG_MTIME: float | None = None


def _resolve_target_root(raw_root: str | None = None, *, config_path: str | None = None) -> Path:
    candidate = raw_root or os.environ.get("AAP_TARGET_ROOT") or os.getcwd()
    root = Path(candidate)
    if not root.is_absolute():
        base = Path(config_path).parent if config_path else Path(os.getcwd())
        root = (base / root).resolve()
    return root.resolve()


def _discover_config_path() -> str | None:
    explicit = os.environ.get("AAP_SIDECAR_CONFIG")
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise ValueError("AAP_SIDECAR_CONFIG must point to an existing JSON file.")
        return str(path.resolve())

    root = _resolve_target_root()
    for candidate in DEFAULT_CONFIG_FILES:
        path = root / candidate
        if path.exists():
            return str(path.resolve())
    return None


def load_sidecar_config(force: bool = False) -> tuple[SidecarConfig | None, str | None]:
    global _CONFIG_CACHE, _CONFIG_PATH_CACHE, _CONFIG_MTIME

    config_path = _discover_config_path()
    if not config_path:
        _CONFIG_CACHE = None
        _CONFIG_PATH_CACHE = None
        _CONFIG_MTIME = None
        return None, None

    mtime = Path(config_path).stat().st_mtime
    if (
        not force
        and _CONFIG_CACHE is not None
        and _CONFIG_PATH_CACHE == config_path
        and _CONFIG_MTIME == mtime
    ):
        return _CONFIG_CACHE, _CONFIG_PATH_CACHE

    try:
        config = SidecarConfig.model_validate_json(
            Path(config_path).read_text(encoding="utf-8-sig")
        )
    except (OSError, ValueError) as exc:
        raise ValueError(
            f"Cannot load {Path(config_path).name}. Check the sidecar JSON and adapter definitions."
        ) from exc
    _CONFIG_CACHE = config
    _CONFIG_PATH_CACHE = config_path
    _CONFIG_MTIME = mtime
    return config, config_path


def reload_sidecar_config() -> SidecarStatus:
    config, config_path = load_sidecar_config(force=True)
    return get_sidecar_status(config=config, config_path=config_path)


def get_sidecar_status(
    *,
    config: SidecarConfig | None = None,
    config_path: str | None = None,
) -> SidecarStatus:
    if config is None and config_path is None:
        config, config_path = load_sidecar_config()

    if not config:
        target_root = str(_resolve_target_root())
        return SidecarStatus(
            enabled=False,
            config_path=None,
            target_root=target_root,
            target_name=Path(target_root).name,
        )

    target_root = str(_resolve_target_root(config.target.root, config_path=config_path))
    return SidecarStatus(
        enabled=True,
        config_path=config_path,
        target_root=target_root,
        target_name=config.target.name,
        capabilities_count=len(config.capabilities),
        adapter_count=len(config.adapters),
    )


def get_manifest_overrides() -> dict[str, Any]:
    config, _ = load_sidecar_config()
    if not config:
        return {}

    description = config.target.description or f"AAP sidecar for {config.target.name}."
    return {
        "name": config.target.name,
        "description": description,
        "icon": config.target.icon,
        "tags": list(dict.fromkeys([*config.target.tags, "sidecar", "adapter"])),
    }


def get_sidecar_capability_definitions() -> list[dict[str, Any]]:
    config, _ = load_sidecar_config()
    if not config:
        return []

    return [
        {
            "name": capability.name,
            "description": capability.description,
            "parameters": capability.parameters,
            "examples": capability.examples,
            "requires_approval": capability.requires_approval,
        }
        for capability in config.capabilities
    ]


def execute_sidecar_capability(name: str, parameters: dict[str, Any]) -> dict[str, Any]:
    config, config_path = load_sidecar_config()
    if not config:
        return {
            "success": False,
            "error": "No sidecar config found. Create aap.sidecar.json to enable sidecar mode.",
        }

    capability = next((item for item in config.capabilities if item.name == name), None)
    if capability is None:
        return {"success": False, "error": f"Unknown sidecar capability: {name}"}

    adapter = next((item for item in config.adapters if item.name == capability.adapter), None)
    if adapter is None:
        return {
            "success": False,
            "error": f"Adapter '{capability.adapter}' not found for capability '{name}'",
        }

    operation = next(
        (item for item in adapter.operations if item.name == capability.operation), None
    )
    if operation is None:
        return {
            "success": False,
            "error": f"Operation '{capability.operation}' not found on adapter '{adapter.name}'",
        }

    try:
        resolved = parameters or {}
        if adapter.type == "cli":
            return _execute_cli_adapter(config, adapter, operation, resolved, config_path)
        if adapter.type == "http":
            return _execute_http_adapter(adapter, operation, resolved)
        if adapter.type == "filesystem":
            return _execute_filesystem_adapter(config, adapter, operation, resolved, config_path)
        return {"success": False, "error": f"Unsupported adapter type: {adapter.type}"}
    except Exception as exc:
        return {"success": False, "error": str(exc)}


def inspect_repository(root: str | None = None) -> RepositoryInspectionReport:
    repo_root = _resolve_target_root(root)
    if not repo_root.is_dir():
        raise ValueError(f"Repository root is not a directory: {repo_root}")
    files = _collect_files(repo_root)
    package_data = _load_package_sections(repo_root / "package.json")
    requirements = _load_lines_if_exists(repo_root / "requirements.txt")

    ecosystems: list[str] = []
    frameworks: list[str] = []
    entrypoints: list[InspectionEntryPoint] = []
    surfaces: list[InspectionSurface] = []

    file_names = {path.name.lower() for path in files}
    relative_paths = [str(path.relative_to(repo_root)).replace("\\", "/") for path in files]

    if "package.json" in file_names:
        ecosystems.append("node")
        scripts = (package_data or {}).get("scripts", {})
        for script_name, command in scripts.items():
            entrypoints.append(
                InspectionEntryPoint(
                    name=script_name,
                    kind="cli-script",
                    command=str(command),
                    evidence="package.json scripts",
                )
            )
        deps = {
            **(package_data or {}).get("dependencies", {}),
            **(package_data or {}).get("devDependencies", {}),
        }
        frameworks.extend(_detect_node_frameworks(deps))

    if "requirements.txt" in file_names or "pyproject.toml" in file_names:
        ecosystems.append("python")
        frameworks.extend(_detect_python_frameworks(requirements, repo_root / "pyproject.toml"))

    if "cargo.toml" in file_names:
        ecosystems.append("rust")
    if "go.mod" in file_names:
        ecosystems.append("go")
    if "pom.xml" in file_names:
        ecosystems.append("java")

    for candidate in ("app.py", "main.py", "manage.py", "server.py", "Dockerfile", "Procfile"):
        path = repo_root / candidate
        if path.exists():
            entrypoints.append(
                InspectionEntryPoint(
                    name=path.stem if path.suffix else path.name,
                    kind="file",
                    file=str(path.relative_to(repo_root)).replace("\\", "/"),
                    evidence="common entrypoint file",
                )
            )

    has_openapi_spec = bool(
        file_names
        & {
            "openapi.json",
            "swagger.json",
            "openapi.yaml",
            "openapi.yml",
            "swagger.yaml",
            "swagger.yml",
        }
    )
    if has_openapi_spec:
        surfaces.append(
            InspectionSurface(
                type="http",
                evidence="OpenAPI or Swagger description found",
                details={
                    "files": [
                        path
                        for path in relative_paths
                        if "openapi" in path.lower() or "swagger" in path.lower()
                    ]
                },
            )
        )
    elif any(
        name in frameworks for name in ("fastapi", "flask", "django", "express", "nextjs", "nestjs")
    ):
        surfaces.append(
            InspectionSurface(
                type="http",
                evidence="Web framework detected",
                details={"frameworks": sorted(set(frameworks))},
            )
        )

    if entrypoints:
        surfaces.append(
            InspectionSurface(
                type="cli",
                evidence="Runnable scripts or entrypoint files detected",
                details={"count": len(entrypoints)},
            )
        )

    surfaces.append(
        InspectionSurface(
            type="filesystem",
            evidence="Repository contents are available for read-only observation",
            details={"root": str(repo_root)},
        )
    )

    suggested_config = _build_suggested_config(
        root=repo_root,
        package_data=package_data or {},
        ecosystems=ecosystems,
        frameworks=frameworks,
        has_openapi_spec=has_openapi_spec,
    )
    suggested_capabilities = suggested_config.get("capabilities", [])

    return RepositoryInspectionReport(
        root=str(repo_root),
        repo_name=repo_root.name,
        files_inspected=len(files),
        detected_ecosystems=sorted(set(ecosystems)),
        detected_frameworks=sorted(set(frameworks)),
        entrypoints=entrypoints,
        surfaces=surfaces,
        suggested_capabilities=suggested_capabilities,
        suggested_config=suggested_config,
        config_candidates=[
            str((repo_root / candidate).resolve()) for candidate in DEFAULT_CONFIG_FILES
        ],
    )


def write_suggested_config(
    root: str | None = None, output_path: str | None = None
) -> dict[str, Any]:
    return write_inspection_config(inspect_repository(root), output_path)


def write_inspection_config(
    report: RepositoryInspectionReport, output_path: str | None = None
) -> dict[str, Any]:
    """Write the same configuration returned in the inspection report."""
    repo_root = Path(report.root).resolve()
    requested_path = Path(output_path) if output_path else Path(DEFAULT_CONFIG_FILES[0])
    if not requested_path.is_absolute():
        requested_path = repo_root / requested_path
    destination = requested_path.resolve()
    try:
        relative_destination = destination.relative_to(repo_root).as_posix()
    except ValueError as exc:
        raise ValueError(
            "Config output must be one of the default config paths under the repository root"
        ) from exc
    if relative_destination not in DEFAULT_CONFIG_FILES:
        raise ValueError(
            "Config output must be one of the default config paths under the repository root"
        )

    destination.parent.mkdir(parents=True, exist_ok=True)
    config_data = {
        **report.suggested_config,
        "target": {
            **report.suggested_config.get("target", {}),
            "root": os.path.relpath(repo_root, destination.parent),
        },
    }
    with open(destination, "x", encoding="utf-8") as handle:
        json.dump(config_data, handle, indent=2)
        handle.write("\n")
    return {
        "written": True,
        "path": str(destination.resolve()),
        "capabilities_count": len(report.suggested_config.get("capabilities", [])),
    }


def _execute_cli_adapter(
    config: SidecarConfig,
    adapter: SidecarAdapter,
    operation: SidecarOperation,
    parameters: dict[str, Any],
    config_path: str | None,
) -> dict[str, Any]:
    command = _render_value(operation.command, parameters)
    if not command:
        raise ValueError(f"CLI operation '{operation.name}' is missing a command")

    working_directory = _resolve_adapter_working_directory(config, adapter, config_path)
    env = os.environ.copy()
    env.update(_render_value(adapter.env, parameters))
    env.update(_render_value(operation.env, parameters))

    completed = subprocess.run(
        _prepare_cli_command(command),
        cwd=str(working_directory),
        env=env,
        capture_output=True,
        text=True,
        timeout=operation.timeout_seconds,
        shell=False,
    )

    result = {
        "adapter": adapter.name,
        "operation": operation.name,
        "command": command,
        "cwd": str(working_directory),
        "exit_code": completed.returncode,
        "stdout": completed.stdout.strip(),
        "stderr": completed.stderr.strip(),
    }
    if completed.returncode != 0:
        return {
            "success": False,
            "error": f"Command failed with exit code {completed.returncode}",
            "result": result,
        }
    return {"success": True, "result": result}


def _execute_http_adapter(
    adapter: SidecarAdapter,
    operation: SidecarOperation,
    parameters: dict[str, Any],
) -> dict[str, Any]:
    base_url = adapter.base_url.rstrip("/")
    if not base_url:
        raise ValueError(f"HTTP adapter '{adapter.name}' is missing a base_url")

    path = _render_value(operation.path, parameters)
    headers = _render_value({**adapter.headers, **operation.headers}, parameters)

    method = _render_value(operation.method, parameters)
    if isinstance(operation.body, str):
        body_placeholder = re.fullmatch(_PLACEHOLDER_PATTERN, operation.body)
        if body_placeholder and body_placeholder.group(1) not in parameters:
            body = None
        else:
            body = _render_value(operation.body, parameters)
    else:
        body = _render_value(operation.body, parameters)

    response = requests.request(
        method=str(method).upper(),
        url=f"{base_url}/{str(path).lstrip('/')}",
        headers=headers,
        json=body if isinstance(body, (dict, list)) else None,
        data=body if isinstance(body, str) else None,
        timeout=operation.timeout_seconds,
    )

    payload: Any
    try:
        payload = response.json()
    except ValueError:
        payload = response.text

    result = {
        "adapter": adapter.name,
        "operation": operation.name,
        "status_code": response.status_code,
        "response": payload,
    }
    if not response.ok:
        return {
            "success": False,
            "error": f"HTTP request failed with status {response.status_code}",
            "result": result,
        }
    return {"success": True, "result": result}


def _execute_filesystem_adapter(
    config: SidecarConfig,
    adapter: SidecarAdapter,
    operation: SidecarOperation,
    parameters: dict[str, Any],
    config_path: str | None,
) -> dict[str, Any]:
    root = _resolve_adapter_working_directory(config, adapter, config_path)
    raw_path = _render_value(operation.read_path, parameters)
    if not raw_path:
        raise ValueError(f"Filesystem operation '{operation.name}' is missing read_path")

    resolved_root = root.resolve()
    target = (resolved_root / str(raw_path)).resolve()
    try:
        target.relative_to(resolved_root)
    except ValueError:
        raise ValueError("Refusing to read outside the configured filesystem root")
    if not target.exists():
        raise ValueError(f"File not found: {target}")

    content = target.read_text(encoding="utf-8")
    if operation.parse_as == "json":
        parsed = json.loads(content)
    else:
        parsed = content
    return {
        "success": True,
        "result": {
            "adapter": adapter.name,
            "operation": operation.name,
            "path": str(target),
            "content": parsed,
        },
    }


def _render_value(value: Any, parameters: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {key: _render_value(inner, parameters) for key, inner in value.items()}
    if isinstance(value, list):
        return [_render_value(item, parameters) for item in value]
    if isinstance(value, str):
        match = re.fullmatch(_PLACEHOLDER_PATTERN, value)
        if match:
            key = match.group(1)
            if key not in parameters:
                raise ValueError(f"Missing required template parameter '{key}'")
            return parameters[key]
        return _PLACEHOLDER_PATTERN.sub(
            lambda match: _stringify_parameter(match.group(1), parameters), value
        )
    return value


def _resolve_adapter_working_directory(
    config: SidecarConfig,
    adapter: SidecarAdapter,
    config_path: str | None,
) -> Path:
    target_root = _resolve_target_root(config.target.root, config_path=config_path)
    working_directory = Path(adapter.working_directory)
    if not working_directory.is_absolute():
        working_directory = (target_root / working_directory).resolve()
    return working_directory.resolve()


def _prepare_cli_command(command: list[str], *, windows: bool | None = None) -> list[str]:
    """Resolve npm before running generated scripts on Windows."""
    if windows is None:
        windows = os.name == "nt"
    if not windows or not command or Path(command[0]).name.lower() not in {"npm", "npm.cmd"}:
        return command

    npm_command = shutil.which(command[0]) or shutil.which("npm.cmd")
    if npm_command and Path(npm_command).suffix.lower() not in {".cmd", ".bat"}:
        return [npm_command, *command[1:]]
    if not npm_command or any(not re.fullmatch(r"[a-zA-Z0-9_./:@=-]+", arg) for arg in command[1:]):
        raise ValueError("Windows npm requires an installed shim and plain script arguments")
    return [npm_command, *command[1:]]


def _stringify_parameter(name: str, parameters: dict[str, Any]) -> str:
    if name not in parameters:
        raise ValueError(f"Missing required template parameter '{name}'")
    value = parameters[name]
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return str(value)


def _collect_files(root: Path) -> list[Path]:
    collected: list[Path] = []
    for current_root, dir_names, file_names in os.walk(root):
        dir_names[:] = sorted(name for name in dir_names if name not in IGNORED_DIRS)
        for file_name in sorted(file_names):
            collected.append(Path(current_root) / file_name)
            if len(collected) >= MAX_INSPECTED_FILES:
                return collected
    return collected


def _load_package_sections(path: Path) -> dict[str, Any] | None:
    """Keep only object sections, such as scripts and dependencies, from package.json."""
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            return None
        return {key: value for key, value in data.items() if isinstance(value, dict)}
    except (OSError, ValueError):
        return None


def _load_lines_if_exists(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def _detect_node_frameworks(dependencies: dict[str, Any]) -> list[str]:
    matches = {
        "express": "express",
        "next": "nextjs",
        "@nestjs/core": "nestjs",
        "react": "react",
        "vue": "vue",
        "svelte": "svelte",
    }
    return [label for dep, label in matches.items() if dep in dependencies]


def _detect_python_frameworks(requirements: list[str], pyproject_path: Path) -> list[str]:
    joined = "\n".join(requirements).lower()
    if pyproject_path.exists():
        try:
            joined += "\n" + pyproject_path.read_text(encoding="utf-8").lower()
        except Exception:
            pass

    frameworks = []
    for raw, label in (
        ("fastapi", "fastapi"),
        ("flask", "flask"),
        ("django", "django"),
        ("typer", "typer"),
        ("click", "click"),
        ("pytest", "pytest"),
    ):
        if raw in joined:
            frameworks.append(label)
    return frameworks


def _build_suggested_config(
    *,
    root: Path,
    package_data: dict[str, Any],
    ecosystems: list[str],
    frameworks: list[str],
    has_openapi_spec: bool = False,
) -> dict[str, Any]:
    adapters: list[dict[str, Any]] = []
    capabilities: list[dict[str, Any]] = []

    cli_operations: list[dict[str, Any]] = []
    scripts = package_data.get("scripts", {})
    for script_name in ("dev", "start", "test", "lint", "build"):
        if script_name in scripts:
            cli_operations.append(
                {
                    "name": script_name,
                    "description": f"Run the '{script_name}' script from package.json",
                    "command": ["npm", "run", script_name],
                    "timeout_seconds": 300 if script_name in {"test", "build"} else 120,
                }
            )
            capabilities.append(
                {
                    "name": f"npm_{script_name}",
                    "description": f"Run npm script '{script_name}'",
                    "adapter": "repo_cli",
                    "operation": script_name,
                    "parameters": {"type": "object", "properties": {}},
                    "examples": [f"Run the {script_name} script"],
                    "requires_approval": True,
                }
            )

    if "python" in ecosystems and "pytest" in frameworks:
        cli_operations.append(
            {
                "name": "pytest",
                "description": "Run the Python test suite",
                "command": ["pytest"],
                "timeout_seconds": 300,
            }
        )
        capabilities.append(
            {
                "name": "run_pytest",
                "description": "Run pytest in the target repository",
                "adapter": "repo_cli",
                "operation": "pytest",
                "parameters": {"type": "object", "properties": {}},
                "examples": ["Run the Python tests"],
                "requires_approval": True,
            }
        )

    if cli_operations:
        adapters.append(
            {
                "name": "repo_cli",
                "type": "cli",
                "working_directory": ".",
                "operations": cli_operations,
            }
        )

    if has_openapi_spec or any(
        item in frameworks for item in ("fastapi", "flask", "django", "express", "nextjs", "nestjs")
    ):
        adapters.append(
            {
                "name": "local_http",
                "type": "http",
                "base_url": "http://localhost:8000",
                "operations": [
                    {
                        "name": "call_endpoint",
                        "description": "Call an HTTP endpoint on the wrapped app",
                        "method": "{{method}}",
                        "path": "{{path}}",
                        "body": "{{body}}",
                        "timeout_seconds": 60,
                    }
                ],
            }
        )
        capabilities.append(
            {
                "name": "call_http_endpoint",
                "description": "Call an HTTP endpoint exposed by the wrapped app",
                "adapter": "local_http",
                "operation": "call_endpoint",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "method": {"type": "string", "description": "HTTP method like GET or POST"},
                        "path": {"type": "string", "description": "Request path"},
                        "body": {"type": "object", "description": "Optional JSON body"},
                    },
                    "required": ["method", "path"],
                },
                "examples": ["Call GET /health", "POST to /tasks with a JSON payload"],
                "requires_approval": True,
            }
        )

    adapters.append(
        {
            "name": "repo_files",
            "type": "filesystem",
            "working_directory": ".",
            "operations": [
                {
                    "name": "read_file",
                    "description": "Read a file from the repository",
                    "read_path": "{{path}}",
                    "parse_as": "text",
                }
            ],
        }
    )
    capabilities.append(
        {
            "name": "read_repo_file",
            "description": "Read a file from the wrapped repository",
            "adapter": "repo_files",
            "operation": "read_file",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path relative to the repository root",
                    },
                },
                "required": ["path"],
            },
            "examples": ["Read README.md", "Show me the contents of app/main.py"],
            "requires_approval": True,
        }
    )

    return {
        "version": "0.1",
        "target": {
            "name": root.name,
            "description": f"AAP sidecar for the '{root.name}' repository.",
            "root": ".",
            "icon": "🧩",
            "tags": sorted(set(["sidecar", *ecosystems, *frameworks])),
        },
        "adapters": adapters,
        "capabilities": capabilities,
    }

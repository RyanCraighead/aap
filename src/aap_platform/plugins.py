from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from .adapters import (
    AdapterManager,
    GenericProcessAdapter,
    ManifestAdapter,
    WindowsUIAutomationAdapter,
)
from .audit import AuditService
from .db import Database
from .models import (
    AdapterManifest,
    MCPServerConfig,
    PluginRecord,
    PluginSkill,
    RiskLevel,
)

PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
AAP_NAMESPACE = "com.ryancraighead.aap"

_PLUGIN_FIELDS = {
    "$schema",
    "name",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
    "extensions",
}
_PLUGIN_NAME = re.compile(r"^(?!.*(?:--|\.\.))[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$")
_SKILL_NAME = re.compile(r"^(?!.*--)[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
_HEADER_NAME = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_RESERVED_ENV = {"plugin_root", "plugin_data"}


class PluginError(ValueError):
    pass


def _inside(root: Path, candidate: Path) -> bool:
    root = root.resolve()
    candidate = candidate.resolve(strict=False)
    return candidate == root or root in candidate.parents


def _present(path: Path) -> bool:
    return os.path.lexists(path)


def _string_metadata(manifest: dict[str, Any], key: str, errors: list[str]) -> None:
    if key in manifest and not isinstance(manifest[key], str):
        errors.append(f"plugin field {key!r} must be a string")


def _frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        raise PluginError("SKILL.md must begin with YAML frontmatter")
    match = re.match(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n?", text, flags=re.DOTALL)
    if not match:
        raise PluginError("SKILL.md has unterminated YAML frontmatter")
    try:
        metadata = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        raise PluginError(f"SKILL.md frontmatter is invalid YAML: {exc}") from exc
    if not isinstance(metadata, dict):
        raise PluginError("SKILL.md frontmatter must be an object")
    return metadata, text[match.end() :]


class AgentPluginLoader:
    """Conforming Agent Plugins 1.0 loader plus AAP's isolated client extension.

    Portable-manifest failures reject the plugin. Skill, MCP-server, and AAP-extension
    failures use the narrower failure boundaries required by Agent Plugins: the bad
    component is skipped while independently valid components remain available.
    """

    KIND = "plugin"

    def __init__(
        self,
        plugin_dir: Path,
        db: Database,
        adapters: AdapterManager,
        audit: AuditService,
    ) -> None:
        self.plugin_dir = plugin_dir.resolve()
        self.plugin_data_dir = (db.path.parent / "plugin-data").resolve()
        self.plugin_data_dir.mkdir(parents=True, exist_ok=True)
        self.db = db
        self.adapters = adapters
        self.audit = audit
        self.generic_adapter = GenericProcessAdapter()
        self.uia_adapter = WindowsUIAutomationAdapter()

    def scan(self) -> list[PluginRecord]:
        self.plugin_dir.mkdir(parents=True, exist_ok=True)

        previous = {record.id: record for record in self.db.list(self.KIND, PluginRecord)}
        for manifest in self.adapters.manifests():
            if manifest.plugin_id:
                self.adapters.unregister(manifest.id)

        records: list[PluginRecord] = []
        for manifest_path in sorted(self.plugin_dir.glob("*/plugin.json")):
            try:
                record = self.load(manifest_path.parent)
            except PluginError as exc:
                record = PluginRecord(
                    id=manifest_path.parent.name,
                    name=manifest_path.parent.name,
                    root=str(manifest_path.parent.resolve()),
                    schema_uri="",
                    valid=False,
                    errors=[str(exc)],
                )
            records.append(record)

        counts = Counter(record.id for record in records)
        for record in records:
            if counts[record.id] > 1:
                record.valid = False
                record.adapter_manifest = None
                record.errors.append(
                    f"duplicate installed plugin name: {record.id}; package names must be unique"
                )

        seen_ids = {record.id for record in records}
        for record in records:
            self.db.upsert(self.KIND, record.id, record)
            if record.valid and record.adapter_manifest:
                adapter = ManifestAdapter(
                    record.adapter_manifest,
                    generic=self.generic_adapter,
                    uia=self.uia_adapter,
                )
                self.adapters.register(adapter, replace=True)

        for stale_id in set(previous) - seen_ids:
            self.db.delete(self.KIND, stale_id)

        self.audit.record(
            "system",
            "plugins.scan",
            str(self.plugin_dir),
            {
                "plugins": len(records),
                "portable_valid": sum(item.valid for item in records),
                "adapters": sum(item.adapter_manifest is not None for item in records),
                "removed": sorted(set(previous) - seen_ids),
            },
        )
        return records

    def list(self) -> list[PluginRecord]:
        return self.db.list(self.KIND, PluginRecord)

    def get(self, plugin_id: str) -> PluginRecord:
        record = self.db.get(self.KIND, plugin_id, PluginRecord)
        if not record:
            raise PluginError(f"unknown plugin: {plugin_id}")
        return record

    def read_skill(self, plugin_id: str, skill_name: str) -> dict[str, Any]:
        record = self.get(plugin_id)
        skill = next((item for item in record.skills if item.name == skill_name), None)
        if not skill:
            raise PluginError(f"plugin {plugin_id} has no skill {skill_name}")
        root = Path(record.root).resolve()
        path = (root / skill.path).resolve(strict=False)
        if not _inside(root, path) or not path.is_file():
            raise PluginError("skill path is unavailable or outside the plugin root")
        text = path.read_text(encoding="utf-8", errors="strict")
        metadata, body = _frontmatter(text)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if digest != skill.content_sha256:
            raise PluginError("skill changed after plugin scan; rescan before activation")
        self.audit.record(
            "local-user",
            "plugin.skill.activate",
            f"{plugin_id}:{skill_name}",
            {"path": skill.path, "sha256": digest},
        )
        return {
            "plugin_id": plugin_id,
            "skill": skill.model_dump(mode="json"),
            "metadata": metadata,
            "instructions": body.strip(),
        }

    def load(self, root: Path) -> PluginRecord:
        requested_root = root
        root = root.resolve()
        if requested_root.is_symlink() or not _inside(self.plugin_dir, root):
            raise PluginError("plugin root must be a real directory inside the configured plugin directory")
        errors: list[str] = []
        warnings: list[str] = []
        manifest_path = root / "plugin.json"
        if not _inside(root, manifest_path) or not manifest_path.is_file():
            raise PluginError("plugin.json is missing, not a regular file, or outside the plugin root")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise PluginError(f"invalid plugin.json: {exc}") from exc
        if not isinstance(manifest, dict):
            raise PluginError("plugin.json must contain a top-level object")

        sanitized = self._validate_manifest(manifest, errors, warnings)
        schema = sanitized.get("$schema", "")
        name = sanitized.get("name") if isinstance(sanitized.get("name"), str) else root.name
        if errors:
            return PluginRecord(
                id=str(name),
                name=str(name),
                root=str(root),
                schema_uri=str(schema),
                version=sanitized.get("version") if isinstance(sanitized.get("version"), str) else None,
                description=(
                    sanitized.get("description")
                    if isinstance(sanitized.get("description"), str)
                    else ""
                ),
                valid=False,
                errors=errors,
                warnings=warnings,
            )

        plugin_id = str(name)
        skills = self._load_skills(root, warnings)
        mcp_servers = self._load_mcp(root, schema, warnings)
        adapter_manifest = self._load_aap_extension(
            root, sanitized, plugin_id, warnings
        )

        return PluginRecord(
            id=plugin_id,
            name=plugin_id,
            root=str(root),
            schema_uri=str(schema),
            version=sanitized.get("version"),
            description=str(sanitized.get("description") or ""),
            skills=skills,
            mcp_servers=mcp_servers,
            adapter_manifest=adapter_manifest,
            valid=True,
            errors=[],
            warnings=warnings,
        )

    @staticmethod
    def _validate_manifest(
        manifest: dict[str, Any], errors: list[str], warnings: list[str]
    ) -> dict[str, Any]:
        unknown = sorted(set(manifest) - _PLUGIN_FIELDS)
        for field in unknown:
            warnings.append(f"ignored unknown plugin.json field: {field}")
        sanitized = {key: value for key, value in manifest.items() if key in _PLUGIN_FIELDS}

        schema = sanitized.get("$schema")
        if schema != PLUGIN_SCHEMA:
            errors.append(f"unsupported plugin schema: {schema or 'missing'}")

        name = sanitized.get("name")
        if not isinstance(name, str):
            errors.append("plugin name is required and must be a string")
        elif not (1 <= len(name) <= 64) or not _PLUGIN_NAME.fullmatch(name):
            errors.append(
                "plugin name must be 1-64 lowercase alphanumeric, hyphen, or period characters; "
                "start/end alphanumeric; and contain no '--' or '..'"
            )

        for key in ("version", "description", "homepage", "repository", "license"):
            _string_metadata(sanitized, key, errors)

        if "keywords" in sanitized:
            keywords = sanitized["keywords"]
            if not isinstance(keywords, list) or not all(isinstance(item, str) for item in keywords):
                errors.append("plugin field 'keywords' must be an array of strings")

        if "author" in sanitized:
            author = sanitized["author"]
            if not isinstance(author, dict):
                errors.append("plugin field 'author' must be an object")
            else:
                unknown_author = sorted(set(author) - {"name", "email", "url"})
                if unknown_author:
                    errors.append(f"plugin author contains unknown fields: {unknown_author}")
                if any(not isinstance(value, str) for value in author.values()):
                    errors.append("plugin author values must all be strings")

        extensions = sanitized.get("extensions")
        if extensions is not None and not isinstance(extensions, dict):
            warnings.append("ignored non-object plugin 'extensions' field")
            sanitized["extensions"] = {}
        return sanitized

    def _load_skills(self, root: Path, warnings: list[str]) -> list[PluginSkill]:
        skills_dir = root / "skills"
        if not _present(skills_dir):
            return []
        if not _inside(root, skills_dir) or not skills_dir.is_dir():
            warnings.append("disabled skills component: skills/ is not a contained directory")
            return []

        skills: list[PluginSkill] = []
        for child in sorted(skills_dir.iterdir(), key=lambda path: path.name.casefold()):
            if not child.is_dir():
                continue
            if not _inside(root, child):
                warnings.append(f"skipped skill {child.name}: directory escapes the plugin root")
                continue
            skill_file = child / "SKILL.md"
            if not _inside(root, skill_file) or not skill_file.is_file():
                continue
            try:
                text = skill_file.read_text(encoding="utf-8", errors="strict")
                metadata, _ = _frontmatter(text)
                skill = self._validate_skill(root, child, skill_file, text, metadata)
            except (OSError, UnicodeError, PluginError) as exc:
                warnings.append(f"skipped skill {child.name}: {exc}")
                continue
            skills.append(skill)
        return skills

    @staticmethod
    def _validate_skill(
        root: Path,
        skill_dir: Path,
        skill_file: Path,
        text: str,
        metadata: dict[str, Any],
    ) -> PluginSkill:
        name = metadata.get("name")
        description = metadata.get("description")
        if not isinstance(name, str) or not (1 <= len(name) <= 64) or not _SKILL_NAME.fullmatch(name):
            raise PluginError("name must conform to the Agent Skills naming constraints")
        if name != skill_dir.name:
            raise PluginError("name must match the parent directory")
        if not isinstance(description, str) or not (1 <= len(description) <= 1024):
            raise PluginError("description must be a non-empty string of at most 1024 characters")
        license_value = metadata.get("license")
        compatibility = metadata.get("compatibility")
        allowed_tools = metadata.get("allowed-tools")
        extra_metadata = metadata.get("metadata", {})
        if license_value is not None and not isinstance(license_value, str):
            raise PluginError("license must be a string")
        if compatibility is not None and (
            not isinstance(compatibility, str) or len(compatibility) > 500
        ):
            raise PluginError("compatibility must be a string of at most 500 characters")
        if allowed_tools is not None and not isinstance(allowed_tools, str):
            raise PluginError("allowed-tools must be a string")
        if not isinstance(extra_metadata, dict):
            raise PluginError("metadata must be an object")
        return PluginSkill(
            name=name,
            path=str(skill_file.relative_to(root)).replace("\\", "/"),
            description=description,
            license=license_value,
            compatibility=compatibility,
            allowed_tools=allowed_tools,
            metadata=extra_metadata,
            content_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        )

    def _load_mcp(
        self, root: Path, plugin_schema: str, warnings: list[str]
    ) -> list[MCPServerConfig]:
        path = root / "mcp.json"
        if not _present(path):
            return []
        if not _inside(root, path) or not path.is_file():
            warnings.append("disabled MCP component: mcp.json is not a contained regular file")
            return []
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            warnings.append(f"disabled MCP component: invalid mcp.json: {exc}")
            return []
        if not isinstance(payload, dict):
            warnings.append("disabled MCP component: mcp.json must contain an object")
            return []
        if set(payload) != {"$schema", "mcpServers"}:
            warnings.append(
                "disabled MCP component: mcp.json requires only '$schema' and 'mcpServers'"
            )
            return []
        if payload.get("$schema") != MCP_SCHEMA or plugin_schema != PLUGIN_SCHEMA:
            warnings.append("disabled MCP component: unsupported or mismatched schema version")
            return []
        servers = payload.get("mcpServers")
        if not isinstance(servers, dict):
            warnings.append("disabled MCP component: mcpServers must be an object")
            return []

        records: list[MCPServerConfig] = []
        for server_name, config in servers.items():
            try:
                records.append(self._validate_mcp_server(root, server_name, config))
            except PluginError as exc:
                warnings.append(f"skipped MCP server {server_name}: {exc}")
        return records

    def _validate_mcp_server(self, root: Path, name: str, config: Any) -> MCPServerConfig:
        if not isinstance(name, str):
            raise PluginError("server name must be a string")
        if not isinstance(config, dict):
            raise PluginError("configuration must be an object")
        transport = config.get("type")
        if transport == "stdio":
            self._validate_stdio_server(root, config)
        elif transport in {"streamable-http", "sse"}:
            self._validate_http_server(config)
        else:
            raise PluginError(f"unsupported transport: {transport}")
        return MCPServerConfig(name=name, type=transport, config=config)

    def _validate_stdio_server(self, root: Path, config: dict[str, Any]) -> None:
        unknown = set(config) - {"type", "command", "args", "env", "cwd"}
        if unknown:
            raise PluginError(f"unknown stdio fields: {sorted(unknown)}")
        command = config.get("command")
        if not isinstance(command, str) or not command:
            raise PluginError("stdio command is required")
        if command.startswith("./"):
            command_path = root / command[2:]
            if not _inside(root, command_path):
                raise PluginError("command escapes the plugin root")
            if not command_path.is_file():
                raise PluginError("plugin-relative command must name a contained regular file")
        elif "/" in command or "\\" in command or Path(command).is_absolute():
            raise PluginError("command must be a bare executable name or a './' plugin-relative path")

        args = config.get("args", [])
        if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
            raise PluginError("args must be an array of strings")
        env = config.get("env", {})
        if not isinstance(env, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in env.items()
        ):
            raise PluginError("env must be an object of string values")
        if {key.casefold() for key in env} & _RESERVED_ENV:
            raise PluginError("reserved PLUGIN_ROOT/PLUGIN_DATA variables cannot be overridden")

        cwd = config.get("cwd")
        if cwd is not None:
            if not isinstance(cwd, str):
                raise PluginError("cwd must be a string")
            self._validate_cwd(root, cwd)

    def _validate_cwd(self, root: Path, cwd: str) -> None:
        plugin_data = (self.plugin_data_dir / root.name).resolve()
        if cwd.startswith("./"):
            candidate = root / cwd[2:]
            if not _inside(root, candidate):
                raise PluginError("cwd escapes the plugin root")
            return
        if cwd == "${PLUGIN_ROOT}" or cwd.startswith("${PLUGIN_ROOT}/"):
            suffix = cwd.removeprefix("${PLUGIN_ROOT}").lstrip("/")
            candidate = root / suffix
            if not _inside(root, candidate):
                raise PluginError("cwd escapes PLUGIN_ROOT")
            return
        if cwd == "${PLUGIN_DATA}" or cwd.startswith("${PLUGIN_DATA}/"):
            suffix = cwd.removeprefix("${PLUGIN_DATA}").lstrip("/")
            candidate = plugin_data / suffix
            if not _inside(plugin_data, candidate):
                raise PluginError("cwd escapes PLUGIN_DATA")
            return
        raise PluginError(
            "cwd must begin './', '${PLUGIN_ROOT}', or '${PLUGIN_DATA}'"
        )

    @staticmethod
    def _validate_http_server(config: dict[str, Any]) -> None:
        unknown = set(config) - {"type", "url", "headers"}
        if unknown:
            raise PluginError(f"unknown HTTP fields: {sorted(unknown)}")
        url = config.get("url")
        if not isinstance(url, str) or not url:
            raise PluginError("HTTP MCP server URL is required")
        try:
            parsed = urlsplit(url)
            _ = parsed.port
        except ValueError as exc:
            raise PluginError(f"HTTP MCP server URL is invalid: {exc}") from exc
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
            raise PluginError("URL must be an absolute HTTP or HTTPS URL")
        if parsed.username is not None or parsed.password is not None:
            raise PluginError("URL must not contain user information")
        if parsed.fragment:
            raise PluginError("URL must not contain a fragment")
        if parsed.scheme == "http" and not AgentPluginLoader._loopback_host(parsed.hostname):
            raise PluginError("non-loopback MCP endpoints must use HTTPS")

        headers = config.get("headers", {})
        if not isinstance(headers, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in headers.items()
        ):
            raise PluginError("headers must be an object of string values")
        folded: set[str] = set()
        for key, value in headers.items():
            if not _HEADER_NAME.fullmatch(key):
                raise PluginError(f"invalid HTTP header name: {key!r}")
            canonical = key.casefold()
            if canonical in folded:
                raise PluginError(f"duplicate HTTP header name under case folding: {key}")
            folded.add(canonical)
            if any(character in value for character in ("\r", "\n", "\x00")):
                raise PluginError(f"invalid HTTP header value for {key}")

    @staticmethod
    def _loopback_host(host: str) -> bool:
        if host == "localhost":
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    def _load_aap_extension(
        self,
        root: Path,
        manifest: dict[str, Any],
        plugin_id: str,
        warnings: list[str],
    ) -> AdapterManifest | None:
        extensions = manifest.get("extensions", {})
        extension = extensions.get(AAP_NAMESPACE) if isinstance(extensions, dict) else None
        if extension is not None and not isinstance(extension, dict):
            warnings.append("disabled AAP extension: namespace value must be an object")
            return None
        extension = extension or {}
        unknown = set(extension) - {"adapter"}
        if unknown:
            warnings.append(f"AAP extension ignored unknown fields: {sorted(unknown)}")

        adapter_relative = extension.get("adapter", f"{AAP_NAMESPACE}/adapter.json")
        if not isinstance(adapter_relative, str) or not adapter_relative:
            warnings.append("disabled AAP extension: adapter path must be a string")
            return None
        normalized = adapter_relative.replace("\\", "/").removeprefix("./")
        if not normalized.startswith(f"{AAP_NAMESPACE}/"):
            warnings.append(
                f"disabled AAP extension: adapter must live under {AAP_NAMESPACE}/"
            )
            return None
        path = root / normalized
        if not _present(path):
            return None
        if not _inside(root, path) or not path.is_file():
            warnings.append("disabled AAP extension: adapter manifest escapes the plugin root")
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise PluginError("adapter manifest must contain an object")
            payload.setdefault("plugin_id", plugin_id)
            if payload.get("plugin_id") != plugin_id:
                raise PluginError("adapter plugin_id must match plugin name")
            adapter = AdapterManifest.model_validate(payload)
        except Exception as exc:
            warnings.append(f"disabled AAP extension: invalid adapter manifest: {exc}")
            return None
        for capability in adapter.capabilities:
            if not capability.requires_grant:
                warnings.append(
                    f"disabled AAP extension: capability {capability.id} must require a grant"
                )
                return None
            if capability.operation in {"uia.invoke", "uia.set_value"} and capability.risk == RiskLevel.READ:
                warnings.append(
                    f"disabled AAP extension: write operation {capability.operation} cannot be labeled read-only"
                )
                return None

        supported = {"generic.inspect", "uia.snapshot", "uia.invoke", "uia.set_value"}
        unsupported = sorted(
            capability.operation
            for capability in adapter.capabilities
            if capability.operation not in supported
        )
        if unsupported:
            warnings.append(
                "AAP adapter declares operations unsupported by the safe manifest runtime: "
                + ", ".join(unsupported)
            )
        return adapter

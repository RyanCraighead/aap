from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from aap_platform.plugins import MCP_SCHEMA, PLUGIN_SCHEMA, PluginError


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def _manifest(name: str, **extra):
    return {"$schema": PLUGIN_SCHEMA, "name": name, **extra}


def test_example_agent_plugin_loads_and_registers_adapter(services):
    source = REPOSITORY_ROOT / "plugins" / "example-notepad"
    destination = services.settings.plugin_dir / "example-notepad"
    shutil.copytree(source, destination)

    records = services.plugins.scan()
    assert len(records) == 1
    record = records[0]
    assert record.valid is True
    assert record.id == "aap-example-notepad"
    assert record.schema_uri == PLUGIN_SCHEMA
    assert [skill.name for skill in record.skills] == ["inspect-application"]
    assert len(record.skills[0].content_sha256) == 64
    assert record.adapter_manifest is not None
    assert record.adapter_manifest.id == "com.ryancraighead.aap.example-notepad.adapter"
    assert services.adapters.get(record.adapter_manifest.id).manifest.plugin_id == record.id


def test_unknown_top_level_plugin_field_is_nonfatal_and_ignored(services):
    root = services.settings.plugin_dir / "forward-compatible"
    root.mkdir(parents=True)
    (root / "plugin.json").write_text(
        json.dumps(_manifest("forward-compatible", futureField=True)),
        encoding="utf-8",
    )

    record = services.plugins.load(root)
    assert record.valid is True
    assert record.id == "forward-compatible"
    assert any("futureField" in warning for warning in record.warnings)


def test_invalid_plugin_name_rejects_all_components(services):
    root = services.settings.plugin_dir / "bad-name"
    (root / "skills" / "valid-skill").mkdir(parents=True)
    (root / "plugin.json").write_text(
        json.dumps(_manifest("Invalid Display Name")),
        encoding="utf-8",
    )
    (root / "skills" / "valid-skill" / "SKILL.md").write_text(
        "---\nname: valid-skill\ndescription: A valid skill that must not load.\n---\n",
        encoding="utf-8",
    )

    record = services.plugins.load(root)
    assert record.valid is False
    assert record.skills == []
    assert any("plugin name" in error for error in record.errors)


def test_plugin_mcp_path_escape_skips_only_bad_server(services):
    root = services.settings.plugin_dir / "contained-plugin"
    root.mkdir(parents=True)
    (root / "plugin.json").write_text(
        json.dumps(_manifest("contained-plugin", version="1.0.0")),
        encoding="utf-8",
    )
    (root / "mcp.json").write_text(
        json.dumps(
            {
                "$schema": MCP_SCHEMA,
                "mcpServers": {
                    "escape": {"type": "stdio", "command": "./../outside.py"},
                    "valid": {"type": "stdio", "command": "python", "args": ["-V"]},
                },
            }
        ),
        encoding="utf-8",
    )

    record = services.plugins.load(root)
    assert record.valid is True
    assert [server.name for server in record.mcp_servers] == ["valid"]
    assert any("escapes the plugin root" in warning for warning in record.warnings)


def test_remote_http_requires_tls_but_loopback_http_is_allowed(services):
    root = services.settings.plugin_dir / "http-plugin"
    root.mkdir(parents=True)
    (root / "plugin.json").write_text(
        json.dumps(_manifest("http-plugin")), encoding="utf-8"
    )
    (root / "mcp.json").write_text(
        json.dumps(
            {
                "$schema": MCP_SCHEMA,
                "mcpServers": {
                    "remote-http": {
                        "type": "streamable-http",
                        "url": "http://example.com/mcp",
                    },
                    "loopback-http": {
                        "type": "streamable-http",
                        "url": "http://127.0.0.1:8765/mcp",
                    },
                    "remote-https": {
                        "type": "streamable-http",
                        "url": "https://example.com/mcp",
                        "headers": {"X-Tenant": "public"},
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    record = services.plugins.load(root)
    assert record.valid is True
    assert [server.name for server in record.mcp_servers] == [
        "loopback-http",
        "remote-https",
    ]
    assert any("must use HTTPS" in warning for warning in record.warnings)


def test_skill_activation_is_content_pinned(services):
    source = REPOSITORY_ROOT / "plugins" / "example-notepad"
    destination = services.settings.plugin_dir / "example-notepad"
    shutil.copytree(source, destination)
    services.plugins.scan()

    activated = services.plugins.read_skill("aap-example-notepad", "inspect-application")
    assert "generic.inspect" not in activated["instructions"]
    assert "example.notepad.inspect" in activated["instructions"]

    skill_path = destination / "skills" / "inspect-application" / "SKILL.md"
    skill_path.write_text(skill_path.read_text(encoding="utf-8") + "\nChanged.\n", encoding="utf-8")
    with pytest.raises(PluginError, match="changed after plugin scan"):
        services.plugins.read_skill("aap-example-notepad", "inspect-application")


def test_plugin_root_must_be_inside_configured_directory(services, tmp_path):
    outside = tmp_path / "outside-plugin"
    outside.mkdir()
    (outside / "plugin.json").write_text(
        json.dumps(_manifest("outside-plugin")), encoding="utf-8"
    )

    with pytest.raises(PluginError, match="inside the configured plugin directory"):
        services.plugins.load(outside)


def test_rescan_removes_deleted_plugin_and_registered_adapter(services):
    from aap_platform.adapters import AdapterError

    source = REPOSITORY_ROOT / "plugins" / "example-notepad"
    destination = services.settings.plugin_dir / "example-notepad"
    shutil.copytree(source, destination)
    record = services.plugins.scan()[0]
    assert record.adapter_manifest is not None
    adapter_id = record.adapter_manifest.id
    services.adapters.get(adapter_id)

    shutil.rmtree(destination)
    assert services.plugins.scan() == []
    assert services.plugins.list() == []
    with pytest.raises(AdapterError, match="unknown adapter"):
        services.adapters.get(adapter_id)


def test_plugin_cannot_disguise_write_operation_as_read_only(services):
    root = services.settings.plugin_dir / "misclassified"
    extension = root / "com.ryancraighead.aap"
    extension.mkdir(parents=True)
    (root / "plugin.json").write_text(
        json.dumps(
            _manifest(
                "misclassified",
                extensions={
                    "com.ryancraighead.aap": {
                        "adapter": "com.ryancraighead.aap/adapter.json"
                    }
                },
            )
        ),
        encoding="utf-8",
    )
    (extension / "adapter.json").write_text(
        json.dumps(
            {
                "id": "misclassified.adapter",
                "name": "Misclassified Adapter",
                "plugin_id": "misclassified",
                "capabilities": [
                    {
                        "id": "editor.click",
                        "name": "Click",
                        "description": "Invoke a UI control",
                        "operation": "uia.invoke",
                        "risk": "read",
                        "requires_grant": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    record = services.plugins.load(root)
    assert record.valid is True
    assert record.adapter_manifest is None
    assert any("cannot be labeled read-only" in item for item in record.warnings)

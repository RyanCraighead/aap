import json

import pytest

from app import sidecar


def test_generated_http_capability_renders_get_and_post(monkeypatch, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("fastapi\n", encoding="utf-8")

    report = sidecar.inspect_repository(str(repo))
    adapter_data = next(
        item for item in report.suggested_config["adapters"] if item["type"] == "http"
    )
    adapter = sidecar.SidecarAdapter.model_validate(adapter_data)
    operation = adapter.operations[0]
    calls = []

    class Response:
        ok = True
        status_code = 200
        text = "ok"

        def json(self):
            return {"ok": True}

    def request(**kwargs):
        calls.append(kwargs)
        return Response()

    monkeypatch.setattr(sidecar.requests, "request", request)

    get_result = sidecar._execute_http_adapter(
        adapter, operation, {"method": "GET", "path": "/health"}
    )
    post_result = sidecar._execute_http_adapter(
        adapter,
        operation,
        {"method": "POST", "path": "/tasks", "body": {"title": "new"}},
    )

    assert get_result["success"] is True
    assert post_result["success"] is True
    assert calls[0]["method"] == "GET"
    assert calls[0]["url"] == "http://localhost:8000/health"
    assert calls[0]["json"] is None
    assert calls[1]["method"] == "POST"
    assert calls[1]["url"] == "http://localhost:8000/tasks"
    assert calls[1]["json"] == {"title": "new"}


def test_openapi_only_repository_suggests_http_adapter(tmp_path):
    repo = tmp_path / "openapi-repo"
    repo.mkdir()
    (repo / "openapi.yaml").write_text("openapi: 3.0.0\n", encoding="utf-8")

    report = sidecar.inspect_repository(str(repo))

    assert any(item["type"] == "http" for item in report.suggested_config["adapters"])
    assert any(item["name"] == "call_http_endpoint" for item in report.suggested_capabilities)


def test_inspector_rejects_nonexistent_root(tmp_path):
    with pytest.raises(ValueError, match="not a directory"):
        sidecar.inspect_repository(str(tmp_path / "missing"))


def test_config_write_accepts_only_default_paths_under_root(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside.json"

    with pytest.raises(ValueError, match="default config paths"):
        sidecar.write_suggested_config(str(repo), str(outside))
    with pytest.raises(ValueError, match="default config paths"):
        sidecar.write_suggested_config(str(repo), "custom.json")

    assert not outside.exists()
    assert not (repo / "custom.json").exists()


def test_config_write_uses_repo_root_for_dot_aap_and_refuses_overwrite(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    result = sidecar.write_suggested_config(str(repo), ".aap/sidecar.json")
    config_path = result["path"]
    data = json.loads((repo / ".aap" / "sidecar.json").read_text(encoding="utf-8"))
    config = sidecar.SidecarConfig.model_validate(data)

    assert config.target.root == ".."
    assert (
        sidecar._resolve_target_root(config.target.root, config_path=config_path) == repo.resolve()
    )
    with pytest.raises(FileExistsError):
        sidecar.write_suggested_config(str(repo), ".aap/sidecar.json")


def test_filesystem_adapter_rejects_sibling_with_root_prefix(tmp_path):
    repo = tmp_path / "repo"
    sibling = tmp_path / "repo-secret"
    repo.mkdir()
    sibling.mkdir()
    (sibling / "secret.txt").write_text("outside", encoding="utf-8")
    config = sidecar.SidecarConfig(target={"root": str(repo)})
    adapter = sidecar.SidecarAdapter(name="files", type="filesystem")
    operation = sidecar.SidecarOperation(name="read", read_path="../repo-secret/secret.txt")

    with pytest.raises(ValueError, match="outside the configured filesystem root"):
        sidecar._execute_filesystem_adapter(config, adapter, operation, {}, None)


def test_windows_npm_command_resolves_npm_shim(monkeypatch):
    npm_shim = r"C:\Program Files\nodejs\npm.cmd"
    monkeypatch.setattr(
        sidecar.shutil, "which", lambda name: npm_shim if name in {"npm", "npm.cmd"} else None
    )

    command = sidecar._prepare_cli_command(["npm", "run", "test"], windows=True)

    assert command == [npm_shim, "run", "test"]


def test_windows_npm_executable_runs_directly(monkeypatch):
    npm_exe = r"C:\Program Files\nodejs\npm.exe"
    monkeypatch.setattr(sidecar.shutil, "which", lambda name: npm_exe if name == "npm" else None)

    command = sidecar._prepare_cli_command(["npm", "run", "test"], windows=True)

    assert command == [npm_exe, "run", "test"]


def test_inspector_ignores_caches_and_malformed_metadata(tmp_path):
    (tmp_path / "package.json").write_text('{"scripts":null,"dependencies":[]}', encoding="utf-8")
    for name in (".pytest_cache", ".ruff_cache"):
        cache = tmp_path / name
        cache.mkdir()
        (cache / "swagger.json").write_text("{}", encoding="utf-8")
    report = sidecar.inspect_repository(str(tmp_path))
    assert report.files_inspected == 1
    assert not any(item["type"] == "http" for item in report.suggested_config["adapters"])

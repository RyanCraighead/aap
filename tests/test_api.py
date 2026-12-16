"""Protocol regressions using the real HTTP routes and isolated, offline state."""

from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
from fastapi.testclient import TestClient

from app import agent, runtime
from app.app import app

PEER = {"from_agent_id": "p1", "from_name": "Notes", "from_base_url": "http://localhost:8001"}
ACTION = {
    "from_agent_id": "p1",
    "from_name": "Notes",
    "tool": "hello",
    "parameters": {"name": "Kim"},
}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, "PEERS", {})
    for name in (
        "PERMISSION_RULES",
        "CONVERSATIONS",
        "PENDING_REQUESTS",
        "SHARED_MEMORY",
        "DISCOVERED_AGENTS",
    ):
        monkeypatch.setattr(agent, name, {})
    monkeypatch.setattr(agent, "DISCOVERY_ENABLED", False)
    monkeypatch.setattr(agent, "LLM_API_KEY", None)
    monkeypatch.delenv("AAP_SIDECAR_CONFIG", raising=False)
    monkeypatch.setenv("AAP_TARGET_ROOT", str(tmp_path))
    with TestClient(app) as client:
        yield client


def decide(client, response, approved=True):
    return client.post(
        "/agent/approve", json={"request_id": response["request_id"], "approved": approved}
    ).json()


def test_console_and_manifest(client):
    assert client.get("/").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/agent/missing").status_code == 404
    manifest = client.get("/.well-known/agent.json").json()
    status = client.get("/agent/status").json()
    assert manifest["base_url"] == "http://testserver"
    assert status["capabilities_count"] == len(manifest["capabilities"])
    assert not status["chat_enabled"]
    assert client.post("/agent/chat", json={"message": "hi"}).status_code == 400
    assert client.post("/agent/discover/broadcast").status_code == 409
    assert client.post("/agent/execute", json={"tool": "hello"}).json()["result"] == {
        "message": "Hello, World!"
    }
    assert not client.post("/agent/execute", json={"tool": "unknown"}).json()["success"]


def test_peer_approval_is_single_use(client):
    assert client.post("/agent/request", json=ACTION).json()["status"] == "denied"
    client.post("/agent/introduce", json=PEER).raise_for_status()
    pending = client.post("/agent/request", json=ACTION).json()
    assert pending["status"] == "pending"
    duplicate = dict(ACTION, request_id=pending["request_id"], parameters={"name": "Other"})
    assert client.post("/agent/request", json=duplicate).json()["status"] == "denied"
    assert decide(client, pending)["result"]["message"] == "Hello, Kim!"
    assert decide(client, pending)["status"] == "expired"
    assert client.get("/agent/requests/pending").json()["requests"] == []


def test_tool_policy_and_mandatory_review(client, tmp_path):
    client.post("/agent/introduce", json=PEER).raise_for_status()
    policy = {"peer_agent_id": "p1", "level": "tools_only", "allowed_tools": ["hello"]}
    client.post("/agent/permissions", json=policy).raise_for_status()
    assert client.post("/agent/request", json=ACTION).json()["status"] == "approved"
    assert (
        client.post("/agent/execute", json={"tool": "get_app_info", "sender": "p1"}).json()[
            "status"
        ]
        == "pending"
    )
    client.post("/agent/permissions", json=dict(policy, level="auto_approve")).raise_for_status()
    write = {"tool": "write_sidecar_config", "parameters": {"root": str(tmp_path)}}
    request = client.post("/agent/request", json={**ACTION, **write}).json()
    assert request["status"] == "pending"
    assert decide(client, request, False)["status"] == "denied"
    local = client.post("/agent/execute", json=write).json()
    assert not (tmp_path / "aap.sidecar.json").exists()
    assert decide(client, local)["status"] == "approved"
    assert (tmp_path / "aap.sidecar.json").is_file()
    assert client.get("/sidecar/status").json()["enabled"]
    assert client.post("/sidecar/inspect", json={"write_config": True}).status_code == 409


def test_disconnect_invalidates_pending_requests(client):
    client.post("/agent/introduce", json=PEER).raise_for_status()
    pending = client.post("/agent/request", json=ACTION).json()
    client.post("/agent/peers/unregister?agent_id=p1").raise_for_status()
    assert decide(client, pending)["status"] == "expired"


def test_missing_peer_fails_honestly(client):
    req = {"tool": "send_to_peer", "parameters": {"peer_name": "Missing", "message": "Hello"}}
    decision = decide(client, client.post("/agent/execute", json=req).json())
    assert decision["status"] == "denied"
    assert "No peer" in decision["message"]


def test_registration_sends_callback_url(client, monkeypatch):
    remote = Mock()
    remote.json.return_value = dict(
        accepted=True, agent_id="remote", name="Notes", relationship="peer"
    )
    post = Mock(return_value=remote)
    monkeypatch.setattr(requests, "post", post)
    result = client.post("/agent/peers/register", json={"base_url": "http://localhost:8001"})
    assert result.json()["registered"]
    assert post.call_args.kwargs["json"]["from_base_url"] == "http://testserver/"


def test_validation_and_remote_errors(client, monkeypatch):
    assert (
        client.post("/agent/permissions", json={"peer_agent_id": "p1", "level": "typo"}).status_code
        == 422
    )
    assert client.post("/agent/peers/register", json={"base_url": "broken"}).status_code == 422
    monkeypatch.setattr(requests, "get", Mock(side_effect=requests.ConnectionError()))
    assert (
        client.post(
            "/agent/introduce-peers",
            params={"peer_a_url": "http://localhost:8001", "peer_b_url": "http://localhost:8002"},
        ).status_code
        == 502
    )


def test_expired_utc_memory_is_removed_from_counts(client):
    client.post("/agent/introduce", json=PEER).raise_for_status()
    memory = dict(
        key="note",
        value="archived",
        source_agent_id="p1",
        timestamp="2001-01-01T00:00:00Z",
        ttl_seconds=1,
    )
    assert (
        client.post("/agent/memory", json={"sender": "p1", "entries": [memory]}).json()["accepted"]
        == 1
    )
    assert client.get("/agent/status").json()["shared_memories"] == 0
    assert client.get("/agent/memory").json()["entries"] == []


@pytest.mark.parametrize("provider", ["openai", "cerebras"])
def test_chat_defers_protected_actions(client, monkeypatch, provider):
    monkeypatch.setattr(agent, "LLM_API_KEY", "test-key")
    monkeypatch.setattr(agent, "LLM_PROVIDER", provider)
    monkeypatch.setattr(agent, "LLM_MODEL", "test-model")
    response = Mock()
    response.json.side_effect = [
        {
            "choices": [
                {"message": {"content": '```tool\n{"tool":"reload_sidecar","parameters":{}}\n```'}}
            ]
        },
        {"choices": [{"message": {"content": "Awaiting approval"}}]},
    ]
    post = Mock(return_value=response)
    monkeypatch.setattr(requests, "post", post)
    answer = client.post("/agent/chat", json={"message": "Reload"}).json()
    assert post.call_args.args[0] == agent.CHAT_ENDPOINTS[provider]
    assert answer["actions_taken"][0]["result"]["status"] == "pending"
    assert len(client.get("/agent/requests/pending").json()["requests"]) == 1


def test_example_sidecar_end_to_end(client, monkeypatch):
    example = Path(__file__).resolve().parents[1] / "examples" / "aap.sidecar.example.json"
    monkeypatch.setenv("AAP_SIDECAR_CONFIG", str(example))
    manifest = client.get("/.well-known/agent.json").json()
    assert manifest["name"] == "AAP demo service"
    assert "read_repo_file" in [cap["name"] for cap in manifest["capabilities"]]
    action = client.post(
        "/agent/execute", json={"tool": "read_repo_file", "parameters": {"path": "README.md"}}
    ).json()
    assert action["status"] == "pending"
    result = decide(client, action)
    assert result["status"] == "approved"
    assert result["result"]["content"].startswith("# ")


def test_bad_config_is_reported_without_leaking_contents(client, tmp_path):
    (tmp_path / "aap.sidecar.json").write_text('{"adapters":"private-value"}', encoding="utf-8")
    response = client.post("/sidecar/reload")
    assert response.status_code == 400
    assert "private-value" not in response.text


def test_real_peer_request_reports_remote_denial(client, monkeypatch):
    client.post("/agent/introduce", json=PEER).raise_for_status()
    remote = Mock()
    remote.json.return_value = dict(
        request_id="remote", status="denied", message="Declined by Notes"
    )
    post = Mock(return_value=remote)
    monkeypatch.setattr(requests, "post", post)
    req = {"tool": "request_peer_action", "parameters": {"peer_name": "Notes", "tool": "hello"}}
    pending = client.post("/agent/execute", json=req).json()
    post.assert_not_called()
    result = decide(client, pending)
    assert post.call_args.args[0] == "http://localhost:8001/agent/request"
    assert result["status"] == "denied"
    assert result["message"] == "Declined by Notes"


def test_chat_keeps_action_status_when_summary_fails(client, monkeypatch):
    completion = Mock(
        side_effect=[
            '```tool\n{"tool":"reload_sidecar","parameters":{}}\n```',
            RuntimeError("Provider unavailable"),
        ]
    )
    monkeypatch.setattr(agent, "_llm_chat", completion)
    response = client.post("/agent/chat", json={"message": "Reload"})
    assert response.status_code == 200
    assert response.json()["actions_taken"][0]["result"]["status"] == "pending"
    assert len(client.get("/agent/requests/pending").json()["requests"]) == 1

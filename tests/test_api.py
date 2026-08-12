from __future__ import annotations

import subprocess
import sys
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from aap_platform.app import create_app


def mutation_headers(client: TestClient) -> dict[str, str]:
    token = client.get("/api/v1/session").json()["csrf_token"]
    return {"X-AAP-CSRF": token}


def test_control_api_requires_mutation_token_and_executes_grant_path(settings):
    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with TestClient(create_app(settings)) as client:
            root = client.get("/")
            assert root.status_code == 200
            assert root.headers["x-content-type-options"] == "nosniff"
            assert "frame-ancestors 'none'" in root.headers["content-security-policy"]
            health = client.get("/api/v1/health")
            assert health.status_code == 200
            assert health.headers["cache-control"] == "no-store"
            assert client.post("/api/v1/virtual-swarms", json={}).status_code == 403
            headers = mutation_headers(client)

            attachment = client.post(
                "/api/v1/bindings",
                headers=headers,
                json={"pid": process.pid, "adapter_id": "builtin.generic-process"},
            )
            assert attachment.status_code == 200, attachment.text
            body = attachment.json()
            binding = body["binding"]
            agent = body["agent"]

            grant_response = client.post(
                "/api/v1/grants",
                headers=headers,
                json={
                    "subject_agent_id": agent["id"],
                    "audience_agent_id": agent["id"],
                    "capability_ids": ["process.inspect"],
                    "max_invocations": 1,
                    "expires_in_seconds": 120,
                },
            )
            assert grant_response.status_code == 200, grant_response.text
            grant = grant_response.json()

            action = {
                "binding_id": binding["id"],
                "caller_agent_id": agent["id"],
                "capability_id": "process.inspect",
                "parameters": {},
                "grant_id": grant["id"],
            }
            first = client.post("/api/v1/actions/execute", headers=headers, json=action)
            assert first.status_code == 200, first.text
            assert first.json()["success"] is True
            assert first.json()["verification"]["process_alive"] is True

            replay = client.post("/api/v1/actions/execute", headers=headers, json=action)
            assert replay.status_code == 403
            assert "exhausted" in replay.json()["detail"]

            disposable_caller = client.post(
                "/api/v1/agents",
                headers=headers,
                json={
                    "name": "Disposable caller",
                    "system_prompt": "Propose operations but never bypass authority.",
                },
            ).json()
            unspent = client.post(
                "/api/v1/grants",
                headers=headers,
                json={
                    "subject_agent_id": disposable_caller["id"],
                    "audience_agent_id": agent["id"],
                    "capability_ids": ["process.inspect"],
                    "max_invocations": 1,
                    "expires_in_seconds": 120,
                },
            ).json()
            deleted = client.delete(
                f"/api/v1/agents/{disposable_caller['id']}", headers=headers
            )
            assert deleted.status_code == 200
            denied_deleted_subject = client.post(
                "/api/v1/actions/execute",
                headers=headers,
                json={**action, "caller_agent_id": disposable_caller["id"], "grant_id": unspent["id"]},
            )
            assert denied_deleted_subject.status_code == 400
            assert denied_deleted_subject.json()["detail"] == "agent not found"
            persisted_unspent = next(
                item
                for item in client.get("/api/v1/grants").json()["grants"]
                if item["id"] == unspent["id"]
            )
            assert persisted_unspent["used_invocations"] == 0
            assert persisted_unspent["state"] == "active"

            verification = client.get("/api/v1/audit/verify").json()
            assert verification["valid"] is True

            detached = client.post(
                f"/api/v1/bindings/{binding['id']}/detach", headers=headers
            )
            assert detached.status_code == 200
            offline_turn = client.post(
                f"/api/v1/agents/{agent['id']}/chat",
                headers=headers,
                json={"message": "Are you still attached?"},
            )
            assert offline_turn.status_code == 400
            assert "binding is detached" in offline_turn.json()["detail"]
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_remote_mode_requires_token(settings):
    insecure = replace(settings, allow_remote=True, a2a_bearer_token=None)
    with pytest.raises(RuntimeError, match="AAP_A2A_BEARER_TOKEN"):
        create_app(insecure)


def test_remote_mode_enforces_bearer(settings):
    remote = replace(settings, allow_remote=True, a2a_bearer_token="secret-token")
    with TestClient(create_app(remote)) as client:
        assert client.get("/").status_code == 200
        unauthorized = client.get("/api/v1/session")
        assert unauthorized.status_code == 401
        assert unauthorized.headers["x-content-type-options"] == "nosniff"
        assert client.get("/api/v1/health").status_code == 401
        response = client.get(
            "/api/v1/health", headers={"Authorization": "Bearer secret-token"}
        )
        assert response.status_code == 200


def test_api_models_reject_unknown_fields(settings):
    with TestClient(create_app(settings)) as client:
        headers = mutation_headers(client)
        response = client.post(
            "/api/v1/virtual-swarms",
            headers=headers,
            json={"name": "strict", "unexpected": True},
        )
        assert response.status_code == 422
        assert response.json()["detail"][0]["type"] == "extra_forbidden"

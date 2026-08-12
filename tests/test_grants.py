from __future__ import annotations

from datetime import timedelta

import pytest

from aap_platform.grants import GrantError
from aap_platform.models import GrantState, utcnow


def issue(services, **overrides):
    values = {
        "subject_agent_id": "agent-caller",
        "audience_agent_id": "agent-app",
        "capability_ids": ["document.write"],
        "constraints": {},
        "max_invocations": 1,
        "expires_at": utcnow() + timedelta(minutes=5),
        "reason": "test",
    }
    values.update(overrides)
    return services.grants.issue(**values)


def test_grant_is_signed_consumed_and_exhausted(services):
    grant = issue(services)
    assert services.identity.verify_payload(grant.signed_payload(), grant.signature)

    consumed = services.grants.authorize(
        grant_id=grant.id,
        subject_agent_id="agent-caller",
        audience_agent_id="agent-app",
        capability_id="document.write",
        parameters={},
    )
    assert consumed.used_invocations == 1
    assert consumed.state == GrantState.EXHAUSTED

    with pytest.raises(GrantError, match="exhausted"):
        services.grants.authorize(
            grant_id=grant.id,
            subject_agent_id="agent-caller",
            audience_agent_id="agent-app",
            capability_id="document.write",
            parameters={},
        )


def test_grant_enforces_subject_audience_capability_and_constraints(services, tmp_path):
    allowed_root = tmp_path / "allowed"
    allowed_root.mkdir()
    grant = issue(
        services,
        max_invocations=5,
        constraints={
            "parameters": {
                "path": {"required": True, "path_prefixes": [str(allowed_root)]},
                "mode": {"allowed_values": ["safe"]},
                "count": {"min": 1, "max": 3},
                "text": {"max_length": 8, "pattern": "[A-Za-z ]+"},
            }
        },
    )

    with pytest.raises(GrantError, match="subject mismatch"):
        services.grants.authorize(
            grant_id=grant.id,
            subject_agent_id="impostor",
            audience_agent_id="agent-app",
            capability_id="document.write",
            parameters={},
            consume=False,
        )

    with pytest.raises(GrantError, match="outside the granted roots"):
        services.grants.authorize(
            grant_id=grant.id,
            subject_agent_id="agent-caller",
            audience_agent_id="agent-app",
            capability_id="document.write",
            parameters={
                "path": str(tmp_path / "outside.txt"),
                "mode": "safe",
                "count": 2,
                "text": "Hello",
            },
            consume=False,
        )

    authorized = services.grants.authorize(
        grant_id=grant.id,
        subject_agent_id="agent-caller",
        audience_agent_id="agent-app",
        capability_id="document.write",
        parameters={
            "path": str(allowed_root / "file.txt"),
            "mode": "safe",
            "count": 2,
            "text": "Hello",
        },
        consume=False,
    )
    assert authorized.id == grant.id

    with pytest.raises(GrantError, match="maximum length"):
        services.grants.authorize(
            grant_id=grant.id,
            subject_agent_id="agent-caller",
            audience_agent_id="agent-app",
            capability_id="document.write",
            parameters={
                "path": str(allowed_root / "file.txt"),
                "mode": "safe",
                "count": 2,
                "text": "Too long!",
            },
            consume=False,
        )


def test_grant_rejects_unknown_constraint_operator(services):
    grant = issue(
        services,
        constraints={"parameters": {"text": {"magically_allow": True}}},
    )
    with pytest.raises(GrantError, match="unsupported constraint operators"):
        services.grants.authorize(
            grant_id=grant.id,
            subject_agent_id="agent-caller",
            audience_agent_id="agent-app",
            capability_id="document.write",
            parameters={"text": "hello"},
            consume=False,
        )


def test_tampered_grant_signature_fails(services):
    grant = issue(services)
    raw = services.db.get_raw("grant", grant.id)
    assert raw is not None
    raw["reason"] = "tampered"
    services.db.upsert("grant", grant.id, raw)

    with pytest.raises(GrantError, match="signature is invalid"):
        services.grants.authorize(
            grant_id=grant.id,
            subject_agent_id="agent-caller",
            audience_agent_id="agent-app",
            capability_id="document.write",
            parameters={},
            consume=False,
        )


def test_consumption_state_is_resigned_and_tamper_evident(services):
    grant = issue(services, max_invocations=2)
    consumed = services.grants.authorize(
        grant_id=grant.id,
        subject_agent_id="agent-caller",
        audience_agent_id="agent-app",
        capability_id="document.write",
        parameters={},
    )
    assert consumed.used_invocations == 1
    assert services.identity.verify_payload(consumed.signed_payload(), consumed.signature)

    raw = services.db.get_raw("grant", grant.id)
    assert raw is not None
    raw["used_invocations"] = 0
    raw["state"] = "active"
    services.db.upsert("grant", grant.id, raw)

    with pytest.raises(GrantError, match="signature is invalid"):
        services.grants.authorize(
            grant_id=grant.id,
            subject_agent_id="agent-caller",
            audience_agent_id="agent-app",
            capability_id="document.write",
            parameters={},
        )


def test_grant_rejects_impossible_or_unbounded_use_counts(services):
    with pytest.raises(ValueError, match="between 1 and 10000"):
        issue(services, max_invocations=10_001)

    grant = issue(services, max_invocations=2)
    raw = services.db.get_raw("grant", grant.id)
    assert raw is not None
    raw["used_invocations"] = 3
    services.db.upsert("grant", grant.id, raw)

    with pytest.raises(ValueError, match="used_invocations cannot exceed"):
        services.grants.get(grant.id)

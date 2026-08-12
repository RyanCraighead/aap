from __future__ import annotations

from aap_platform.a2a_gateway import (
    APP_BINDING_EXTENSION,
    AUTHORITY_EXTENSION,
    WORKFLOW_EXTENSION,
)
from aap_platform.models import LogicalAgent


def test_host_card_declares_aap_extensions(services):
    card = services.a2a.describe_host_card()

    assert card.extension_uris == (
        APP_BINDING_EXTENSION,
        AUTHORITY_EXTENSION,
        WORKFLOW_EXTENSION,
    )
    assert card.as_dict()["extensions"] == list(card.extension_uris)
    assert card.endpoint.endswith("/a2a/host")


def test_projected_agent_card_is_grant_scoped(services):
    agent = LogicalAgent(
        id="agent_test",
        name="Test Application Agent",
        description="A projected test application.",
        system_prompt="Operate only through explicitly authorized capabilities.",
        capability_ids=["generic.inspect"],
    )

    card = services.a2a.describe_agent_card(agent)

    assert card.extension_uris == (APP_BINDING_EXTENSION, AUTHORITY_EXTENSION)
    assert card.endpoint.endswith("/a2a/agents/agent_test")
    assert card.skills[0]["id"] == "generic.inspect"
    assert "grant" in card.skills[0]["description"].lower()

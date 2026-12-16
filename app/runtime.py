"""Runtime identity and peer directory shared by protocol routes and native tools."""

import os
import uuid

from .agent_protocol import PeerAgent, RelationshipType
from .sidecar import get_manifest_overrides

APP_NAME = os.environ.get("AAP_APP_NAME", "AAP Console")
APP_DESCRIPTION = os.environ.get(
    "AAP_APP_DESC", "Local reference agent for the Agentic App Protocol."
)
APP_ICON = os.environ.get("AAP_APP_ICON", "◈")
APP_TAGS = ["aap", "reference"]

AGENT_ID = os.environ.get("AAP_AGENT_ID", f"agentic-app-{uuid.uuid4().hex[:8]}")

PEERS: dict[str, PeerAgent] = {}


def runtime_identity() -> dict:
    overrides = get_manifest_overrides()
    return {
        "name": overrides.get("name", APP_NAME),
        "description": overrides.get("description", APP_DESCRIPTION),
        "icon": overrides.get("icon", APP_ICON),
        "tags": overrides.get("tags", APP_TAGS),
    }


def mirror_relationship(rel: RelationshipType) -> RelationshipType:
    """If someone says they're our orchestrator, we're their child, and vice versa."""
    if rel == RelationshipType.ORCHESTRATOR:
        return RelationshipType.CHILD
    if rel == RelationshipType.CHILD:
        return RelationshipType.ORCHESTRATOR
    return RelationshipType.PEER


def find_peer(name: str) -> PeerAgent:
    """Prefer an exact ID. A display name must identify exactly one peer."""
    if name in PEERS:
        return PEERS[name]
    matches = [
        peer for peer in PEERS.copy().values() if name and peer.name.casefold() == name.casefold()
    ]
    if len(matches) != 1:
        raise ValueError(f"No peer uniquely matches '{name}'. Use the peer's agent ID.")
    return matches[0]

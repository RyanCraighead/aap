"""Native capabilities and the shared dispatch table for sidecar tools."""

from datetime import datetime, timezone

import requests

from .agent_protocol import ActionRequest, ActionResponse, AgentChatResponse
from .runtime import AGENT_ID, find_peer, mirror_relationship, runtime_identity
from .sidecar import (
    execute_sidecar_capability,
    get_sidecar_capability_definitions,
    get_sidecar_status,
    inspect_repository,
    reload_sidecar_config,
    write_suggested_config,
)

TOOLS = {}


def tool(name, description, parameters=None, examples=None, requires_approval=False):
    """Decorator to register a function as an agent tool."""

    def decorator(fn):
        TOOLS[name] = {
            "fn": fn,
            "name": name,
            "description": description,
            "parameters": parameters or {},
            "examples": examples or [],
            "requires_approval": requires_approval,
        }
        return fn

    return decorator


@tool(
    name="hello",
    description="Return a personalized greeting to check that the agent is responding.",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Name to greet"},
        },
    },
    examples=["Say hello", "Greet me"],
)
def hello(name="World"):
    return {"message": f"Hello, {name}!"}


@tool(
    name="get_app_info",
    description="Show the running agent’s identity, version and sidecar configuration.",
    parameters={},
    examples=["What is this app?", "Tell me about yourself"],
)
def get_app_info():
    identity = runtime_identity()
    sidecar_status = get_sidecar_status()
    return {
        "name": identity["name"],
        "description": identity["description"],
        "version": "2.0.0",
        "protocol": "aap/2.0",
        "runtime_mode": "sidecar" if sidecar_status.enabled else "native",
        "sidecar": sidecar_status.model_dump(exclude={"config_path", "target_root", "target_name"}),
    }


@tool(
    name="send_to_peer",
    requires_approval=True,
    description="Send a chat message to a connected agent.",
    parameters={
        "type": "object",
        "properties": {
            "peer_name": {"type": "string"},
            "message": {"type": "string"},
        },
        "required": ["peer_name", "message"],
    },
    examples=["Tell my other app to do something", "Send a message to the calendar"],
)
def send_to_peer(peer_name, message):
    target = find_peer(peer_name)
    response = requests.post(
        target.base_url + "/agent/chat",
        json={
            "message": message,
            "sender": AGENT_ID,
            "sender_relationship": mirror_relationship(target.relationship).value,
        },
        timeout=65,
    )
    response.raise_for_status()
    answer = AgentChatResponse.model_validate(response.json())
    target.last_seen = datetime.now(timezone.utc).isoformat()
    return {"peer": target.name, "response": answer.message}


@tool(
    name="request_peer_action",
    requires_approval=True,
    description="Ask a connected peer to run one of its tools. The peer applies its own approval policy.",
    parameters={
        "type": "object",
        "properties": {
            "peer_name": {"type": "string", "description": "Name or ID of the peer agent"},
            "tool": {"type": "string", "description": "The tool/capability to request"},
            "parameters": {"type": "object", "description": "Parameters for the tool"},
            "reason": {"type": "string", "description": "Why this action is being requested"},
        },
        "required": ["peer_name", "tool"],
    },
    examples=[
        "Ask the calendar app to create an event",
        "Request the task manager to create tasks",
    ],
)
def request_peer_action(peer_name, tool, parameters=None, reason=""):
    target = find_peer(peer_name)
    action = ActionRequest(
        from_agent_id=AGENT_ID,
        from_name=runtime_identity()["name"],
        tool=tool,
        parameters=parameters or {},
        reason=reason,
    )
    response = requests.post(
        target.base_url + "/agent/request", json=action.model_dump(), timeout=30
    )
    response.raise_for_status()
    decision = ActionResponse.model_validate(response.json())
    target.last_seen = datetime.now(timezone.utc).isoformat()
    if decision.status in {"denied", "expired"}:
        raise ValueError(decision.message or "Peer declined the request.")
    return decision.model_dump(mode="json")


@tool(
    name="inspect_target_repo",
    description="Detect frameworks and suggest a sidecar configuration without writing files.",
    parameters={
        "type": "object",
        "properties": {
            "root": {"type": "string", "description": "Optional repository root to inspect"},
        },
    },
    examples=["Inspect this repository", "Analyze ./services/api and suggest capabilities"],
)
def inspect_target_repo(root=""):
    report = inspect_repository(root or None)
    return report.model_dump()


@tool(
    name="write_sidecar_config",
    description="Create a sidecar configuration from the inspector’s suggestions. Existing files are preserved.",
    parameters={
        "type": "object",
        "properties": {
            "root": {"type": "string", "description": "Optional repository root to inspect"},
            "output_path": {
                "type": "string",
                "description": "Optional output path for the generated config",
            },
        },
    },
    examples=["Generate a sidecar config here", "Write the config to .aap/sidecar.json"],
    requires_approval=True,
)
def write_sidecar_config(root="", output_path=""):
    return write_suggested_config(root or None, output_path or None)


@tool(
    name="reload_sidecar",
    requires_approval=True,
    description="Refresh the active sidecar configuration from disk.",
    parameters={},
    examples=["Reload the sidecar config", "Refresh sidecar capabilities"],
)
def reload_sidecar():
    return reload_sidecar_config().model_dump()


# ============ HELPERS ============


def execute_tool(name, parameters):
    """Execute a registered tool by name."""
    if name in TOOLS:
        try:
            result = TOOLS[name]["fn"](**parameters)
            return {"success": True, "result": result}
        except Exception as e:
            return {"success": False, "error": str(e)}

    return execute_sidecar_capability(name, parameters)


def get_native_tool_definitions():
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "parameters": t["parameters"],
            "examples": t["examples"],
            "requires_approval": t["requires_approval"],
        }
        for t in TOOLS.values()
    ]


def get_tool_definitions():
    """Return tool definitions for the manifest."""
    return get_native_tool_definitions() + [
        t for t in get_sidecar_capability_definitions() if t["name"] not in TOOLS
    ]

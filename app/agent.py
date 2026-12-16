"""In-memory AAP runtime. Each server process represents one agent."""

import json
import logging
import os
import re
import socket
import threading
import time
import uuid
from datetime import datetime, timezone

import requests

from . import runtime
from .agent_protocol import (
    ActionRequest,
    ActionResponse,
    AgentCapability,
    AgentChatRequest,
    AgentChatResponse,
    AgentManifest,
    AgentStatus,
    DiscoveryAnnouncement,
    IntroductionRequest,
    IntroductionResponse,
    MemoryEntry,
    MemoryUpdateRequest,
    PeerAgent,
    PermissionLevel,
    PermissionRule,
    RelationshipType,
    RequestStatus,
)
from .agent_tools import execute_tool, get_tool_definitions
from .runtime import AGENT_ID, mirror_relationship, runtime_identity

# ============ CONFIG ============
DISCOVERY_ENABLED = os.getenv("AAP_DISCOVERY") == "1"

CHAT_ENDPOINTS = {
    "cerebras": "https://api.cerebras.ai/v1/chat/completions",
    "openai": "https://api.openai.com/v1/chat/completions",
}
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "cerebras").lower()
LLM_MODEL = os.getenv("LLM_MODEL")
LLM_API_KEY = os.getenv("LLM_API_KEY") or os.getenv(f"{LLM_PROVIDER.upper()}_API_KEY")

# ============ STATE ============
START_TIME = time.time()
CONVERSATIONS: dict[str, list[dict]] = {}
PENDING_REQUESTS: dict[str, ActionRequest] = {}
SHARED_MEMORY: dict[str, MemoryEntry] = {}
PERMISSION_RULES: dict[str, PermissionRule] = {}
DISCOVERED_AGENTS: dict[str, DiscoveryAnnouncement] = {}

# Discovery port for UDP broadcast
DISCOVERY_PORT = int(os.environ.get("AAP_DISCOVERY_PORT", "9700"))


def _llm_chat(messages: list[dict]) -> str:
    if LLM_PROVIDER not in CHAT_ENDPOINTS or not (LLM_API_KEY and LLM_MODEL):
        raise ValueError("Set LLM_PROVIDER, LLM_MODEL and a matching provider key to enable chat.")
    try:
        response = requests.post(
            CHAT_ENDPOINTS[LLM_PROVIDER],
            headers={"Authorization": f"Bearer {LLM_API_KEY}"},
            json={"model": LLM_MODEL, "messages": messages},
            timeout=60,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Empty message")
        return content
    except (requests.RequestException, KeyError, IndexError, ValueError, TypeError) as exc:
        raise RuntimeError("Chat provider failed. Check your connection, model and key.") from exc


# ============ MANIFEST ============


def get_manifest(base_url: str) -> AgentManifest:
    identity = runtime_identity()
    tool_defs = get_tool_definitions()
    capabilities = [
        AgentCapability(
            name=t["name"],
            description=t["description"],
            parameters=t["parameters"],
            examples=t["examples"],
            requires_approval=t.get("requires_approval", False),
        )
        for t in tool_defs
    ]
    return AgentManifest(
        name=identity["name"],
        agent_id=AGENT_ID,
        description=identity["description"],
        base_url=base_url,
        capabilities=capabilities,
        tags=identity["tags"],
        icon=identity["icon"],
    )


# ============ INTRODUCTION SYSTEM ============


def handle_introduction(req: IntroductionRequest) -> IntroductionResponse:
    """Record the incoming peer. A new connection always starts with manual review."""
    if req.from_agent_id == AGENT_ID:
        raise ValueError("An agent cannot connect to itself.")
    identity = runtime_identity()
    relationship = req.proposed_relationship
    peer = PeerAgent(
        agent_id=req.from_agent_id,
        name=req.from_name,
        base_url=str(req.from_base_url).rstrip("/"),
        description=req.from_description,
        capabilities=req.from_capabilities,
        icon=req.from_icon,
        relationship=relationship,
        introduced_by=req.introduced_by,
        permission=PermissionLevel.ASK_ALWAYS,
        last_seen=datetime.now(timezone.utc).isoformat(),
    )
    runtime.PEERS[peer.agent_id] = peer

    PERMISSION_RULES.pop(peer.agent_id, None)
    my_caps = [t["name"] for t in get_tool_definitions()]

    return IntroductionResponse(
        accepted=True,
        agent_id=AGENT_ID,
        name=identity["name"],
        relationship=mirror_relationship(relationship),
        message=f"Hello from {identity['name']}! I'm now aware of you.",
        capabilities=my_caps,
    )


def introduce_to(
    base_url: str,
    relationship: RelationshipType = RelationshipType.PEER,
    *,
    local_url: str,
    introduced_by: str | None = None,
) -> PeerAgent:
    """Introduce ourselves to another agent."""
    identity = runtime_identity()
    my_caps = [t["name"] for t in get_tool_definitions()]

    intro = IntroductionRequest(
        from_agent_id=AGENT_ID,
        from_name=identity["name"],
        from_base_url=local_url,
        from_description=identity["description"],
        from_icon=identity["icon"],
        from_capabilities=my_caps,
        proposed_relationship=mirror_relationship(relationship),
        introduced_by=introduced_by,
        message=f"Hi, I'm {identity['name']}. Let's connect!",
    )

    try:
        resp = requests.post(
            base_url.rstrip("/") + "/agent/introduce",
            json=intro.model_dump(mode="json"),
            timeout=10,
        )
        resp.raise_for_status()
        data = IntroductionResponse.model_validate(resp.json())
        if not data.accepted or data.agent_id == AGENT_ID:
            raise ValueError("Introduction declined or points to this agent.")
        peer = PeerAgent(
            agent_id=data.agent_id,
            name=data.name,
            base_url=base_url.rstrip("/"),
            description="",
            capabilities=data.capabilities,
            relationship=data.relationship,
            introduced_by=introduced_by,
            permission=PermissionLevel.ASK_ALWAYS,
            last_seen=datetime.now(timezone.utc).isoformat(),
        )
        runtime.PEERS[peer.agent_id] = peer
        PERMISSION_RULES.pop(peer.agent_id, None)
        return peer
    except (requests.RequestException, ValueError) as exc:
        raise ValueError("Introduction failed. Check the peer URL and AAP version.") from exc


def introduce_peers(
    peer_a_url: str, peer_b_url: str, relationship: RelationshipType = RelationshipType.PEER
):
    """As an orchestrator, introduce two peers to each other."""
    for recipient, source, relation in (
        (peer_a_url, peer_b_url, relationship),
        (peer_b_url, peer_a_url, mirror_relationship(relationship)),
    ):
        response = requests.get(source.rstrip("/") + "/.well-known/agent.json", timeout=10)
        response.raise_for_status()
        manifest = AgentManifest.model_validate(response.json())
        intro = IntroductionRequest(
            from_agent_id=manifest.agent_id,
            from_name=manifest.name,
            from_base_url=source,
            from_description=manifest.description,
            from_icon=manifest.icon,
            from_capabilities=[cap.name for cap in manifest.capabilities],
            proposed_relationship=relation,
            introduced_by=AGENT_ID,
        )
        response = requests.post(
            recipient.rstrip("/") + "/agent/introduce",
            json=intro.model_dump(mode="json"),
            timeout=10,
        )
        response.raise_for_status()
        if not IntroductionResponse.model_validate(response.json()).accepted:
            raise ValueError("A peer declined the introduction.")


# ============ ACTION REQUEST / PERMISSION SYSTEM ============


def _run_action(req: ActionRequest, decided_by: str) -> ActionResponse:
    result = execute_tool(req.tool, req.parameters)
    return ActionResponse(
        request_id=req.request_id,
        status=RequestStatus.APPROVED if result["success"] else RequestStatus.DENIED,
        result=result.get("result"),
        message=result.get("error") or "Tool executed.",
        decided_by=decided_by,
    )


def _dispatch(req: ActionRequest, *, local: bool) -> ActionResponse:
    """A tool's mandatory review flag takes precedence over any peer policy."""
    capability = next((t for t in get_tool_definitions() if t["name"] == req.tool), None)
    if not capability:
        return ActionResponse(
            request_id=req.request_id,
            status=RequestStatus.DENIED,
            message=f"Unknown tool: {req.tool}",
            decided_by="system",
        )

    rule = PERMISSION_RULES.get(req.from_agent_id)
    allowed = local or (
        rule
        and (
            rule.level == PermissionLevel.AUTO_APPROVE
            or (rule.level == PermissionLevel.TOOLS_ONLY and req.tool in rule.allowed_tools)
        )
    )
    if allowed and not capability["requires_approval"]:
        return _run_action(req, "local" if local else "peer_policy")

    if PENDING_REQUESTS.setdefault(req.request_id, req) is not req:
        return ActionResponse(
            request_id=req.request_id,
            status=RequestStatus.DENIED,
            message="Request ID already pending.",
            decided_by="system",
        )
    return ActionResponse(
        request_id=req.request_id,
        status=RequestStatus.PENDING,
        message=f"Review '{req.tool}' in Approvals.",
        decided_by="pending_user",
    )


def handle_action_request(req: ActionRequest) -> ActionResponse:
    peer = runtime.PEERS.get(req.from_agent_id)
    if not peer:
        return ActionResponse(
            request_id=req.request_id,
            status=RequestStatus.DENIED,
            message="Unknown agent. Introduce yourself first.",
            decided_by="system",
        )
    req.from_name = peer.name
    return _dispatch(req, local=False)


def invoke_tool(tool: str, parameters: dict, sender: str | None = None) -> dict:
    """Apply the same policy to direct calls and tool calls made during chat."""
    req = ActionRequest(
        from_agent_id=sender if sender is not None else AGENT_ID,
        from_name="Local console",
        tool=tool,
        parameters=parameters,
    )
    action = _dispatch(req, local=True) if sender is None else handle_action_request(req)
    return {
        "tool": tool,
        "success": action.status == RequestStatus.APPROVED,
        "status": action.status,
        "request_id": action.request_id,
        "result": action.result,
        "message": action.message,
        "error": action.message if action.status == RequestStatus.DENIED else None,
    }


def approve_request(request_id: str, approved: bool, decided_by: str = "user") -> ActionResponse:
    """Consume a pending request once, whether approved or denied."""
    req = PENDING_REQUESTS.pop(request_id, None)
    if not req:
        return ActionResponse(
            request_id=request_id,
            status=RequestStatus.EXPIRED,
            message="Request not found or already processed.",
            decided_by=decided_by,
        )

    if not approved:
        return ActionResponse(
            request_id=request_id,
            status=RequestStatus.DENIED,
            message="Request denied.",
            decided_by=decided_by,
        )

    return _run_action(req, decided_by)


def set_permission(
    peer_agent_id: str,
    level: PermissionLevel,
    allowed_tools: list[str] | None = None,
    set_by: str = "user",
) -> PermissionRule:
    """Set permission level for a peer."""
    peer = runtime.PEERS.get(peer_agent_id)
    if not peer:
        raise ValueError("Unknown peer.")
    if level == PermissionLevel.TOOLS_ONLY and not allowed_tools:
        raise ValueError("Select at least one tool to auto-approve.")
    rule = PermissionRule(
        peer_agent_id=peer_agent_id,
        level=level,
        allowed_tools=allowed_tools or [],
        set_by=set_by,
    )
    PERMISSION_RULES[peer_agent_id] = rule

    peer.permission = level
    peer.allowed_tools = rule.allowed_tools

    return rule


def get_pending_requests() -> list[dict]:
    """Get all pending action requests awaiting approval."""
    return [
        {
            "request_id": req.request_id,
            "from_name": req.from_name,
            "from_agent_id": req.from_agent_id,
            "tool": req.tool,
            "parameters": req.parameters,
            "reason": req.reason,
        }
        for req in PENDING_REQUESTS.copy().values()
    ]


# ============ SHARED MEMORY ============


def handle_memory_update(req: MemoryUpdateRequest):
    """Receive memory updates from a peer — awareness without action."""
    sender = runtime.PEERS.get(req.sender)
    if not sender:
        return {"accepted": 0, "message": "Unknown sender"}

    accepted = 0
    for entry in req.entries:
        entry.source_agent_id = req.sender
        entry.source_name = sender.name
        SHARED_MEMORY[f"{req.sender}:{entry.key}"] = entry
        accepted += 1

    return {"accepted": accepted}


def push_memory(peer_agent_id: str, key: str, value: str):
    """Push a memory entry to a specific peer."""
    identity = runtime_identity()
    peer = runtime.PEERS.get(peer_agent_id)
    if not peer:
        return {"success": False, "error": "Unknown peer"}

    entry = MemoryEntry(
        key=key, value=value, source_agent_id=AGENT_ID, source_name=identity["name"]
    )
    try:
        resp = requests.post(
            peer.base_url.rstrip("/") + "/agent/memory",
            json={"entries": [entry.model_dump(mode="json")], "sender": AGENT_ID},
            timeout=10,
        )
        return {"success": resp.ok}
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_shared_memories() -> list[MemoryEntry]:
    """Get all shared memory entries."""
    now = datetime.now(timezone.utc)
    for key, entry in SHARED_MEMORY.copy().items():
        if (
            entry.ttl_seconds
            and (now - entry.timestamp.astimezone(timezone.utc)).total_seconds()
            >= entry.ttl_seconds
        ):
            SHARED_MEMORY.pop(key, None)
    return list(SHARED_MEMORY.values())


# ============ DISCOVERY (UDP broadcast) ============


def broadcast_presence(base_url: str):
    """Broadcast this agent's presence on the local network via UDP."""
    identity = runtime_identity()
    announcement = DiscoveryAnnouncement(
        agent_id=AGENT_ID,
        name=identity["name"],
        base_url=base_url,
        description=identity["description"],
        icon=identity["icon"],
        tags=identity["tags"],
    )
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(announcement.model_dump_json().encode(), ("255.255.255.255", DISCOVERY_PORT))


def start_discovery_listener():
    """Return a stop event so the FastAPI lifespan can release the listener."""
    stop = threading.Event()

    def listen():
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("", DISCOVERY_PORT))
                sock.settimeout(0.5)
                while not stop.is_set():
                    try:
                        data, _ = sock.recvfrom(4096)
                        announcement = DiscoveryAnnouncement.model_validate_json(data)
                        if announcement.agent_id and announcement.agent_id != AGENT_ID:
                            DISCOVERED_AGENTS[announcement.agent_id] = announcement
                    except (socket.timeout, ValueError):
                        continue
        except OSError:
            logging.exception("UDP discovery unavailable")

    threading.Thread(target=listen, daemon=True).start()
    return stop


def get_discovered_agents() -> list[dict]:
    """Get agents discovered on the local network."""
    return [a.model_dump() for a in DISCOVERED_AGENTS.copy().values()]


# ============ CHAT ============


def _build_system_prompt():
    identity = runtime_identity()
    tool_descriptions = []
    for tool in get_tool_definitions():
        params = json.dumps(tool["parameters"]) if tool["parameters"] else "none"
        tool_descriptions.append(f"- {tool['name']}: {tool['description']}\n  Parameters: {params}")

    peer_section = ""
    if runtime.PEERS:
        lines = []
        for peer in runtime.PEERS.copy().values():
            rel = peer.relationship.value
            perm = peer.permission.value
            lines.append(
                f"- {peer.icon} {peer.name} ({peer.agent_id}) [{rel}] "
                f"permission={perm} capabilities=[{', '.join(peer.capabilities[:5])}]"
            )
        peer_section = "\n\nCONNECTED AGENTS:\n" + "\n".join(lines)
        peer_section += "\n\nTo communicate with a peer, use send_to_peer. To request they take action, use request_peer_action."

    memory_section = ""
    memories = get_shared_memories()
    if memories:
        mem_lines = [f"- [{m.source_name}] {m.key}: {m.value}" for m in memories[:10]]
        memory_section = "\n\nSHARED MEMORIES (awareness from peers):\n" + "\n".join(mem_lines)

    pending_section = ""
    if PENDING_REQUESTS:
        pending_lines = [
            f"- {r.from_name} wants to run '{r.tool}' (id: {r.request_id})"
            for r in PENDING_REQUESTS.copy().values()
        ]
        pending_section = "\n\nPENDING REQUESTS (awaiting user approval):\n" + "\n".join(
            pending_lines
        )

    return f"""You are the AI agent embedded in {identity["name"]}. {identity["description"]}

Protocol: AAP v2.0 — you support introductions, hierarchical relationships, permission-gated actions, and shared memory.

Execute tools with JSON blocks:
```tool
{{"tool": "tool_name", "parameters": {{"key": "value"}}}}
```

AVAILABLE TOOLS:
{chr(10).join(tool_descriptions)}
{peer_section}{memory_section}{pending_section}

RULES:
- You NEVER take actions on another app without permission
- Cross-app requests go through the permission system
- Be conversational, helpful, concise
- Summarize results clearly"""


def chat(request: AgentChatRequest) -> AgentChatResponse:
    conv_id = request.conversation_id or uuid.uuid4().hex
    history = CONVERSATIONS.get(conv_id, []).copy()
    history.append({"role": "user", "content": request.message})

    messages = [{"role": "system", "content": _build_system_prompt()}]
    messages.extend(history[-20:])

    assistant_msg = _llm_chat(messages)
    actions_taken = []

    tool_blocks = re.findall(r"```tool\s*\n(.*?)\n```", assistant_msg, re.DOTALL)

    if tool_blocks:
        tool_results = []
        for block in tool_blocks:
            try:
                call = json.loads(block.strip())
                tool_name = call.get("tool", "")
                params = call.get("parameters", {})

                result = invoke_tool(tool_name, params, request.sender)
                tool_results.append(f"[{tool_name}] {json.dumps(result, default=str)}")
                actions_taken.append({"tool": tool_name, "params": params, "result": result})
            except (ValueError, TypeError, AttributeError) as e:
                tool_results.append(f"[error] {str(e)}")

        history.append({"role": "assistant", "content": assistant_msg})
        history.append({"role": "user", "content": "Tool results:\n" + "\n".join(tool_results)})

        messages2 = [{"role": "system", "content": _build_system_prompt()}]
        messages2.extend(history[-20:])
        try:
            final_msg = _llm_chat(messages2)
        except RuntimeError:
            # Do not encourage a retry of actions that already ran.
            final_msg = (
                "The model could not summarize the tool calls. Check their status before retrying."
            )
    else:
        final_msg = assistant_msg

    final_msg = re.sub(r"```tool\s*\n.*?\n```", "", final_msg, flags=re.DOTALL).strip()
    history.append({"role": "assistant", "content": final_msg})

    CONVERSATIONS[conv_id] = history[-20:]
    return AgentChatResponse(
        message=final_msg,
        conversation_id=conv_id,
        actions_taken=actions_taken,
        suggestions=_generate_suggestions(actions_taken),
    )


def _generate_suggestions(actions):
    if not actions:
        return ["What can you do?", "Show connected peers", "Hello!"]
    tool_names = [a["tool"] for a in actions]
    if "send_to_peer" in tool_names:
        return ["What did they say?", "Send another message", "Show peers"]
    return ["Tell me more", "Show my peers", "What's in shared memory?"]


def unregister_peer(agent_id: str):
    if runtime.PEERS.pop(agent_id, None) is not None:
        PERMISSION_RULES.pop(agent_id, None)
        for key, req in PENDING_REQUESTS.copy().items():
            if req.from_agent_id == agent_id:
                PENDING_REQUESTS.pop(key, None)
        return True
    return False


def get_peers() -> list[PeerAgent]:
    return list(runtime.PEERS.copy().values())


# ============ STATUS ============


def get_status() -> AgentStatus:
    identity = runtime_identity()
    orchestrators = sum(
        1 for p in runtime.PEERS.copy().values() if p.relationship == RelationshipType.ORCHESTRATOR
    )
    children = sum(
        1 for p in runtime.PEERS.copy().values() if p.relationship == RelationshipType.CHILD
    )
    return AgentStatus(
        agent_id=AGENT_ID,
        name=identity["name"],
        protocol="aap/2.0",
        status="online",
        uptime_seconds=round(time.time() - START_TIME, 1),
        conversations_active=len(CONVERSATIONS),
        peers_connected=len(runtime.PEERS),
        orchestrators=orchestrators,
        children=children,
        pending_requests=len(PENDING_REQUESTS),
        shared_memories=len(get_shared_memories()),
        chat_enabled=bool(LLM_PROVIDER in CHAT_ENDPOINTS and LLM_API_KEY and LLM_MODEL),
        discovery_enabled=DISCOVERY_ENABLED,
        capabilities_count=len(get_tool_definitions()),
    )

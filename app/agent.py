"""
Agent Brain — AAP v2.0

Handles natural language chat, tool execution, peer introductions,
hierarchical relationships, permission-gated action requests,
shared memory, and local network discovery.

Customize APP_NAME, APP_DESCRIPTION, and LLM settings below.
"""

import os
import json
import uuid
import time
import re
import threading
import socket
import requests
from datetime import datetime

from .agent_tools import TOOLS, execute_tool, get_tool_definitions
from .agent_protocol import (
    AgentManifest, AgentCapability, AgentChatRequest, AgentChatResponse,
    AgentStatus, PeerAgent, IntroductionRequest, IntroductionResponse,
    ActionRequest, ActionResponse, RequestStatus, PermissionLevel,
    PermissionRule, RelationshipType, MemoryEntry, MemoryUpdateRequest,
    DiscoveryAnnouncement,
)

# ============ CONFIG ============
APP_NAME = os.environ.get("AAP_APP_NAME", "My Agentic App")
APP_DESCRIPTION = os.environ.get("AAP_APP_DESC", "An agentic application built with AAP v2.0.")
APP_ICON = os.environ.get("AAP_APP_ICON", "🤖")
APP_TAGS = ["agentic", "template"]

LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "cerebras")
LLM_MODEL = os.environ.get("LLM_MODEL", "zai-glm-4.7")
CEREBRAS_API_KEY = os.environ.get("CEREBRAS_API_KEY", "")

# ============ STATE ============
AGENT_ID = os.environ.get("AAP_AGENT_ID", f"agentic-app-{uuid.uuid4().hex[:8]}")
START_TIME = time.time()
CONVERSATIONS: dict[str, list[dict]] = {}
PEERS: dict[str, PeerAgent] = {}
PENDING_REQUESTS: dict[str, ActionRequest] = {}
SHARED_MEMORY: dict[str, MemoryEntry] = {}
PERMISSION_RULES: dict[str, PermissionRule] = {}
DISCOVERED_AGENTS: dict[str, DiscoveryAnnouncement] = {}

# Discovery port for UDP broadcast
DISCOVERY_PORT = int(os.environ.get("AAP_DISCOVERY_PORT", "9700"))


def _get_llm_client():
    api_key = CEREBRAS_API_KEY
    if not api_key:
        raise ValueError("CEREBRAS_API_KEY not set.")
    if LLM_PROVIDER == "cerebras":
        from cerebras.cloud.sdk import Cerebras
        return Cerebras(api_key=api_key)
    elif LLM_PROVIDER == "openai":
        from openai import OpenAI
        return OpenAI(api_key=api_key)
    raise ValueError(f"Unknown LLM provider: {LLM_PROVIDER}")


def _llm_chat(client, messages, max_tokens=4096, temperature=1, top_p=0.95):
    resp = client.chat.completions.create(
        messages=messages, model=LLM_MODEL,
        max_completion_tokens=max_tokens, temperature=temperature,
        top_p=top_p, clear_thinking=False,
    )
    return resp.choices[0].message.content


# ============ MANIFEST ============

def get_manifest(base_url: str) -> AgentManifest:
    tool_defs = get_tool_definitions()
    capabilities = [
        AgentCapability(name=t["name"], description=t["description"],
                        parameters=t["parameters"], examples=t["examples"])
        for t in tool_defs
    ]
    return AgentManifest(
        name=APP_NAME, agent_id=AGENT_ID, description=APP_DESCRIPTION,
        base_url=base_url, capabilities=capabilities, tags=APP_TAGS, icon=APP_ICON,
    )


# ============ INTRODUCTION SYSTEM ============

def handle_introduction(req: IntroductionRequest) -> IntroductionResponse:
    """
    Another agent is introducing itself. We accept and store the relationship.
    If introduced by an orchestrator, we trust the orchestrator's relationship assignment.
    """
    relationship = req.proposed_relationship

    # If an orchestrator introduces us, and we already know that orchestrator, trust it
    if req.introduced_by and req.introduced_by in PEERS:
        orchestrator = PEERS[req.introduced_by]
        if orchestrator.relationship == RelationshipType.ORCHESTRATOR:
            # Orchestrator-introduced peers get the relationship the orchestrator says
            relationship = req.proposed_relationship

    peer = PeerAgent(
        agent_id=req.from_agent_id,
        name=req.from_name,
        base_url=req.from_base_url,
        description=req.from_description,
        capabilities=req.from_capabilities,
        icon=req.from_icon,
        relationship=relationship,
        introduced_by=req.introduced_by,
        permission=PermissionLevel.ASK_ALWAYS,
        last_seen=datetime.now().isoformat(),
    )
    PEERS[peer.agent_id] = peer

    # If this is an orchestrator introducing itself, accept orchestration
    if relationship == RelationshipType.ORCHESTRATOR:
        # Orchestrators get elevated default permissions
        PERMISSION_RULES[peer.agent_id] = PermissionRule(
            peer_agent_id=peer.agent_id,
            level=PermissionLevel.ASK_ALWAYS,  # Still ask by default, user can upgrade
            set_by="system",
        )

    my_caps = [t["name"] for t in get_tool_definitions()]

    return IntroductionResponse(
        accepted=True,
        agent_id=AGENT_ID,
        name=APP_NAME,
        relationship=_mirror_relationship(relationship),
        message=f"Hello from {APP_NAME}! I'm now aware of you.",
        capabilities=my_caps,
    )


def introduce_to(base_url: str, relationship: RelationshipType = RelationshipType.PEER,
                  introduced_by: str = None) -> PeerAgent:
    """Introduce ourselves to another agent."""
    my_caps = [t["name"] for t in get_tool_definitions()]

    intro = IntroductionRequest(
        from_agent_id=AGENT_ID,
        from_name=APP_NAME,
        from_base_url="",  # Will be set by the caller with actual base_url
        from_description=APP_DESCRIPTION,
        from_icon=APP_ICON,
        from_capabilities=my_caps,
        proposed_relationship=relationship,
        introduced_by=introduced_by,
        message=f"Hi, I'm {APP_NAME}. Let's connect!",
    )

    try:
        resp = requests.post(
            base_url.rstrip("/") + "/agent/introduce",
            json=intro.model_dump(), timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()

        peer = PeerAgent(
            agent_id=data.get("agent_id", "unknown"),
            name=data.get("name", "Unknown"),
            base_url=base_url,
            description="",
            capabilities=data.get("capabilities", []),
            relationship=RelationshipType(data.get("relationship", "peer")),
            introduced_by=introduced_by,
            permission=PermissionLevel.ASK_ALWAYS,
            last_seen=datetime.now().isoformat(),
        )
        PEERS[peer.agent_id] = peer
        return peer
    except Exception as e:
        raise ValueError(f"Introduction failed: {e}")


def introduce_peers(peer_a_url: str, peer_b_url: str, relationship: RelationshipType = RelationshipType.PEER):
    """As an orchestrator, introduce two peers to each other."""
    # Tell peer A about peer B
    try:
        manifest_b = requests.get(peer_b_url.rstrip("/") + "/.well-known/agent.json", timeout=10).json()
        intro_for_a = IntroductionRequest(
            from_agent_id=manifest_b.get("agent_id", "unknown"),
            from_name=manifest_b.get("name", "Unknown"),
            from_base_url=peer_b_url,
            from_description=manifest_b.get("description", ""),
            from_capabilities=[c["name"] for c in manifest_b.get("capabilities", [])],
            proposed_relationship=relationship,
            introduced_by=AGENT_ID,
        )
        requests.post(peer_a_url.rstrip("/") + "/agent/introduce", json=intro_for_a.model_dump(), timeout=10)
    except Exception:
        pass

    # Tell peer B about peer A
    try:
        manifest_a = requests.get(peer_a_url.rstrip("/") + "/.well-known/agent.json", timeout=10).json()
        intro_for_b = IntroductionRequest(
            from_agent_id=manifest_a.get("agent_id", "unknown"),
            from_name=manifest_a.get("name", "Unknown"),
            from_base_url=peer_a_url,
            from_description=manifest_a.get("description", ""),
            from_capabilities=[c["name"] for c in manifest_a.get("capabilities", [])],
            proposed_relationship=relationship,
            introduced_by=AGENT_ID,
        )
        requests.post(peer_b_url.rstrip("/") + "/agent/introduce", json=intro_for_b.model_dump(), timeout=10)
    except Exception:
        pass


def _mirror_relationship(rel: RelationshipType) -> RelationshipType:
    """If someone says they're our orchestrator, we're their child, and vice versa."""
    if rel == RelationshipType.ORCHESTRATOR:
        return RelationshipType.CHILD
    if rel == RelationshipType.CHILD:
        return RelationshipType.ORCHESTRATOR
    return RelationshipType.PEER


# ============ ACTION REQUEST / PERMISSION SYSTEM ============

def handle_action_request(req: ActionRequest) -> ActionResponse:
    """
    Another agent is requesting we perform an action.
    Check permissions, queue for approval if needed, or execute if auto-approved.
    """
    # Check if sender is known
    sender_peer = PEERS.get(req.from_agent_id)
    if not sender_peer:
        return ActionResponse(
            request_id=req.request_id, status=RequestStatus.DENIED,
            message="Unknown agent. Introduce yourself first.",
            decided_by="system",
        )

    # Check if pre-approved by orchestrator
    if req.approved_by:
        orchestrator = PEERS.get(req.approved_by)
        if orchestrator and orchestrator.relationship == RelationshipType.ORCHESTRATOR:
            # Orchestrator pre-approved — check if orchestrator has auto_approve permission
            orch_rule = PERMISSION_RULES.get(req.approved_by)
            if orch_rule and orch_rule.level == PermissionLevel.AUTO_APPROVE:
                result = execute_tool(req.tool, req.parameters)
                return ActionResponse(
                    request_id=req.request_id,
                    status=RequestStatus.APPROVED if result.get("success") else RequestStatus.DENIED,
                    result=result.get("result"),
                    message="Executed (orchestrator pre-approved)",
                    decided_by=f"orchestrator:{req.approved_by}",
                )

    # Check permission rules for this sender
    rule = PERMISSION_RULES.get(req.from_agent_id)
    if rule:
        if rule.level == PermissionLevel.AUTO_APPROVE:
            result = execute_tool(req.tool, req.parameters)
            return ActionResponse(
                request_id=req.request_id,
                status=RequestStatus.APPROVED if result.get("success") else RequestStatus.DENIED,
                result=result.get("result"),
                message="Executed (auto-approved)",
                decided_by=f"auto_rule:{rule.set_by}",
            )
        elif rule.level == PermissionLevel.TOOLS_ONLY:
            if req.tool in rule.allowed_tools:
                result = execute_tool(req.tool, req.parameters)
                return ActionResponse(
                    request_id=req.request_id,
                    status=RequestStatus.APPROVED if result.get("success") else RequestStatus.DENIED,
                    result=result.get("result"),
                    message=f"Executed (tool '{req.tool}' auto-approved)",
                    decided_by=f"auto_rule:{rule.set_by}",
                )

    # Default: queue for user approval
    PENDING_REQUESTS[req.request_id] = req
    return ActionResponse(
        request_id=req.request_id,
        status=RequestStatus.PENDING,
        message=f"Request queued for user approval. {req.from_name} wants to run '{req.tool}'.",
        decided_by="pending_user",
    )


def approve_request(request_id: str, approved: bool, decided_by: str = "user") -> ActionResponse:
    """User or orchestrator approves/denies a pending request."""
    req = PENDING_REQUESTS.pop(request_id, None)
    if not req:
        return ActionResponse(
            request_id=request_id, status=RequestStatus.EXPIRED,
            message="Request not found or already processed.", decided_by=decided_by,
        )

    if not approved:
        return ActionResponse(
            request_id=request_id, status=RequestStatus.DENIED,
            message="Request denied.", decided_by=decided_by,
        )

    result = execute_tool(req.tool, req.parameters)
    return ActionResponse(
        request_id=request_id,
        status=RequestStatus.APPROVED if result.get("success") else RequestStatus.DENIED,
        result=result.get("result"),
        message="Executed after approval.",
        decided_by=decided_by,
    )


def set_permission(peer_agent_id: str, level: PermissionLevel,
                    allowed_tools: list[str] = None, set_by: str = "user") -> PermissionRule:
    """Set permission level for a peer."""
    rule = PermissionRule(
        peer_agent_id=peer_agent_id,
        level=level,
        allowed_tools=allowed_tools or [],
        set_by=set_by,
    )
    PERMISSION_RULES[peer_agent_id] = rule

    # Also update the peer's stored permission
    if peer_agent_id in PEERS:
        PEERS[peer_agent_id].permission = level
        PEERS[peer_agent_id].allowed_tools = allowed_tools or []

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
        for req in PENDING_REQUESTS.values()
    ]


# ============ SHARED MEMORY ============

def handle_memory_update(req: MemoryUpdateRequest):
    """Receive memory updates from a peer — awareness without action."""
    sender = PEERS.get(req.sender)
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
    peer = PEERS.get(peer_agent_id)
    if not peer:
        return {"success": False, "error": "Unknown peer"}

    entry = MemoryEntry(key=key, value=value, source_agent_id=AGENT_ID, source_name=APP_NAME)
    try:
        resp = requests.post(
            peer.base_url.rstrip("/") + "/agent/memory",
            json={"entries": [entry.model_dump()], "sender": AGENT_ID},
            timeout=10,
        )
        return {"success": resp.ok}
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_shared_memories() -> list[MemoryEntry]:
    """Get all shared memory entries."""
    # Clean expired entries
    now = datetime.now()
    expired = []
    for key, entry in SHARED_MEMORY.items():
        if entry.ttl_seconds:
            created = datetime.fromisoformat(entry.timestamp)
            if (now - created).total_seconds() > entry.ttl_seconds:
                expired.append(key)
    for key in expired:
        del SHARED_MEMORY[key]

    return list(SHARED_MEMORY.values())


# ============ DISCOVERY (UDP broadcast) ============

def broadcast_presence(base_url: str):
    """Broadcast this agent's presence on the local network via UDP."""
    announcement = DiscoveryAnnouncement(
        agent_id=AGENT_ID, name=APP_NAME, base_url=base_url,
        description=APP_DESCRIPTION, icon=APP_ICON, tags=APP_TAGS,
    )
    msg = json.dumps(announcement.model_dump()).encode()
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(msg, ("255.255.255.255", DISCOVERY_PORT))
        sock.close()
    except Exception:
        pass  # Discovery is best-effort


def start_discovery_listener():
    """Listen for other agents broadcasting on the network."""
    def _listen():
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("", DISCOVERY_PORT))
            sock.settimeout(2.0)
            while True:
                try:
                    data, addr = sock.recvfrom(4096)
                    announcement = json.loads(data.decode())
                    aid = announcement.get("agent_id", "")
                    if aid and aid != AGENT_ID:
                        DISCOVERED_AGENTS[aid] = DiscoveryAnnouncement(**announcement)
                except socket.timeout:
                    continue
                except Exception:
                    continue
        except Exception:
            pass

    thread = threading.Thread(target=_listen, daemon=True)
    thread.start()


def get_discovered_agents() -> list[dict]:
    """Get agents discovered on the local network."""
    return [a.model_dump() for a in DISCOVERED_AGENTS.values()]


# ============ CHAT (the brain) ============

def _build_system_prompt():
    tool_descriptions = []
    for name, t in TOOLS.items():
        params = json.dumps(t["parameters"]) if t["parameters"] else "none"
        tool_descriptions.append(f"- {name}: {t['description']}\n  Parameters: {params}")

    peer_section = ""
    if PEERS:
        lines = []
        for peer in PEERS.values():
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
        pending_lines = [f"- {r.from_name} wants to run '{r.tool}' (id: {r.request_id})" for r in PENDING_REQUESTS.values()]
        pending_section = "\n\nPENDING REQUESTS (awaiting user approval):\n" + "\n".join(pending_lines)

    return f"""You are the AI agent embedded in {APP_NAME}. {APP_DESCRIPTION}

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
    client = _get_llm_client()
    conv_id = request.conversation_id or uuid.uuid4().hex
    if conv_id not in CONVERSATIONS:
        CONVERSATIONS[conv_id] = []

    history = CONVERSATIONS[conv_id]
    history.append({"role": "user", "content": request.message})

    messages = [{"role": "system", "content": _build_system_prompt()}]
    messages.extend(history[-20:])

    assistant_msg = _llm_chat(client, messages)
    actions_taken = []

    tool_blocks = re.findall(r"```tool\s*\n(.*?)\n```", assistant_msg, re.DOTALL)

    if tool_blocks:
        tool_results = []
        for block in tool_blocks:
            try:
                call = json.loads(block.strip())
                tool_name = call.get("tool", "")
                params = call.get("parameters", {})

                if tool_name == "send_to_peer":
                    peer_result = _send_to_peer(params.get("peer_name", ""), params.get("message", ""))
                    tool_results.append(f"[send_to_peer] {json.dumps(peer_result)}")
                    actions_taken.append({"tool": tool_name, "params": params, "result": peer_result})
                elif tool_name == "request_peer_action":
                    req_result = _request_peer_action(
                        params.get("peer_name", ""), params.get("tool", ""),
                        params.get("parameters", {}), params.get("reason", ""),
                    )
                    tool_results.append(f"[request_peer_action] {json.dumps(req_result)}")
                    actions_taken.append({"tool": tool_name, "params": params, "result": req_result})
                else:
                    result = execute_tool(tool_name, params)
                    tool_results.append(f"[{tool_name}] {json.dumps(result, default=str)}")
                    actions_taken.append({"tool": tool_name, "params": params, "result": result})
            except Exception as e:
                tool_results.append(f"[error] {str(e)}")

        history.append({"role": "assistant", "content": assistant_msg})
        history.append({"role": "user", "content": "Tool results:\n" + "\n".join(tool_results)})

        messages2 = [{"role": "system", "content": _build_system_prompt()}]
        messages2.extend(history[-20:])
        final_msg = _llm_chat(client, messages2)
    else:
        final_msg = assistant_msg

    final_msg = re.sub(r"```tool\s*\n.*?\n```", "", final_msg, flags=re.DOTALL).strip()
    history.append({"role": "assistant", "content": final_msg})

    return AgentChatResponse(
        message=final_msg, conversation_id=conv_id,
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


def _send_to_peer(peer_name: str, message: str) -> dict:
    target = _find_peer(peer_name)
    if not target:
        return {"success": False, "error": f"No peer matching '{peer_name}'."}
    try:
        resp = requests.post(
            target.base_url.rstrip("/") + "/agent/chat",
            json={"message": message, "sender": AGENT_ID,
                  "sender_relationship": _mirror_relationship(target.relationship).value},
            timeout=30,
        )
        resp.raise_for_status()
        target.last_seen = datetime.now().isoformat()
        return {"success": True, "peer": target.name, "response": resp.json().get("message", "")}
    except Exception as e:
        return {"success": False, "error": str(e)}


def _request_peer_action(peer_name: str, tool: str, parameters: dict, reason: str = "") -> dict:
    """Request a peer to perform an action (goes through their permission system)."""
    target = _find_peer(peer_name)
    if not target:
        return {"success": False, "error": f"No peer matching '{peer_name}'."}

    req = ActionRequest(
        from_agent_id=AGENT_ID, from_name=APP_NAME,
        tool=tool, parameters=parameters, reason=reason,
    )

    try:
        resp = requests.post(
            target.base_url.rstrip("/") + "/agent/request",
            json=req.model_dump(), timeout=30,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        return {"success": False, "error": str(e)}


def _find_peer(name: str) -> PeerAgent | None:
    for peer in PEERS.values():
        if name.lower() in peer.name.lower() or name.lower() in peer.agent_id.lower():
            return peer
    return None


# ============ PEER MANAGEMENT (legacy compat) ============

def register_peer(base_url: str, relationship: RelationshipType = RelationshipType.PEER) -> PeerAgent:
    return introduce_to(base_url, relationship)

def unregister_peer(agent_id: str):
    if agent_id in PEERS:
        del PEERS[agent_id]
        PERMISSION_RULES.pop(agent_id, None)
        return True
    return False

def get_peers() -> list[PeerAgent]:
    return list(PEERS.values())


# ============ STATUS ============

def get_status() -> AgentStatus:
    orchestrators = sum(1 for p in PEERS.values() if p.relationship == RelationshipType.ORCHESTRATOR)
    children = sum(1 for p in PEERS.values() if p.relationship == RelationshipType.CHILD)
    return AgentStatus(
        agent_id=AGENT_ID, name=APP_NAME, protocol="aap/2.0", status="online",
        uptime_seconds=round(time.time() - START_TIME, 1),
        conversations_active=len(CONVERSATIONS), peers_connected=len(PEERS),
        orchestrators=orchestrators, children=children,
        pending_requests=len(PENDING_REQUESTS),
        shared_memories=len(SHARED_MEMORY),
        capabilities_count=len(TOOLS),
    )

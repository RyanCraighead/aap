"""Wire models for the Agentic App Protocol reference implementation."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, HttpUrl

# ============ ENUMS ============


class RelationshipType(str, Enum):
    PEER = "peer"
    ORCHESTRATOR = "orchestrator"
    CHILD = "child"


class RequestStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"


class PermissionLevel(str, Enum):
    ASK_ALWAYS = "ask_always"  # Always require user approval
    AUTO_APPROVE = "auto_approve"  # Auto-approve all actions from this peer
    TOOLS_ONLY = "tools_only"  # Auto-approve specific tools only


# ============ MANIFEST ============


class AgentCapability(BaseModel):
    name: str
    description: str
    parameters: dict = Field(default_factory=dict)
    examples: list[str] = Field(default_factory=list)
    requires_approval: bool = Field(
        default=False, description="If True, invoking this remotely always needs approval"
    )


class AgentManifest(BaseModel):
    protocol: str = "aap/2.0"
    name: str
    agent_id: str
    description: str
    version: str = "2.0.0"
    base_url: str
    capabilities: list[AgentCapability] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    icon: str = "🤖"
    accepts_introductions: bool = True
    accepts_orchestration: bool = True


# ============ CHAT ============


class AgentChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=16000)
    conversation_id: Optional[str] = None
    sender: Optional[str] = Field(None, description="Agent ID of sender")
    sender_relationship: Optional[str] = Field(None, description="peer/orchestrator/child")
    context: Optional[dict] = None


class AgentChatResponse(BaseModel):
    message: str
    conversation_id: str
    actions_taken: list[dict] = Field(default_factory=list)
    data: Optional[dict] = None
    suggestions: list[str] = Field(default_factory=list)
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# ============ EXECUTE ============


class AgentExecuteRequest(BaseModel):
    tool: str
    parameters: dict = Field(default_factory=dict)
    sender: Optional[str] = None


# ============ INTRODUCTION ============


class IntroductionRequest(BaseModel):
    """How agents meet. Can be direct or via an orchestrator."""

    from_agent_id: str
    from_name: str
    from_base_url: HttpUrl
    from_description: str = ""
    from_icon: str = "🤖"
    from_capabilities: list[str] = Field(default_factory=list)
    proposed_relationship: RelationshipType = RelationshipType.PEER
    introduced_by: Optional[str] = Field(
        None, description="Agent ID of the orchestrator introducing them"
    )
    message: str = Field(default="", description="Optional greeting or context")


class IntroductionResponse(BaseModel):
    accepted: bool
    agent_id: str
    name: str
    relationship: RelationshipType
    message: str = ""
    capabilities: list[str] = Field(default_factory=list)


# ============ ACTION REQUESTS (the permission system) ============


class ActionRequest(BaseModel):
    """A request from one agent to another to perform an action."""

    request_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    from_agent_id: str
    from_name: str
    tool: str = Field(..., description="The capability being requested")
    parameters: dict = Field(default_factory=dict)
    reason: str = Field(default="", description="Why this action is being requested")
    approved_by: Optional[str] = Field(
        None, description="Optional caller metadata. Does not grant permission."
    )


class ActionResponse(BaseModel):
    request_id: str
    status: RequestStatus
    result: object | None = None
    message: str = ""
    decided_by: str = Field(
        default="user", description="Who approved/denied: user, orchestrator, auto_rule"
    )


# ============ PERMISSIONS ============


class PermissionRule(BaseModel):
    """A rule defining what a specific peer is allowed to do."""

    peer_agent_id: str
    level: PermissionLevel = PermissionLevel.ASK_ALWAYS
    allowed_tools: list[str] = Field(
        default_factory=list, description="Only used when level=tools_only"
    )
    set_by: str = Field(
        default="user", description="Who set this rule: user or orchestrator agent_id"
    )


# ============ SHARED MEMORY ============


class MemoryEntry(BaseModel):
    """A piece of shared awareness between agents."""

    key: str
    value: str
    source_agent_id: str
    source_name: str = ""
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    ttl_seconds: Optional[int] = Field(None, gt=0, description="Auto-expire after N seconds")


class MemoryUpdateRequest(BaseModel):
    """Push a memory update to a peer."""

    entries: list[MemoryEntry]
    sender: str


class MemoryReadResponse(BaseModel):
    """Read shared memories."""

    entries: list[MemoryEntry]


# ============ DISCOVERY ============


class DiscoveryAnnouncement(BaseModel):
    """Broadcast presence for local network discovery."""

    agent_id: str
    name: str
    base_url: str
    description: str = ""
    icon: str = "🤖"
    tags: list[str] = Field(default_factory=list)
    protocol: str = "aap/2.0"
    accepts_introductions: bool = True


# ============ PEER (enriched) ============


class PeerAgent(BaseModel):
    agent_id: str
    name: str
    base_url: str
    description: str = ""
    capabilities: list[str] = Field(default_factory=list)
    icon: str = "🤖"
    relationship: RelationshipType = RelationshipType.PEER
    introduced_by: Optional[str] = Field(None, description="Orchestrator that introduced this peer")
    permission: PermissionLevel = PermissionLevel.ASK_ALWAYS
    allowed_tools: list[str] = Field(default_factory=list)
    last_seen: Optional[str] = None


class PeerRegisterRequest(BaseModel):
    base_url: HttpUrl
    relationship: RelationshipType = RelationshipType.PEER


# ============ STATUS ============


class AgentStatus(BaseModel):
    agent_id: str
    name: str
    protocol: str = "aap/2.0"
    status: str = "online"
    uptime_seconds: float = 0
    conversations_active: int = 0
    peers_connected: int = 0
    orchestrators: int = 0
    children: int = 0
    pending_requests: int = 0
    shared_memories: int = 0
    capabilities_count: int = 0
    chat_enabled: bool = False
    discovery_enabled: bool = False
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

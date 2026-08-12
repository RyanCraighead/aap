from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


class AAPModel(BaseModel):
    """Strict base for persisted and externally supplied AAP domain objects."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class RiskLevel(str, Enum):
    READ = "read"
    WRITE = "write"
    DESTRUCTIVE = "destructive"
    PRIVILEGED = "privileged"


class IntegrationMethod(str, Enum):
    OFFICIAL_API = "official_api"
    NATIVE_PLUGIN = "native_plugin"
    MCP = "mcp"
    WINDOWS_UIA = "windows_uia"
    DOM_CDP = "dom_cdp"
    INPUT_AUTOMATION = "input_automation"
    STATIC_ANALYSIS = "static_analysis"
    DYNAMIC_INSTRUMENTATION = "dynamic_instrumentation"


class BindingStatus(str, Enum):
    ATTACHED = "attached"
    STALE = "stale"
    DETACHED = "detached"
    BLOCKED = "blocked"


class AgentStatus(str, Enum):
    IDLE = "idle"
    WORKING = "working"
    WAITING = "waiting"
    OFFLINE = "offline"


class WorkflowStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


class NodeStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class GrantState(str, Enum):
    ACTIVE = "active"
    EXHAUSTED = "exhausted"
    EXPIRED = "expired"
    REVOKED = "revoked"


class ProcessSnapshot(AAPModel):
    pid: int = Field(gt=0)
    name: str
    exe: str | None = None
    username: str | None = None
    cmdline: list[str] = Field(default_factory=list)
    create_time: float | None = None
    status: str | None = None
    platform: str = "unknown"


class VerificationRule(AAPModel):
    kind: Literal["none", "process_alive", "file_exists", "uia_value", "custom"] = "none"
    config: dict[str, Any] = Field(default_factory=dict)


class Capability(AAPModel):
    id: str
    name: str
    description: str
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"})
    risk: RiskLevel = RiskLevel.READ
    requires_grant: bool = True
    operation: str
    verification: VerificationRule = Field(default_factory=VerificationRule)
    examples: list[str] = Field(default_factory=list)


class TargetSelector(AAPModel):
    executable_names: list[str] = Field(default_factory=list)
    publishers: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    min_version: str | None = None
    max_version: str | None = None
    executable_hashes: list[str] = Field(default_factory=list)


class AdapterManifest(AAPModel):
    schema_version: Literal["aap.adapter/1.0"] = "aap.adapter/1.0"
    id: str
    name: str
    version: str = "0.1.0"
    description: str = ""
    target: TargetSelector = Field(default_factory=TargetSelector)
    methods: list[IntegrationMethod] = Field(default_factory=list)
    capabilities: list[Capability] = Field(default_factory=list)
    plugin_id: str | None = None
    signed: bool = False
    enabled: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class AppBinding(AAPModel):
    id: str = Field(default_factory=lambda: new_id("binding"))
    process: ProcessSnapshot
    adapter_id: str
    agent_id: str
    display_name: str
    status: BindingStatus = BindingStatus.ATTACHED
    attached_at: datetime = Field(default_factory=utcnow)
    last_verified_at: datetime = Field(default_factory=utcnow)
    executable_fingerprint: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class LogicalAgent(AAPModel):
    id: str = Field(default_factory=lambda: new_id("agent"))
    name: str
    role: str = "application_agent"
    description: str = ""
    system_prompt: str
    model_profile_id: str = "model_default"
    binding_id: str | None = None
    capability_ids: list[str] = Field(default_factory=list)
    status: AgentStatus = AgentStatus.IDLE
    created_at: datetime = Field(default_factory=utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ModelProfile(AAPModel):
    id: str = Field(default_factory=lambda: new_id("model"))
    name: str
    provider: Literal["echo", "openai_compatible"] = "echo"
    base_url: str | None = None
    model: str = "echo"
    api_key_env: str | None = None
    temperature: float = 0.2
    max_tokens: int = Field(default=4096, ge=1)
    concurrency: int = 1
    timeout_seconds: float = Field(default=120.0, gt=0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("concurrency")
    @classmethod
    def positive_concurrency(cls, value: int) -> int:
        if value < 1:
            raise ValueError("concurrency must be at least 1")
        return value


class AgentMessage(AAPModel):
    role: Literal["system", "user", "assistant", "agent", "tool"]
    content: str
    name: str | None = None
    timestamp: datetime = Field(default_factory=utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentTurnResult(AAPModel):
    agent_id: str
    context_id: str
    message: str
    proposed_actions: list[dict[str, Any]] = Field(default_factory=list)
    model_profile_id: str
    created_at: datetime = Field(default_factory=utcnow)


class WorkflowNode(AAPModel):
    id: str
    name: str
    kind: Literal["agent", "app_action", "merge", "human_gate"]
    depends_on: list[str] = Field(default_factory=list)
    agent_id: str | None = None
    binding_id: str | None = None
    capability_id: str | None = None
    grant_id: str | None = None
    prompt: str = ""
    parameters: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkflowSpec(AAPModel):
    id: str = Field(default_factory=lambda: new_id("workflow"))
    name: str
    description: str = ""
    nodes: list[WorkflowNode]
    execution_mode: Literal["dag", "sequential"] = "dag"
    created_at: datetime = Field(default_factory=utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_node_ids(self) -> "WorkflowSpec":
        ids = [node.id for node in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("workflow node ids must be unique")
        known = set(ids)
        for node in self.nodes:
            missing = set(node.depends_on) - known
            if missing:
                raise ValueError(f"node {node.id} depends on unknown nodes: {sorted(missing)}")
        return self


class NodeRun(AAPModel):
    node_id: str
    status: NodeStatus = NodeStatus.PENDING
    started_at: datetime | None = None
    finished_at: datetime | None = None
    output: Any = None
    error: str | None = None


class WorkflowRun(AAPModel):
    id: str = Field(default_factory=lambda: new_id("run"))
    workflow_id: str
    status: WorkflowStatus = WorkflowStatus.PENDING
    node_runs: dict[str, NodeRun]
    input: dict[str, Any] = Field(default_factory=dict)
    output: Any = None
    error: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class CapabilityGrant(AAPModel):
    id: str = Field(default_factory=lambda: new_id("grant"))
    issuer_fingerprint: str
    subject_agent_id: str
    audience_agent_id: str
    capability_ids: list[str] = Field(min_length=1)
    constraints: dict[str, Any] = Field(default_factory=dict)
    max_invocations: int = Field(default=1, ge=1, le=10_000)
    used_invocations: int = Field(default=0, ge=0)
    issued_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime = Field(default_factory=lambda: utcnow() + timedelta(minutes=15))
    nonce: str
    reason: str = ""
    state: GrantState = GrantState.ACTIVE
    signature: str = ""

    @model_validator(mode="after")
    def valid_usage_state(self) -> "CapabilityGrant":
        if self.used_invocations > self.max_invocations:
            raise ValueError("used_invocations cannot exceed max_invocations")
        return self

    def signed_payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "issuer_fingerprint": self.issuer_fingerprint,
            "subject_agent_id": self.subject_agent_id,
            "audience_agent_id": self.audience_agent_id,
            "capability_ids": self.capability_ids,
            "constraints": self.constraints,
            "max_invocations": self.max_invocations,
            "used_invocations": self.used_invocations,
            "state": self.state.value,
            "issued_at": self.issued_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
            "nonce": self.nonce,
            "reason": self.reason,
        }


class AuditEvent(AAPModel):
    id: str = Field(default_factory=lambda: new_id("audit"))
    sequence: int | None = None
    timestamp: datetime = Field(default_factory=utcnow)
    actor: str
    action: str
    target: str
    details: dict[str, Any] = Field(default_factory=dict)
    previous_hash: str = ""
    event_hash: str = ""
    signature: str = ""


class PluginSkill(AAPModel):
    name: str
    path: str
    description: str
    license: str | None = None
    compatibility: str | None = None
    allowed_tools: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    content_sha256: str


class MCPServerConfig(AAPModel):
    name: str
    type: Literal["stdio", "streamable-http", "sse"]
    config: dict[str, Any]


class PluginRecord(AAPModel):
    id: str
    name: str
    root: str
    schema_uri: str
    version: str | None = None
    description: str = ""
    skills: list[PluginSkill] = Field(default_factory=list)
    mcp_servers: list[MCPServerConfig] = Field(default_factory=list)
    adapter_manifest: AdapterManifest | None = None
    valid: bool = True
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ForgeSignal(AAPModel):
    category: str
    value: str
    confidence: float = Field(ge=0, le=1)
    evidence: list[str] = Field(default_factory=list)


class ForgeSurface(AAPModel):
    method: IntegrationMethod
    score: float = Field(ge=0, le=1)
    description: str
    evidence: list[str] = Field(default_factory=list)
    safe_default: bool = True


class ForgeReport(AAPModel):
    id: str = Field(default_factory=lambda: new_id("forge"))
    process: ProcessSnapshot
    signals: list[ForgeSignal] = Field(default_factory=list)
    surfaces: list[ForgeSurface] = Field(default_factory=list)
    candidate_adapter: AdapterManifest
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utcnow)


class DashboardSnapshot(AAPModel):
    version: str
    identity_fingerprint: str
    bindings: int
    agents: int
    workflows: int
    active_grants: int
    plugins: int
    a2a_available: bool
    model_profiles: int
    recent_audit: list[AuditEvent] = Field(default_factory=list)

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Query
from pydantic import Field

from . import __version__
from .models import (
    AAPModel,
    CapabilityGrant,
    DashboardSnapshot,
    LogicalAgent,
    ModelProfile,
    WorkflowSpec,
    utcnow,
)
from .services import Services


class AttachRequest(AAPModel):
    pid: int = Field(gt=0)
    adapter_id: str = Field(default="builtin.generic-process", min_length=1, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)


class ForgeRequest(AAPModel):
    pid: int = Field(gt=0)
    include_static_inspection: bool = False
    include_uia_probe: bool = True


class ChatRequest(AAPModel):
    message: str = Field(min_length=1, max_length=100_000)
    context_id: str | None = Field(default=None, max_length=200)


class AgentCreateRequest(AAPModel):
    name: str = Field(min_length=1, max_length=200)
    role: str = Field(default="specialist", min_length=1, max_length=100)
    description: str = Field(default="", max_length=4_000)
    system_prompt: str = Field(min_length=1, max_length=100_000)
    model_profile_id: str = Field(default="model_default", min_length=1, max_length=200)
    binding_id: str | None = Field(default=None, max_length=200)
    capability_ids: list[str] = Field(default_factory=list, max_length=1_000)


class VirtualSwarmRequest(AAPModel):
    name: str = Field(default="Local App Swarm", min_length=1, max_length=200)
    model_profile_id: str = Field(default="model_default", min_length=1, max_length=200)
    binding_id: str | None = Field(default=None, max_length=200)


class GrantIssueRequest(AAPModel):
    subject_agent_id: str = Field(min_length=1, max_length=200)
    audience_agent_id: str = Field(min_length=1, max_length=200)
    capability_ids: list[str] = Field(min_length=1, max_length=1_000)
    constraints: dict[str, Any] = Field(default_factory=dict)
    max_invocations: int = Field(default=1, ge=1, le=10_000)
    expires_in_seconds: int = Field(default=900, ge=1, le=7 * 24 * 60 * 60)
    reason: str = Field(default="", max_length=4_000)


class ActionExecuteRequest(AAPModel):
    binding_id: str = Field(min_length=1, max_length=200)
    caller_agent_id: str = Field(min_length=1, max_length=200)
    capability_id: str = Field(min_length=1, max_length=300)
    parameters: dict[str, Any] = Field(default_factory=dict)
    grant_id: str = Field(min_length=1, max_length=200)


class WorkflowRunRequest(AAPModel):
    input: dict[str, Any] = Field(default_factory=dict)


class GateRequest(AAPModel):
    approved: bool
    note: str = Field(default="", max_length=4_000)


def create_api_router(services: Services, app: FastAPI) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/session")
    def session() -> dict[str, Any]:
        return {
            "csrf_token": services.settings.csrf_token,
            "loopback_only": not services.settings.allow_remote,
            "identity_fingerprint": services.identity.fingerprint,
        }

    @router.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "identity": services.identity.fingerprint,
            "a2a": services.a2a.diagnostic,
        }

    @router.get("/dashboard", response_model=DashboardSnapshot)
    def dashboard() -> DashboardSnapshot:
        active = sum(grant.state.value == "active" for grant in services.grants.list())
        return DashboardSnapshot(
            version=__version__,
            identity_fingerprint=services.identity.fingerprint,
            bindings=len(services.registry.bindings()),
            agents=len(services.registry.agents()),
            workflows=len(services.orchestrator.list()),
            active_grants=active,
            plugins=len(services.plugins.list()),
            a2a_available=services.a2a.available,
            model_profiles=len(services.models.list()),
            recent_audit=services.audit.list(limit=8),
        )

    @router.get("/processes")
    def processes(
        query: str = Query(default="", max_length=200),
        limit: int = Query(default=200, ge=1, le=1000),
    ) -> dict[str, Any]:
        return {"processes": [item.model_dump(mode="json") for item in services.discovery.list(query, limit)]}

    @router.get("/adapters")
    def adapters() -> dict[str, Any]:
        return {"adapters": [item.model_dump(mode="json") for item in services.adapters.manifests()]}

    @router.post("/forge/analyze")
    def forge_analyze(request: ForgeRequest) -> dict[str, Any]:
        report = services.forge.analyze(
            request.pid,
            include_static_inspection=request.include_static_inspection,
            include_uia_probe=request.include_uia_probe,
        )
        services.db.upsert("forge_report", report.id, report)
        services.audit.record(
            "local-user",
            "forge.analyze",
            report.id,
            {"pid": request.pid, "process": report.process.name},
        )
        return report.model_dump(mode="json")

    @router.get("/bindings")
    def bindings() -> dict[str, Any]:
        return {"bindings": [item.model_dump(mode="json") for item in services.registry.bindings()]}

    @router.post("/bindings")
    def attach(request: AttachRequest) -> dict[str, Any]:
        binding, agent = services.registry.attach(
            request.pid,
            adapter_id=request.adapter_id,
            display_name=request.display_name,
        )
        services.a2a.mount_agent(app, agent)
        return {
            "binding": binding.model_dump(mode="json"),
            "agent": agent.model_dump(mode="json"),
            "a2a_card": services.a2a.describe_agent_card(agent).as_dict(),
        }

    @router.post("/bindings/{binding_id}/detach")
    def detach(binding_id: str) -> dict[str, Any]:
        binding = services.registry.detach(binding_id)
        services.a2a.unmount_agent(app, binding.agent_id)
        return binding.model_dump(mode="json")

    @router.get("/agents")
    def agents() -> dict[str, Any]:
        return {"agents": [item.model_dump(mode="json") for item in services.registry.agents()]}

    @router.post("/agents")
    def create_agent(request: AgentCreateRequest) -> dict[str, Any]:
        if request.binding_id:
            services.registry.get_binding(request.binding_id)
        services.models.get(request.model_profile_id)
        agent = services.registry.save_agent(
            LogicalAgent(
                name=request.name,
                role=request.role,
                description=request.description,
                system_prompt=request.system_prompt,
                model_profile_id=request.model_profile_id,
                binding_id=request.binding_id,
                capability_ids=request.capability_ids,
            )
        )
        services.audit.record("local-user", "agent.create", agent.id, {"role": agent.role})
        services.a2a.mount_agent(app, agent)
        return agent.model_dump(mode="json")

    @router.delete("/agents/{agent_id}")
    def delete_agent(agent_id: str) -> dict[str, Any]:
        if agent_id == "aap-control-plane":
            raise HTTPException(status_code=400, detail="the AAP control-plane agent is reserved")
        deleted = services.registry.delete_agent(agent_id)
        if deleted:
            services.a2a.unmount_agent(app, agent_id)
        return {"deleted": deleted}

    @router.post("/agents/{agent_id}/chat")
    async def chat(agent_id: str, request: ChatRequest) -> dict[str, Any]:
        turn = await services.runtime.run_turn(
            agent_id, request.message, context_id=request.context_id
        )
        return turn.model_dump(mode="json")

    @router.post("/virtual-swarms")
    def create_virtual_swarm(request: VirtualSwarmRequest) -> dict[str, Any]:
        services.models.get(request.model_profile_id)
        agents, workflow = services.orchestrator.create_virtual_swarm(
            name=request.name,
            model_profile_id=request.model_profile_id,
            binding_id=request.binding_id,
        )
        for agent in agents:
            services.a2a.mount_agent(app, agent)
        return {
            "agents": [agent.model_dump(mode="json") for agent in agents],
            "workflow": workflow.model_dump(mode="json"),
        }

    @router.get("/models")
    def models() -> dict[str, Any]:
        return {"models": [item.model_dump(mode="json") for item in services.models.list()]}

    @router.put("/models/{profile_id}")
    def save_model(profile_id: str, profile: ModelProfile) -> dict[str, Any]:
        if profile.id != profile_id:
            raise HTTPException(status_code=400, detail="profile id does not match URL")
        return services.models.save(profile).model_dump(mode="json")

    @router.get("/workflows")
    def workflows() -> dict[str, Any]:
        return {"workflows": [item.model_dump(mode="json") for item in services.orchestrator.list()]}

    @router.post("/workflows")
    def save_workflow(workflow: WorkflowSpec) -> dict[str, Any]:
        return services.orchestrator.save(workflow).model_dump(mode="json")

    @router.post("/workflows/{workflow_id}/run")
    async def run_workflow(workflow_id: str, request: WorkflowRunRequest) -> dict[str, Any]:
        run = await services.orchestrator.run(workflow_id, request.input)
        return run.model_dump(mode="json")

    @router.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        return services.orchestrator.get_run(run_id).model_dump(mode="json")

    @router.post("/runs/{run_id}/gates/{node_id}")
    async def resolve_gate(run_id: str, node_id: str, request: GateRequest) -> dict[str, Any]:
        run = await services.orchestrator.resolve_gate(
            run_id, node_id, request.approved, request.note
        )
        return run.model_dump(mode="json")

    @router.get("/grants")
    def grants() -> dict[str, Any]:
        return {"grants": [item.model_dump(mode="json") for item in services.grants.list()]}

    @router.post("/grants", response_model=CapabilityGrant)
    def issue_grant(request: GrantIssueRequest) -> CapabilityGrant:
        services.registry.get_agent(request.subject_agent_id)
        audience = services.registry.get_agent(request.audience_agent_id)
        undeclared = sorted(set(request.capability_ids) - set(audience.capability_ids))
        if undeclared:
            raise HTTPException(
                status_code=400,
                detail=f"audience agent does not declare capabilities: {undeclared}",
            )
        return services.grants.issue(
            subject_agent_id=request.subject_agent_id,
            audience_agent_id=request.audience_agent_id,
            capability_ids=request.capability_ids,
            constraints=request.constraints,
            max_invocations=request.max_invocations,
            expires_at=utcnow() + timedelta(seconds=request.expires_in_seconds),
            reason=request.reason,
        )

    @router.post("/grants/{grant_id}/revoke")
    def revoke_grant(grant_id: str) -> dict[str, Any]:
        return services.grants.revoke(grant_id).model_dump(mode="json")

    @router.post("/actions/execute")
    async def execute_action(request: ActionExecuteRequest) -> dict[str, Any]:
        result = await services.actions.execute(
            binding_id=request.binding_id,
            caller_agent_id=request.caller_agent_id,
            capability_id=request.capability_id,
            parameters=request.parameters,
            grant_id=request.grant_id,
        )
        return result.model_dump(mode="json")

    @router.get("/plugins")
    def plugins() -> dict[str, Any]:
        return {"plugins": [item.model_dump(mode="json") for item in services.plugins.list()]}

    @router.post("/plugins/scan")
    def scan_plugins() -> dict[str, Any]:
        records = services.plugins.scan()
        return {"plugins": [item.model_dump(mode="json") for item in records]}

    @router.get("/plugins/{plugin_id}/skills/{skill_name}")
    def activate_plugin_skill(plugin_id: str, skill_name: str) -> dict[str, Any]:
        return services.plugins.read_skill(plugin_id, skill_name)

    @router.get("/audit")
    def audit(limit: int = Query(default=100, ge=1, le=5000)) -> dict[str, Any]:
        return {"events": [item.model_dump(mode="json") for item in services.audit.list(limit)]}

    @router.get("/audit/verify")
    def verify_audit() -> dict[str, Any]:
        return services.audit.verify_chain()

    @router.get("/a2a/status")
    def a2a_status() -> dict[str, Any]:
        return {
            "available": services.a2a.available,
            "diagnostic": services.a2a.diagnostic,
            "cards": len(services.a2a.list_cards()),
        }

    @router.get("/a2a/cards")
    def a2a_cards() -> dict[str, Any]:
        return {"cards": services.a2a.list_cards()}

    return router

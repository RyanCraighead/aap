from __future__ import annotations

import hmac
import json
from dataclasses import dataclass
from typing import Any

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .config import Settings
from .models import AgentStatus, LogicalAgent
from .registry import AppRegistry
from .runtime import LogicalAgentRuntime


APP_BINDING_EXTENSION = "https://ryancraighead.com/aap/extensions/app-binding/v1"
AUTHORITY_EXTENSION = "https://ryancraighead.com/aap/extensions/authority-grant/v1"
WORKFLOW_EXTENSION = "https://ryancraighead.com/aap/extensions/workflow/v1"

_EXTENSION_DESCRIPTIONS = {
    APP_BINDING_EXTENSION: "Identifies the concrete application binding represented by this agent.",
    AUTHORITY_EXTENSION: (
        "Carries or references a signed, constrained AAP capability grant for side effects."
    ),
    WORKFLOW_EXTENSION: "Correlates this A2A task with an AAP workflow DAG node.",
}


class A2AUnavailable(RuntimeError):
    pass


class BearerMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, token: str | None) -> None:
        super().__init__(app)
        self.token = token

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        if self.token and not request.url.path.endswith("/.well-known/agent-card.json"):
            authorization = request.headers.get("authorization", "")
            if not hmac.compare_digest(authorization, f"Bearer {self.token}"):
                return JSONResponse({"detail": "A2A authentication required"}, status_code=401)
        return await call_next(request)


@dataclass(slots=True)
class CardDescription:
    agent_id: str
    name: str
    description: str
    endpoint: str
    skills: list[dict[str, Any]]
    protocol_version: str = "1.0"
    extension_uris: tuple[str, ...] = (APP_BINDING_EXTENSION, AUTHORITY_EXTENSION)

    def as_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "name": self.name,
            "description": self.description,
            "endpoint": self.endpoint,
            "protocol_version": self.protocol_version,
            "skills": self.skills,
            "extensions": list(self.extension_uris),
        }


class A2AGateway:
    """Official A2A 1.0 server projection for the host and each logical app agent."""

    def __init__(
        self,
        settings: Settings,
        registry: AppRegistry,
        runtime: LogicalAgentRuntime,
    ) -> None:
        self.settings = settings
        self.registry = registry
        self.runtime = runtime
        self._mounted: set[str] = set()
        self._import_error: str | None = None
        try:
            import a2a  # noqa: F401
        except Exception as exc:  # pragma: no cover - depends on optional runtime package
            self._import_error = str(exc)

    @property
    def available(self) -> bool:
        return self.settings.enable_a2a and self._import_error is None

    @property
    def diagnostic(self) -> str:
        if not self.settings.enable_a2a:
            return "disabled by AAP_ENABLE_A2A"
        if self._import_error:
            return f"a2a-sdk unavailable: {self._import_error}"
        return "A2A 1.0 gateway available"

    def describe_host_card(self) -> CardDescription:
        return CardDescription(
            agent_id="aap-control-plane",
            name="AAP Control Plane",
            description=(
                "Projects agents onto explicitly selected applications, coordinates logical agents, "
                "and enforces user-issued capability grants."
            ),
            endpoint=f"{self.settings.base_url}/a2a/host",
            skills=[
                {
                    "id": "coordinate_app_swarm",
                    "name": "Coordinate app swarm",
                    "description": "Plan and coordinate work across user-approved projected app agents.",
                    "tags": ["aap", "orchestration", "applications"],
                }
            ],
            extension_uris=(APP_BINDING_EXTENSION, AUTHORITY_EXTENSION, WORKFLOW_EXTENSION),
        )

    def describe_agent_card(self, agent: LogicalAgent) -> CardDescription:
        skills = [
            {
                "id": capability_id,
                "name": capability_id.replace(".", " ").replace("_", " ").title(),
                "description": "AAP adapter capability. Execution requires a signed capability grant.",
                "tags": ["aap", "app-binding", "grant-required"],
            }
            for capability_id in agent.capability_ids
        ]
        if not skills:
            skills = [
                {
                    "id": "reason_about_application",
                    "name": "Reason about application",
                    "description": "Analyze the bound application without performing side effects.",
                    "tags": ["aap", "logical-agent"],
                }
            ]
        return CardDescription(
            agent_id=agent.id,
            name=agent.name,
            description=agent.description or agent.system_prompt[:250],
            endpoint=f"{self.settings.base_url}/a2a/agents/{agent.id}",
            skills=skills,
        )

    def list_cards(self) -> list[dict[str, Any]]:
        return [self.describe_host_card().as_dict()] + [
            self.describe_agent_card(agent).as_dict()
            for agent in self.registry.agents()
            if agent.status != AgentStatus.OFFLINE
        ]

    def mount_all(self, app: Any) -> None:
        if not self.available:
            return
        self.mount_host(app)
        for agent in self.registry.agents():
            if agent.status != AgentStatus.OFFLINE:
                self.mount_agent(app, agent)

    def mount_host(self, app: Any) -> None:
        key = "host"
        if key in self._mounted or not self.available:
            return
        host_agent = LogicalAgent(
            id="aap-control-plane",
            name="AAP Control Plane",
            role="orchestrator",
            description=self.describe_host_card().description,
            system_prompt=(
                "You are the AAP control-plane agent. Explain and coordinate the app swarm, but do not "
                "attach processes or execute capabilities without an explicit local user operation and grant."
            ),
            model_profile_id="model_default",
        )
        self.registry.save_agent(host_agent)
        app.mount("/a2a/host", self._build_subapp(host_agent, self.describe_host_card()))
        self._mounted.add(key)

    def mount_agent(self, app: Any, agent: LogicalAgent) -> None:
        key = agent.id
        if key in self._mounted or not self.available:
            return
        card = self.describe_agent_card(agent)
        app.mount(f"/a2a/agents/{agent.id}", self._build_subapp(agent, card))
        self._mounted.add(key)

    def unmount_agent(self, app: Any, agent_id: str) -> None:
        prefix = f"/a2a/agents/{agent_id}"
        app.router.routes[:] = [
            route for route in app.router.routes if getattr(route, "path", None) != prefix
        ]
        self._mounted.discard(agent_id)

    def _build_subapp(self, agent: LogicalAgent, description: CardDescription) -> Starlette:
        try:
            from a2a.server.request_handlers import DefaultRequestHandler
            from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
            from a2a.server.tasks import InMemoryTaskStore
            from a2a.types import (
                AgentCapabilities,
                AgentCard,
                AgentExtension,
                AgentInterface,
                AgentSkill,
                HTTPAuthSecurityScheme,
                SecurityRequirement,
                SecurityScheme,
                StringList,
                TaskNotCancelableError,
            )
        except Exception as exc:  # pragma: no cover
            raise A2AUnavailable(str(exc)) from exc

        gateway = self

        from a2a.helpers import (
            get_message_text,
            new_task_from_user_message,
            new_text_message,
            new_text_part,
        )
        from a2a.server.agent_execution import AgentExecutor, RequestContext
        from a2a.server.events import EventQueue
        from a2a.server.tasks import TaskUpdater
        from a2a.types import TaskState

        class ProjectedAgentExecutor(AgentExecutor):
            async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
                task = context.current_task or new_task_from_user_message(context.message)
                if not context.current_task:
                    await event_queue.enqueue_event(task)
                updater = TaskUpdater(
                    event_queue=event_queue,
                    task_id=task.id,
                    context_id=task.context_id,
                )
                await updater.update_status(
                    state=TaskState.TASK_STATE_WORKING,
                    message=new_text_message("AAP logical agent is processing the task."),
                )
                query = get_message_text(context.message) or ""
                turn = await gateway.runtime.run_turn(
                    agent.id,
                    query,
                    context_id=f"a2a:{task.context_id}",
                    metadata={"a2a_task_id": task.id, "a2a_context_id": task.context_id},
                )
                artifact = {
                    "message": turn.message,
                    "proposed_actions": turn.proposed_actions,
                    "agent_id": agent.id,
                }
                await updater.add_artifact(
                    parts=[
                        new_text_part(
                            text=json.dumps(artifact, ensure_ascii=False),
                            media_type="application/json",
                        )
                    ]
                )
                await updater.update_status(
                    state=TaskState.TASK_STATE_COMPLETED,
                    message=new_text_message("AAP logical-agent turn completed."),
                )

            async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
                raise TaskNotCancelableError(
                    "The current logical-agent turn cannot be interrupted safely."
                )

        skills = [
            AgentSkill(
                id=item["id"],
                name=item["name"],
                description=item["description"],
                input_modes=["text/plain", "application/json"],
                output_modes=["text/plain", "application/json"],
                tags=item.get("tags", []),
                examples=[],
            )
            for item in description.skills
        ]
        extensions = [
            AgentExtension(
                uri=uri,
                description=_EXTENSION_DESCRIPTIONS[uri],
                required=False,
                params={
                    "agent_id": description.agent_id,
                    "profile_version": "1",
                },
            )
            for uri in description.extension_uris
        ]

        security_schemes: dict[str, Any] = {}
        security_requirements: list[Any] = []
        if self.settings.a2a_bearer_token:
            security_schemes = {
                "aapBearer": SecurityScheme(
                    http_auth_security_scheme=HTTPAuthSecurityScheme(
                        description="AAP deployment bearer token",
                        scheme="bearer",
                        bearer_format="opaque",
                    )
                )
            }
            security_requirements = [
                SecurityRequirement(schemes={"aapBearer": StringList()})
            ]

        card = AgentCard(
            name=description.name,
            description=description.description,
            version="0.3.0",
            documentation_url=(
                "https://github.com/RyanCraighead/aap/blob/master/docs/A2A_INTEGRATION.md"
            ),
            default_input_modes=["text/plain", "application/json"],
            default_output_modes=["text/plain", "application/json"],
            capabilities=AgentCapabilities(
                streaming=True,
                extended_agent_card=False,
                extensions=extensions,
            ),
            security_schemes=security_schemes,
            security_requirements=security_requirements,
            supported_interfaces=[
                AgentInterface(
                    protocol_binding="JSONRPC",
                    url=description.endpoint,
                    protocol_version="1.0",
                )
            ],
            skills=skills,
        )
        handler = DefaultRequestHandler(
            agent_executor=ProjectedAgentExecutor(),
            task_store=InMemoryTaskStore(),
            agent_card=card,
        )
        routes = [*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/")]
        subapp = Starlette(routes=routes)
        subapp.add_middleware(BearerMiddleware, token=self.settings.a2a_bearer_token)
        return subapp

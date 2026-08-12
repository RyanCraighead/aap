from __future__ import annotations

import asyncio
import json
import re
from collections import deque
from typing import Any

from .audit import AuditService
from .db import Database
from .models import (
    LogicalAgent,
    NodeRun,
    NodeStatus,
    WorkflowNode,
    WorkflowRun,
    WorkflowSpec,
    WorkflowStatus,
    new_id,
    utcnow,
)
from .registry import ActionService, AppRegistry
from .runtime import LogicalAgentRuntime

_TEMPLATE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")


class WorkflowError(RuntimeError):
    pass


class WorkflowOrchestrator:
    WORKFLOW_KIND = "workflow"
    RUN_KIND = "workflow_run"

    def __init__(
        self,
        db: Database,
        registry: AppRegistry,
        runtime: LogicalAgentRuntime,
        actions: ActionService,
        audit: AuditService,
    ) -> None:
        self.db = db
        self.registry = registry
        self.runtime = runtime
        self.actions = actions
        self.audit = audit

    def save(self, workflow: WorkflowSpec) -> WorkflowSpec:
        self.validate(workflow)
        self.db.upsert(self.WORKFLOW_KIND, workflow.id, workflow)
        self.audit.record(
            "local-user", "workflow.save", workflow.id, {"nodes": len(workflow.nodes)}
        )
        return workflow

    def list(self) -> list[WorkflowSpec]:
        return self.db.list(self.WORKFLOW_KIND, WorkflowSpec)

    def get(self, workflow_id: str) -> WorkflowSpec:
        workflow = self.db.get(self.WORKFLOW_KIND, workflow_id, WorkflowSpec)
        if not workflow:
            raise WorkflowError("workflow not found")
        return workflow

    def get_run(self, run_id: str) -> WorkflowRun:
        run = self.db.get(self.RUN_KIND, run_id, WorkflowRun)
        if not run:
            raise WorkflowError("workflow run not found")
        return run

    def validate(self, workflow: WorkflowSpec) -> list[str]:
        if not workflow.nodes:
            raise WorkflowError("workflow must contain at least one node")
        node_map = {node.id: node for node in workflow.nodes}
        indegree = {node.id: 0 for node in workflow.nodes}
        outgoing: dict[str, list[str]] = {node.id: [] for node in workflow.nodes}
        for node in workflow.nodes:
            for dependency in node.depends_on:
                if dependency == node.id:
                    raise WorkflowError(f"node {node.id} cannot depend on itself")
                indegree[node.id] += 1
                outgoing[dependency].append(node.id)
            if node.kind == "agent" and not node.agent_id:
                raise WorkflowError(f"agent node {node.id} requires agent_id")
            if node.kind == "app_action" and not all(
                [node.agent_id, node.binding_id, node.capability_id, node.grant_id]
            ):
                raise WorkflowError(
                    f"app_action node {node.id} requires agent_id, binding_id, "
                    "capability_id, and grant_id"
                )
        queue = deque(sorted(node_id for node_id, degree in indegree.items() if degree == 0))
        order: list[str] = []
        while queue:
            current = queue.popleft()
            order.append(current)
            for child in outgoing[current]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    queue.append(child)
        if len(order) != len(node_map):
            raise WorkflowError("workflow contains a dependency cycle")
        return order

    async def run(
        self, workflow_id: str, input_data: dict[str, Any] | None = None
    ) -> WorkflowRun:
        workflow = self.get(workflow_id)
        self.validate(workflow)
        run = WorkflowRun(
            workflow_id=workflow.id,
            node_runs={node.id: NodeRun(node_id=node.id) for node in workflow.nodes},
            input=input_data or {},
            status=WorkflowStatus.RUNNING,
            started_at=utcnow(),
        )
        self._persist_run(run)
        self.audit.record(
            "orchestrator", "workflow.start", run.id, {"workflow": workflow.id}
        )
        return await self._drive(workflow, run)

    async def resume(self, run_id: str) -> WorkflowRun:
        run = self.get_run(run_id)
        if run.status not in {WorkflowStatus.RUNNING, WorkflowStatus.WAITING_APPROVAL}:
            raise WorkflowError(f"workflow run cannot resume from {run.status.value}")
        if any(
            node_run.status == NodeStatus.WAITING_APPROVAL
            for node_run in run.node_runs.values()
        ):
            run.status = WorkflowStatus.WAITING_APPROVAL
            self._persist_run(run)
            return run
        workflow = self.get(run.workflow_id)
        run.status = WorkflowStatus.RUNNING
        self._persist_run(run)
        return await self._drive(workflow, run)

    async def _drive(self, workflow: WorkflowSpec, run: WorkflowRun) -> WorkflowRun:
        try:
            while True:
                pending = [
                    node
                    for node in workflow.nodes
                    if run.node_runs[node.id].status == NodeStatus.PENDING
                ]
                if not pending:
                    break
                ready = [
                    node
                    for node in pending
                    if all(
                        run.node_runs[dependency].status == NodeStatus.COMPLETED
                        for dependency in node.depends_on
                    )
                ]
                if not ready:
                    failed_dependencies = [
                        node
                        for node in pending
                        if any(
                            run.node_runs[dependency].status
                            in {NodeStatus.FAILED, NodeStatus.SKIPPED}
                            for dependency in node.depends_on
                        )
                    ]
                    for node in failed_dependencies:
                        run.node_runs[node.id].status = NodeStatus.SKIPPED
                        run.node_runs[node.id].error = "dependency failed or was skipped"
                        run.node_runs[node.id].finished_at = utcnow()
                    if failed_dependencies:
                        self._persist_run(run)
                        continue
                    raise WorkflowError("workflow cannot make progress")

                if workflow.execution_mode == "sequential":
                    ready = ready[:1]
                results = await asyncio.gather(
                    *(self._run_node(run, node) for node in ready),
                    return_exceptions=True,
                )
                for node, result in zip(ready, results, strict=True):
                    if isinstance(result, Exception):
                        node_run = run.node_runs[node.id]
                        node_run.status = NodeStatus.FAILED
                        node_run.error = str(result)
                        node_run.finished_at = utcnow()
                        self.audit.record(
                            "orchestrator",
                            "workflow.node.failed",
                            f"{run.id}:{node.id}",
                            {
                                "error": str(result),
                                "error_type": result.__class__.__name__,
                            },
                        )
                self._persist_run(run)
                if any(
                    item.status == NodeStatus.WAITING_APPROVAL
                    for item in run.node_runs.values()
                ):
                    run.status = WorkflowStatus.WAITING_APPROVAL
                    self._persist_run(run)
                    return run

            return self._finalize(workflow, run)
        except Exception as exc:
            run.status = WorkflowStatus.FAILED
            run.error = str(exc)
            run.finished_at = utcnow()
            self._persist_run(run)
            self.audit.record(
                "orchestrator", "workflow.fail", run.id, {"error": str(exc)}
            )
            return run

    def _finalize(self, workflow: WorkflowSpec, run: WorkflowRun) -> WorkflowRun:
        failed = [
            item for item in run.node_runs.values() if item.status == NodeStatus.FAILED
        ]
        run.finished_at = utcnow()
        if failed:
            run.status = WorkflowStatus.FAILED
            run.error = "; ".join(item.error or item.node_id for item in failed)
        else:
            run.status = WorkflowStatus.COMPLETED
            terminal_nodes = [
                node
                for node in workflow.nodes
                if not any(node.id in other.depends_on for other in workflow.nodes)
            ]
            run.output = {
                node.id: run.node_runs[node.id].output for node in terminal_nodes
            }
        self._persist_run(run)
        self.audit.record(
            "orchestrator",
            "workflow.finish",
            run.id,
            {"status": run.status.value},
        )
        return run

    async def _run_node(self, run: WorkflowRun, node: WorkflowNode) -> None:
        node_run = run.node_runs[node.id]
        node_run.status = NodeStatus.RUNNING
        node_run.started_at = utcnow()
        self._persist_run(run)
        dependency_outputs = {
            dependency: run.node_runs[dependency].output for dependency in node.depends_on
        }
        if node.kind == "agent":
            prompt = self._render(node.prompt, run.input, dependency_outputs)
            turn = await self.runtime.run_turn(
                node.agent_id or "",
                prompt,
                context_id=f"{run.id}:{node.id}",
                metadata={"workflow_id": run.workflow_id, "node_id": node.id},
            )
            node_run.output = turn.model_dump(mode="json")
        elif node.kind == "app_action":
            params = self._render_values(node.parameters, run.input, dependency_outputs)
            result = await self.actions.execute(
                binding_id=node.binding_id or "",
                caller_agent_id=node.agent_id or "",
                capability_id=node.capability_id or "",
                parameters=params,
                grant_id=node.grant_id or "",
            )
            node_run.output = result.model_dump(mode="json")
        elif node.kind == "merge":
            node_run.output = {
                "message": self._render(node.prompt, run.input, dependency_outputs),
                "dependencies": dependency_outputs,
            }
        elif node.kind == "human_gate":
            node_run.status = NodeStatus.WAITING_APPROVAL
            node_run.output = {
                "prompt": self._render(node.prompt, run.input, dependency_outputs),
                "dependencies": dependency_outputs,
            }
            self.audit.record(
                "orchestrator",
                "workflow.gate.request",
                f"{run.id}:{node.id}",
                {"prompt": node_run.output["prompt"]},
            )
            return
        node_run.status = NodeStatus.COMPLETED
        node_run.finished_at = utcnow()

    async def resolve_gate(
        self,
        run_id: str,
        node_id: str,
        approved: bool,
        note: str = "",
    ) -> WorkflowRun:
        run = self.get_run(run_id)
        node_run = run.node_runs.get(node_id)
        if not node_run or node_run.status != NodeStatus.WAITING_APPROVAL:
            raise WorkflowError("node is not waiting for approval")
        node_run.status = NodeStatus.COMPLETED if approved else NodeStatus.FAILED
        node_run.output = {
            "approved": approved,
            "note": note,
            "request": node_run.output,
        }
        node_run.error = None if approved else "human gate denied"
        node_run.finished_at = utcnow()
        run.status = WorkflowStatus.RUNNING
        self._persist_run(run)
        self.audit.record(
            "local-user",
            "workflow.gate",
            f"{run_id}:{node_id}",
            {"approved": approved, "note": note},
        )
        return await self.resume(run_id)

    def create_virtual_swarm(
        self,
        *,
        name: str,
        model_profile_id: str = "model_default",
        binding_id: str | None = None,
    ) -> tuple[list[LogicalAgent], WorkflowSpec]:
        roles = [
            (
                "planner",
                "Planner",
                "Decompose the goal into a minimal, testable plan. Do not execute application actions.",
            ),
            (
                "analyst",
                "Application Analyst",
                "Analyze the plan against the bound application's capabilities and identify exact inputs, risks, and verification steps.",
            ),
            (
                "executor",
                "Executor",
                "Produce a concrete execution proposal. Never claim side effects occurred without ActionResult evidence.",
            ),
            (
                "verifier",
                "Verifier",
                "Independently challenge the proposed result, check evidence, and state whether the goal is actually satisfied.",
            ),
        ]
        agents: list[LogicalAgent] = []
        binding = self.registry.get_binding(binding_id) if binding_id else None
        for role, label, prompt in roles:
            agent = LogicalAgent(
                id=new_id(f"agent_{role}"),
                name=f"{name} {label}",
                role=role,
                description=f"Virtual Swarm {role} role",
                system_prompt=prompt,
                model_profile_id=model_profile_id,
                binding_id=binding_id,
                capability_ids=(
                    self.registry.get_agent(binding.agent_id).capability_ids
                    if binding
                    else []
                ),
                metadata={"virtual_swarm": name, "physical_model_shared": True},
            )
            self.registry.save_agent(agent)
            agents.append(agent)
        workflow = WorkflowSpec(
            name=f"{name} Sequential Virtual Swarm",
            description=(
                "Four isolated logical agents time-slice one configured model profile. Each role has "
                "a separate system prompt and context; information crosses roles only through node output."
            ),
            execution_mode="sequential",
            nodes=[
                WorkflowNode(
                    id="plan",
                    name="Plan",
                    kind="agent",
                    agent_id=agents[0].id,
                    prompt="Goal: {{input.goal}}\nCreate the plan.",
                ),
                WorkflowNode(
                    id="analyze",
                    name="Analyze application",
                    kind="agent",
                    agent_id=agents[1].id,
                    depends_on=["plan"],
                    prompt=(
                        "Goal: {{input.goal}}\nPlanner output: {{plan}}\n"
                        "Analyze feasibility and exact capabilities."
                    ),
                ),
                WorkflowNode(
                    id="propose",
                    name="Propose execution",
                    kind="agent",
                    agent_id=agents[2].id,
                    depends_on=["analyze"],
                    prompt=(
                        "Goal: {{input.goal}}\nAnalysis: {{analyze}}\n"
                        "Produce a bounded execution proposal."
                    ),
                ),
                WorkflowNode(
                    id="verify",
                    name="Verify",
                    kind="agent",
                    agent_id=agents[3].id,
                    depends_on=["propose"],
                    prompt=(
                        "Goal: {{input.goal}}\nProposal/result: {{propose}}\n"
                        "Verify independently."
                    ),
                ),
            ],
            metadata={"virtual_swarm": True, "model_profile_id": model_profile_id},
        )
        self.save(workflow)
        return agents, workflow

    def _persist_run(self, run: WorkflowRun) -> None:
        self.db.upsert(self.RUN_KIND, run.id, run)

    @staticmethod
    def _render(
        template: str,
        input_data: dict[str, Any],
        dependency_outputs: dict[str, Any],
    ) -> str:
        def replacement(match: re.Match[str]) -> str:
            key = match.group(1)
            if key.startswith("input."):
                value: Any = input_data.get(key.removeprefix("input."), "")
            else:
                value = dependency_outputs.get(key, "")
            if isinstance(value, str):
                return value
            return json.dumps(value, ensure_ascii=False, default=str)

        return _TEMPLATE.sub(replacement, template)

    @classmethod
    def _render_values(
        cls,
        values: dict[str, Any],
        input_data: dict[str, Any],
        dependency_outputs: dict[str, Any],
    ) -> dict[str, Any]:
        rendered: dict[str, Any] = {}
        for key, value in values.items():
            if isinstance(value, str):
                rendered[key] = cls._render(value, input_data, dependency_outputs)
            elif isinstance(value, dict):
                rendered[key] = cls._render_values(
                    value, input_data, dependency_outputs
                )
            elif isinstance(value, list):
                rendered[key] = [
                    cls._render(item, input_data, dependency_outputs)
                    if isinstance(item, str)
                    else item
                    for item in value
                ]
            else:
                rendered[key] = value
        return rendered

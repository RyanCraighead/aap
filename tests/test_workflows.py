from __future__ import annotations

import pytest

from aap_platform.models import LogicalAgent, WorkflowNode, WorkflowSpec, WorkflowStatus
from aap_platform.orchestrator import WorkflowError


@pytest.mark.asyncio
async def test_human_gate_resumes_and_finishes(services):
    agent = services.registry.save_agent(
        LogicalAgent(
            name="Test planner",
            role="planner",
            system_prompt="Return a plan.",
            model_profile_id="model_default",
        )
    )
    workflow = services.orchestrator.save(
        WorkflowSpec(
            name="Gated flow",
            execution_mode="sequential",
            nodes=[
                WorkflowNode(
                    id="plan",
                    name="Plan",
                    kind="agent",
                    agent_id=agent.id,
                    prompt="Plan {{input.goal}}",
                ),
                WorkflowNode(
                    id="approve",
                    name="Approve",
                    kind="human_gate",
                    depends_on=["plan"],
                    prompt="Approve this plan: {{plan}}",
                ),
                WorkflowNode(
                    id="finish",
                    name="Finish",
                    kind="merge",
                    depends_on=["approve"],
                    prompt="Approved: {{approve}}",
                ),
            ],
        )
    )

    waiting = await services.orchestrator.run(workflow.id, {"goal": "safe task"})
    assert waiting.status == WorkflowStatus.WAITING_APPROVAL
    assert waiting.node_runs["approve"].status.value == "waiting_approval"

    completed = await services.orchestrator.resolve_gate(
        waiting.id, "approve", True, "reviewed"
    )
    assert completed.status == WorkflowStatus.COMPLETED
    assert completed.node_runs["finish"].status.value == "completed"


@pytest.mark.asyncio
async def test_denied_gate_fails_and_skips_descendants(services):
    workflow = services.orchestrator.save(
        WorkflowSpec(
            name="Denied flow",
            nodes=[
                WorkflowNode(id="gate", name="Gate", kind="human_gate", prompt="Approve?"),
                WorkflowNode(
                    id="after", name="After", kind="merge", depends_on=["gate"], prompt="done"
                ),
            ],
        )
    )
    waiting = await services.orchestrator.run(workflow.id)
    denied = await services.orchestrator.resolve_gate(waiting.id, "gate", False, "no")
    assert denied.status == WorkflowStatus.FAILED
    assert denied.node_runs["after"].status.value == "skipped"


def test_workflow_cycle_rejected(services):
    workflow = WorkflowSpec(
        name="cycle",
        nodes=[
            WorkflowNode(id="a", name="A", kind="merge", depends_on=["b"]),
            WorkflowNode(id="b", name="B", kind="merge", depends_on=["a"]),
        ],
    )
    with pytest.raises(WorkflowError, match="dependency cycle"):
        services.orchestrator.save(workflow)


@pytest.mark.asyncio
async def test_virtual_swarm_uses_distinct_logical_agents_on_one_model(services):
    agents, workflow = services.orchestrator.create_virtual_swarm(name="Test Swarm")
    assert len({agent.id for agent in agents}) == 4
    assert {agent.model_profile_id for agent in agents} == {"model_default"}
    assert {agent.role for agent in agents} == {"planner", "analyst", "executor", "verifier"}

    run = await services.orchestrator.run(workflow.id, {"goal": "inspect safely"})
    assert run.status == WorkflowStatus.COMPLETED
    for node_id, role in [
        ("plan", "planner"),
        ("analyze", "analyst"),
        ("propose", "executor"),
        ("verify", "verifier"),
    ]:
        assert role in run.node_runs[node_id].output["message"]

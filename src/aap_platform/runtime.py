from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

from .db import Database
from .model_pool import ModelPool
from .models import AgentMessage, AgentStatus, AgentTurnResult, LogicalAgent, new_id
from .registry import AppRegistry, RegistryError

_ACTION_BLOCK = re.compile(r"```aap-actions\s*\n(.*?)\n```", flags=re.DOTALL | re.IGNORECASE)


class RuntimeErrorAAP(RuntimeError):
    pass


class LogicalAgentRuntime:
    """Logical agents have isolated prompts, histories, permissions, and mailboxes.

    Multiple agents may time-slice one physical local model profile. The isolation is
    logical and persistent even when the same model weights service every turn.
    """

    def __init__(self, db: Database, registry: AppRegistry, models: ModelPool) -> None:
        self.db = db
        self.registry = registry
        self.models = models
        self._mailboxes: dict[str, list[AgentMessage]] = defaultdict(list)

    def create_agent(self, agent: LogicalAgent) -> LogicalAgent:
        return self.registry.save_agent(agent)

    def mailbox(self, agent_id: str) -> list[AgentMessage]:
        return list(self._mailboxes.get(agent_id, []))

    def send_agent_message(self, from_agent_id: str, to_agent_id: str, content: str) -> None:
        self.registry.get_agent(from_agent_id)
        self.registry.get_agent(to_agent_id)
        self._mailboxes[to_agent_id].append(
            AgentMessage(role="agent", name=from_agent_id, content=content)
        )

    async def run_turn(
        self,
        agent_id: str,
        message: str,
        *,
        context_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AgentTurnResult:
        agent = self.registry.get_agent(agent_id)
        if agent.binding_id:
            self.registry.assert_binding_active(agent.binding_id)
        context_id = context_id or new_id("context")
        history = [
            AgentMessage.model_validate(item)
            for item in self.db.load_conversation(context_id, agent_id)
        ]
        if not history:
            history.append(
                AgentMessage(
                    role="system",
                    content=self._system_prompt(agent),
                )
            )
        if self._mailboxes.get(agent_id):
            history.extend(self._mailboxes.pop(agent_id))
        history.append(AgentMessage(role="user", content=message, metadata=metadata or {}))
        agent.status = AgentStatus.WORKING
        self.registry.save_agent(agent)
        try:
            output, profile = await self.models.complete(agent, history[-40:])
            proposed_actions = self._parse_action_proposals(output)
            clean_output = _ACTION_BLOCK.sub("", output).strip()
            history.append(AgentMessage(role="assistant", content=clean_output))
            self.db.save_conversation(context_id, agent_id, history[-80:])
            return AgentTurnResult(
                agent_id=agent_id,
                context_id=context_id,
                message=clean_output,
                proposed_actions=proposed_actions,
                model_profile_id=profile.id,
            )
        finally:
            if agent.binding_id:
                try:
                    self.registry.assert_binding_active(agent.binding_id)
                except RegistryError:
                    agent.status = AgentStatus.OFFLINE
                else:
                    agent.status = AgentStatus.IDLE
            else:
                agent.status = AgentStatus.IDLE
            self.registry.save_agent(agent)

    @staticmethod
    def _system_prompt(agent: LogicalAgent) -> str:
        capability_text = ", ".join(agent.capability_ids) or "none"
        return (
            f"{agent.system_prompt}\n\n"
            f"Logical agent ID: {agent.id}\n"
            f"Role: {agent.role}\n"
            f"Declared capabilities: {capability_text}\n\n"
            "You may propose an application action in a fenced `aap-actions` JSON array. "
            "A proposal is not execution. AAP will validate the target, show parameters to the user, "
            "require a signed capability grant, execute deterministically through an adapter, and "
            "return an ActionResult. Never imply that a proposed action already happened."
        )

    @staticmethod
    def _parse_action_proposals(output: str) -> list[dict[str, Any]]:
        proposals: list[dict[str, Any]] = []
        for block in _ACTION_BLOCK.findall(output):
            try:
                value = json.loads(block)
                if isinstance(value, list):
                    proposals.extend(item for item in value if isinstance(item, dict))
                elif isinstance(value, dict):
                    proposals.append(value)
            except json.JSONDecodeError:
                continue
        return proposals

from __future__ import annotations

import asyncio
import os
from abc import ABC, abstractmethod
from typing import Any

import httpx

from .db import Database
from .models import AgentMessage, LogicalAgent, ModelProfile


class ModelError(RuntimeError):
    pass


class ModelBackend(ABC):
    @abstractmethod
    async def complete(
        self,
        profile: ModelProfile,
        agent: LogicalAgent,
        messages: list[AgentMessage],
    ) -> str:
        raise NotImplementedError


class EchoBackend(ModelBackend):
    """Deterministic offline backend used for setup, tests, and UI demos."""

    async def complete(
        self,
        profile: ModelProfile,
        agent: LogicalAgent,
        messages: list[AgentMessage],
    ) -> str:
        latest = next((item.content for item in reversed(messages) if item.role == "user"), "")
        return (
            f"[{agent.name} · {agent.role}] I received: {latest}\n\n"
            "This is the offline Echo model profile. Configure an OpenAI-compatible profile "
            "to use Ollama, llama.cpp, OpenRouter, OpenAI, or another compatible endpoint."
        )


class OpenAICompatibleBackend(ModelBackend):
    async def complete(
        self,
        profile: ModelProfile,
        agent: LogicalAgent,
        messages: list[AgentMessage],
    ) -> str:
        if not profile.base_url:
            raise ModelError("OpenAI-compatible profile requires base_url")
        headers = {"Content-Type": "application/json"}
        if profile.api_key_env:
            token = os.getenv(profile.api_key_env)
            if token:
                headers["Authorization"] = f"Bearer {token}"
        payload: dict[str, Any] = {
            "model": profile.model,
            "messages": [
                {"role": message.role if message.role in {"system", "user", "assistant"} else "user", "content": message.content}
                for message in messages
            ],
            "temperature": profile.temperature,
            "max_tokens": profile.max_tokens,
        }
        endpoint = profile.base_url.rstrip("/") + "/chat/completions"
        async with httpx.AsyncClient(timeout=profile.timeout_seconds) as client:
            response = await client.post(endpoint, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
        try:
            return str(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError("model endpoint returned an unexpected response") from exc


class ModelPool:
    KIND = "model_profile"

    def __init__(self, db: Database) -> None:
        self.db = db
        self.backends: dict[str, ModelBackend] = {
            "echo": EchoBackend(),
            "openai_compatible": OpenAICompatibleBackend(),
        }
        self._semaphores: dict[str, asyncio.Semaphore] = {}

    def ensure_default(self, profile: ModelProfile) -> ModelProfile:
        existing = self.db.get(self.KIND, profile.id, ModelProfile)
        if existing:
            return existing
        self.db.upsert(self.KIND, profile.id, profile)
        return profile

    def save(self, profile: ModelProfile) -> ModelProfile:
        self.db.upsert(self.KIND, profile.id, profile)
        self._semaphores.pop(profile.id, None)
        return profile

    def list(self) -> list[ModelProfile]:
        return self.db.list(self.KIND, ModelProfile)

    def get(self, profile_id: str) -> ModelProfile:
        profile = self.db.get(self.KIND, profile_id, ModelProfile)
        if not profile:
            raise ModelError(f"model profile not found: {profile_id}")
        return profile

    async def complete(
        self, agent: LogicalAgent, messages: list[AgentMessage]
    ) -> tuple[str, ModelProfile]:
        profile = self.get(agent.model_profile_id)
        backend = self.backends.get(profile.provider)
        if not backend:
            raise ModelError(f"unsupported model provider: {profile.provider}")
        semaphore = self._semaphores.setdefault(
            profile.id, asyncio.Semaphore(profile.concurrency)
        )
        async with semaphore:
            return await backend.complete(profile, agent, messages), profile

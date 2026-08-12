from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError
from pydantic import Field

from ..models import AAPModel, AdapterManifest, AppBinding, Capability


class AdapterError(RuntimeError):
    pass


@dataclass(slots=True)
class AdapterContext:
    binding: AppBinding
    caller_agent_id: str
    grant_id: str | None = None


class ActionResult(AAPModel):
    success: bool
    capability_id: str
    result: Any = None
    verification: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class Adapter(ABC):
    manifest: AdapterManifest

    def capabilities(self) -> list[Capability]:
        return self.manifest.capabilities

    def get_capability(self, capability_id: str) -> Capability:
        for capability in self.manifest.capabilities:
            if capability.id == capability_id:
                return capability
        raise AdapterError(f"adapter {self.manifest.id} has no capability {capability_id}")

    @abstractmethod
    async def execute(
        self, capability_id: str, parameters: dict[str, Any], context: AdapterContext
    ) -> ActionResult:
        raise NotImplementedError


class AdapterManager:
    def __init__(self) -> None:
        self._adapters: dict[str, Adapter] = {}

    def register(self, adapter: Adapter, replace: bool = False) -> None:
        if adapter.manifest.id in self._adapters and not replace:
            raise AdapterError(f"adapter already registered: {adapter.manifest.id}")
        capability_ids = [capability.id for capability in adapter.manifest.capabilities]
        if len(capability_ids) != len(set(capability_ids)):
            raise AdapterError(f"adapter {adapter.manifest.id} has duplicate capability IDs")
        for capability in adapter.manifest.capabilities:
            try:
                Draft202012Validator.check_schema(capability.input_schema)
            except SchemaError as exc:
                raise AdapterError(
                    f"capability {capability.id} has an invalid input schema: {exc.message}"
                ) from exc
        self._adapters[adapter.manifest.id] = adapter

    def unregister(self, adapter_id: str) -> None:
        self._adapters.pop(adapter_id, None)

    def get(self, adapter_id: str) -> Adapter:
        try:
            return self._adapters[adapter_id]
        except KeyError as exc:
            raise AdapterError(f"unknown adapter: {adapter_id}") from exc

    def manifests(self) -> list[AdapterManifest]:
        return [adapter.manifest for adapter in self._adapters.values()]

    def validate_parameters(
        self, adapter_id: str, capability_id: str, parameters: dict[str, Any]
    ) -> Capability:
        adapter = self.get(adapter_id)
        capability = adapter.get_capability(capability_id)
        try:
            Draft202012Validator(capability.input_schema).validate(parameters)
        except ValidationError as exc:
            location = ".".join(str(part) for part in exc.absolute_path) or "parameters"
            raise AdapterError(
                f"invalid parameters for {capability_id} at {location}: {exc.message}"
            ) from exc
        return capability

    def matching(self, executable_name: str) -> list[AdapterManifest]:
        name = executable_name.casefold()
        matches: list[AdapterManifest] = []
        for manifest in self.manifests():
            selectors = {item.casefold() for item in manifest.target.executable_names}
            if not selectors or name in selectors:
                matches.append(manifest)
        return matches

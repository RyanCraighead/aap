from __future__ import annotations

import hashlib
import os
import platform
from pathlib import Path
from typing import Any

import psutil

from .adapters import ActionResult, AdapterContext, AdapterManager
from .audit import AuditService
from .db import Database
from .grants import GrantService
from .models import (
    AgentStatus,
    AppBinding,
    BindingStatus,
    LogicalAgent,
    ProcessSnapshot,
    utcnow,
)
from .policy import SENSITIVE_PROCESS_NAMES, process_is_sensitive


class RegistryError(RuntimeError):
    pass


class ProcessDiscovery:
    """Read-only process enumeration. Attachment always happens in a separate explicit call."""

    def list(self, query: str = "", limit: int = 300) -> list[ProcessSnapshot]:
        query_folded = query.casefold().strip()
        records: list[ProcessSnapshot] = []
        for process in psutil.process_iter(
            attrs=["pid", "name", "exe", "username", "cmdline", "create_time", "status"]
        ):
            try:
                info = process.info
                name = info.get("name") or f"PID {info['pid']}"
                exe = info.get("exe")
                haystack = f"{name} {exe or ''}".casefold()
                if query_folded and query_folded not in haystack:
                    continue
                records.append(
                    ProcessSnapshot(
                        pid=int(info["pid"]),
                        name=name,
                        exe=exe,
                        username=info.get("username"),
                        cmdline=info.get("cmdline") or [],
                        create_time=info.get("create_time"),
                        status=info.get("status"),
                        platform=platform.system().lower(),
                    )
                )
            except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
                continue
            if len(records) >= limit:
                break
        return sorted(records, key=lambda item: (item.name.casefold(), item.pid))

    def get(self, pid: int) -> ProcessSnapshot:
        try:
            process = psutil.Process(pid)
            with process.oneshot():
                return ProcessSnapshot(
                    pid=pid,
                    name=process.name(),
                    exe=self._try(process.exe),
                    username=self._try(process.username),
                    cmdline=self._try(process.cmdline) or [],
                    create_time=self._try(process.create_time),
                    status=self._try(process.status),
                    platform=platform.system().lower(),
                )
        except psutil.NoSuchProcess as exc:
            raise RegistryError(f"process {pid} no longer exists") from exc
        except psutil.AccessDenied as exc:
            raise RegistryError(f"access denied to process {pid}") from exc

    @staticmethod
    def _try(fn: Any) -> Any:
        try:
            return fn()
        except (psutil.Error, OSError):
            return None


class AppRegistry:
    BINDING_KIND = "binding"
    AGENT_KIND = "agent"

    SENSITIVE_NAMES = SENSITIVE_PROCESS_NAMES

    def __init__(
        self,
        db: Database,
        adapters: AdapterManager,
        discovery: ProcessDiscovery,
        audit: AuditService,
    ) -> None:
        self.db = db
        self.adapters = adapters
        self.discovery = discovery
        self.audit = audit

    def bindings(self) -> list[AppBinding]:
        bindings = self.db.list(self.BINDING_KIND, AppBinding)
        for binding in bindings:
            if binding.status == BindingStatus.ATTACHED and not self._binding_target_is_current(binding):
                binding.status = BindingStatus.STALE
                self.db.upsert(self.BINDING_KIND, binding.id, binding)
                agent = self.db.get(self.AGENT_KIND, binding.agent_id, LogicalAgent)
                if agent:
                    agent.status = AgentStatus.OFFLINE
                    self.db.upsert(self.AGENT_KIND, agent.id, agent)
                self.audit.record(
                    "system",
                    "binding.stale",
                    binding.id,
                    {"pid": binding.process.pid, "process": binding.process.name},
                )
        return bindings

    def agents(self) -> list[LogicalAgent]:
        return self.db.list(self.AGENT_KIND, LogicalAgent)

    def get_binding(self, binding_id: str) -> AppBinding:
        binding = self.db.get(self.BINDING_KIND, binding_id, AppBinding)
        if not binding:
            raise RegistryError("binding not found")
        return binding

    def get_agent(self, agent_id: str) -> LogicalAgent:
        agent = self.db.get(self.AGENT_KIND, agent_id, LogicalAgent)
        if not agent:
            raise RegistryError("agent not found")
        return agent

    def assert_binding_active(self, binding_id: str) -> AppBinding:
        binding = self.get_binding(binding_id)
        if binding.status != BindingStatus.ATTACHED:
            raise RegistryError(f"binding is {binding.status.value}")
        if self._binding_target_is_current(binding):
            binding.last_verified_at = utcnow()
            self.db.upsert(self.BINDING_KIND, binding.id, binding)
            return binding
        binding.status = BindingStatus.STALE
        self.db.upsert(self.BINDING_KIND, binding.id, binding)
        agent = self.db.get(self.AGENT_KIND, binding.agent_id, LogicalAgent)
        if agent:
            agent.status = AgentStatus.OFFLINE
            self.db.upsert(self.AGENT_KIND, agent.id, agent)
        self.audit.record(
            "system",
            "binding.stale",
            binding.id,
            {"pid": binding.process.pid, "process": binding.process.name},
        )
        raise RegistryError("attached process no longer matches the original process instance")

    def attach(
        self,
        pid: int,
        *,
        adapter_id: str = "builtin.generic-process",
        display_name: str | None = None,
        actor: str = "local-user",
    ) -> tuple[AppBinding, LogicalAgent]:
        snapshot = self.discovery.get(pid)
        self._assert_attachable(snapshot)
        adapter = self.adapters.get(adapter_id)
        if not adapter.manifest.enabled:
            raise RegistryError(f"adapter is disabled: {adapter_id}")
        self._assert_adapter_matches(adapter.manifest.target.executable_names, snapshot)
        if adapter.manifest.target.executable_hashes:
            content_hash = self._content_hash(snapshot.exe)
            allowed_hashes = {item.removeprefix("sha256:").casefold() for item in adapter.manifest.target.executable_hashes}
            if not content_hash or content_hash.casefold() not in allowed_hashes:
                raise RegistryError("the executable hash is outside the adapter target policy")
        for existing in self.bindings():
            if (
                existing.status == BindingStatus.ATTACHED
                and existing.process.pid == snapshot.pid
                and existing.process.create_time == snapshot.create_time
            ):
                return existing, self.get_agent(existing.agent_id)

        agent = LogicalAgent(
            name=f"{display_name or snapshot.name} Agent",
            description=f"Logical agent projected onto PID {pid} through {adapter.manifest.name}.",
            system_prompt=(
                f"You are the application agent for {display_name or snapshot.name}. "
                "You operate only through declared adapter capabilities. Propose actions explicitly, "
                "never claim an action succeeded without a returned ActionResult, and respect every "
                "capability grant and parameter constraint."
            ),
            model_profile_id="model_default",
            capability_ids=[cap.id for cap in adapter.capabilities()],
            status=AgentStatus.IDLE,
            metadata={"projected": True, "adapter_id": adapter_id},
        )
        binding = AppBinding(
            process=snapshot,
            adapter_id=adapter_id,
            agent_id=agent.id,
            display_name=display_name or snapshot.name,
            executable_fingerprint=self._content_hash(snapshot.exe) or self._fingerprint(snapshot.exe),
        )
        agent.binding_id = binding.id
        self.db.upsert(self.AGENT_KIND, agent.id, agent)
        self.db.upsert(self.BINDING_KIND, binding.id, binding)
        self.audit.record(
            actor,
            "binding.attach",
            binding.id,
            {
                "pid": pid,
                "process": snapshot.name,
                "adapter": adapter_id,
                "agent": agent.id,
            },
        )
        return binding, agent

    def detach(self, binding_id: str, actor: str = "local-user") -> AppBinding:
        binding = self.get_binding(binding_id)
        binding.status = BindingStatus.DETACHED
        self.db.upsert(self.BINDING_KIND, binding.id, binding)
        agent = self.get_agent(binding.agent_id)
        agent.status = AgentStatus.OFFLINE
        self.db.upsert(self.AGENT_KIND, agent.id, agent)
        self.audit.record(actor, "binding.detach", binding.id, {"agent": agent.id})
        return binding

    def save_agent(self, agent: LogicalAgent) -> LogicalAgent:
        self.db.upsert(self.AGENT_KIND, agent.id, agent)
        return agent

    def delete_agent(self, agent_id: str, actor: str = "local-user") -> bool:
        agent = self.get_agent(agent_id)
        if agent.binding_id:
            binding = self.get_binding(agent.binding_id)
            if binding.status == BindingStatus.ATTACHED:
                raise RegistryError("detach an application agent before deleting it")
        deleted = self.db.delete(self.AGENT_KIND, agent_id)
        if deleted:
            self.audit.record(actor, "agent.delete", agent_id)
        return deleted

    @staticmethod
    def _assert_adapter_matches(executable_names: list[str], snapshot: ProcessSnapshot) -> None:
        if not executable_names:
            return
        allowed = {name.casefold() for name in executable_names}
        actual = snapshot.name.casefold()
        executable_name = Path(snapshot.exe).name.casefold() if snapshot.exe else actual
        if actual not in allowed and executable_name not in allowed:
            raise RegistryError(
                f"adapter target does not include {snapshot.name!r}; allowed executables: {sorted(executable_names)}"
            )

    @staticmethod
    def _binding_target_is_current(binding: AppBinding) -> bool:
        if not psutil.pid_exists(binding.process.pid):
            return False
        try:
            process = psutil.Process(binding.process.pid)
            created = process.create_time()
            if binding.process.create_time is not None and abs(created - binding.process.create_time) > 0.001:
                return False
            if binding.process.exe:
                try:
                    current_exe = process.exe()
                except (psutil.Error, OSError):
                    current_exe = None
                if current_exe and os.path.normcase(current_exe) != os.path.normcase(binding.process.exe):
                    return False
            return process.is_running()
        except (psutil.Error, OSError):
            return False

    def _assert_attachable(self, snapshot: ProcessSnapshot) -> None:
        if process_is_sensitive(snapshot.pid, snapshot.name, current_pid=os.getpid()):
            raise RegistryError(
                "AAP blocks its own process, protected operating-system processes, and anti-cheat services"
            )
        if not psutil.pid_exists(snapshot.pid):
            raise RegistryError("process no longer exists")

    @staticmethod
    def _content_hash(exe: str | None) -> str | None:
        if not exe:
            return None
        digest = hashlib.sha256()
        try:
            with Path(exe).open("rb") as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(block)
            return digest.hexdigest()
        except OSError:
            return None

    @staticmethod
    def _fingerprint(exe: str | None) -> str | None:
        if not exe:
            return None
        path = Path(exe)
        try:
            stat = path.stat()
            material = f"{path.resolve()}:{stat.st_size}:{stat.st_mtime_ns}".encode()
            return hashlib.sha256(material).hexdigest()
        except OSError:
            return None


class ActionService:
    """Single grant-gated path from an agent to an adapter side effect."""

    def __init__(
        self,
        registry: AppRegistry,
        adapters: AdapterManager,
        grants: GrantService,
        audit: AuditService,
    ) -> None:
        self.registry = registry
        self.adapters = adapters
        self.grants = grants
        self.audit = audit

    async def execute(
        self,
        *,
        binding_id: str,
        caller_agent_id: str,
        capability_id: str,
        parameters: dict[str, Any],
        grant_id: str,
    ) -> ActionResult:
        caller = self.registry.get_agent(caller_agent_id)
        if caller.status == AgentStatus.OFFLINE:
            raise RegistryError("caller agent is offline")
        if caller.binding_id:
            self.registry.assert_binding_active(caller.binding_id)

        binding = self.registry.assert_binding_active(binding_id)
        audience = self.registry.get_agent(binding.agent_id)
        if audience.status == AgentStatus.OFFLINE:
            raise RegistryError("audience application agent is offline")
        if capability_id not in audience.capability_ids:
            raise RegistryError("capability is not declared by the audience agent")

        adapter = self.adapters.get(binding.adapter_id)
        self.adapters.validate_parameters(binding.adapter_id, capability_id, parameters)
        self.grants.authorize(
            grant_id=grant_id,
            subject_agent_id=caller_agent_id,
            audience_agent_id=binding.agent_id,
            capability_id=capability_id,
            parameters=parameters,
            consume=True,
        )
        try:
            result = await adapter.execute(
                capability_id,
                parameters,
                AdapterContext(
                    binding=binding,
                    caller_agent_id=caller_agent_id,
                    grant_id=grant_id,
                ),
            )
        except Exception as exc:
            self.audit.record(
                caller_agent_id,
                "adapter.execute.failed",
                binding.id,
                {
                    "capability": capability_id,
                    "grant": grant_id,
                    "error": str(exc),
                    "error_type": exc.__class__.__name__,
                },
            )
            raise
        self.audit.record(
            caller_agent_id,
            "adapter.execute",
            binding.id,
            {
                "capability": capability_id,
                "grant": grant_id,
                "success": result.success,
                "verification": result.verification,
                "error": result.error,
            },
        )
        return result

from __future__ import annotations

import asyncio
import platform
from typing import Any

import psutil

from ..models import (
    AdapterManifest,
    Capability,
    IntegrationMethod,
    RiskLevel,
    TargetSelector,
    VerificationRule,
)
from .base import ActionResult, Adapter, AdapterContext, AdapterError


class GenericProcessAdapter(Adapter):
    def __init__(self) -> None:
        self.manifest = AdapterManifest(
            id="builtin.generic-process",
            name="Generic Process Adapter",
            version="1.0.0",
            description="Safe, read-only process inspection available for every explicitly attached app.",
            target=TargetSelector(),
            methods=[IntegrationMethod.OFFICIAL_API],
            capabilities=[
                Capability(
                    id="process.inspect",
                    name="Inspect process",
                    description="Read current process status, executable, resource use, and open files.",
                    operation="generic.inspect",
                    risk=RiskLevel.READ,
                    requires_grant=True,
                    verification=VerificationRule(kind="process_alive"),
                    examples=["Check whether this app is still running"],
                )
            ],
            metadata={"builtin": True, "attach_mode": "out_of_process"},
        )

    async def execute(
        self, capability_id: str, parameters: dict[str, Any], context: AdapterContext
    ) -> ActionResult:
        self.get_capability(capability_id)
        if capability_id != "process.inspect":
            raise AdapterError(f"unsupported generic operation: {capability_id}")
        return await asyncio.to_thread(self._inspect, context.binding.process.pid)

    @staticmethod
    def _inspect(pid: int) -> ActionResult:
        try:
            process = psutil.Process(pid)
            with process.oneshot():
                try:
                    open_files = [item.path for item in process.open_files()[:25]]
                except (psutil.AccessDenied, psutil.Error):
                    open_files = []
                result = {
                    "pid": pid,
                    "name": process.name(),
                    "exe": process.exe() if process.is_running() else None,
                    "status": process.status(),
                    "cpu_percent": process.cpu_percent(interval=0.0),
                    "memory_rss": process.memory_info().rss,
                    "threads": process.num_threads(),
                    "open_files": open_files,
                    "platform": platform.system().lower(),
                }
            return ActionResult(
                success=True,
                capability_id="process.inspect",
                result=result,
                verification={"process_alive": process.is_running()},
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied) as exc:
            return ActionResult(
                success=False,
                capability_id="process.inspect",
                error=str(exc),
                verification={"process_alive": False},
            )


class WindowsUIAutomationAdapter(Adapter):
    """Optional pywinauto-backed bridge. Imports are lazy and Windows-only."""

    def __init__(self) -> None:
        self.manifest = AdapterManifest(
            id="builtin.windows-uia",
            name="Windows UI Automation Adapter",
            version="1.0.0",
            description="Inspect and invoke explicitly addressed UI Automation controls.",
            target=TargetSelector(),
            methods=[IntegrationMethod.WINDOWS_UIA],
            capabilities=[
                Capability(
                    id="uia.snapshot",
                    name="Read UI tree",
                    description="Read a bounded snapshot of accessible controls in the attached process.",
                    operation="uia.snapshot",
                    risk=RiskLevel.READ,
                    requires_grant=True,
                ),
                Capability(
                    id="uia.invoke",
                    name="Invoke control",
                    description="Invoke one control selected by automation ID or exact title.",
                    input_schema={
                        "type": "object",
                        "properties": {
                            "automation_id": {"type": "string"},
                            "title": {"type": "string"},
                            "control_type": {"type": "string"},
                        },
                    },
                    operation="uia.invoke",
                    risk=RiskLevel.WRITE,
                    requires_grant=True,
                ),
                Capability(
                    id="uia.set_value",
                    name="Set control value",
                    description="Set text on one explicitly selected editable control.",
                    input_schema={
                        "type": "object",
                        "properties": {
                            "automation_id": {"type": "string"},
                            "title": {"type": "string"},
                            "value": {"type": "string"},
                        },
                        "required": ["value"],
                    },
                    operation="uia.set_value",
                    risk=RiskLevel.WRITE,
                    requires_grant=True,
                ),
            ],
            metadata={"builtin": True, "optional_dependency": "pywinauto"},
        )

    async def execute(
        self, capability_id: str, parameters: dict[str, Any], context: AdapterContext
    ) -> ActionResult:
        self.get_capability(capability_id)
        if platform.system().lower() != "windows":
            raise AdapterError("Windows UI Automation is only available on Windows")
        try:
            from pywinauto import Desktop
        except ImportError as exc:
            raise AdapterError("install AAP with the [windows] extra to use UI Automation") from exc
        return await asyncio.to_thread(
            self._execute_sync, Desktop, capability_id, parameters, context.binding.process.pid
        )

    @staticmethod
    def _window(Desktop: Any, pid: int) -> Any:
        windows = Desktop(backend="uia").windows(process=pid, visible_only=False)
        if not windows:
            raise AdapterError("no UI Automation window found for the attached process")
        return windows[0]

    @classmethod
    def _execute_sync(
        cls, Desktop: Any, capability_id: str, parameters: dict[str, Any], pid: int
    ) -> ActionResult:
        window = cls._window(Desktop, pid)
        if capability_id == "uia.snapshot":
            limit = min(max(int(parameters.get("limit", 150)), 1), 500)
            controls = []
            for wrapper in window.descendants()[:limit]:
                info = wrapper.element_info
                rectangle = info.rectangle
                controls.append(
                    {
                        "title": info.name or "",
                        "automation_id": info.automation_id or "",
                        "control_type": info.control_type or "",
                        "class_name": info.class_name or "",
                        "rectangle": [
                            rectangle.left,
                            rectangle.top,
                            rectangle.right,
                            rectangle.bottom,
                        ],
                        "enabled": wrapper.is_enabled(),
                        "visible": wrapper.is_visible(),
                    }
                )
            return ActionResult(
                success=True,
                capability_id=capability_id,
                result={"controls": controls, "truncated": len(controls) == limit},
            )

        criteria: dict[str, Any] = {}
        if parameters.get("automation_id"):
            criteria["auto_id"] = parameters["automation_id"]
        if parameters.get("title"):
            criteria["title"] = parameters["title"]
        if parameters.get("control_type"):
            criteria["control_type"] = parameters["control_type"]
        if not criteria:
            raise AdapterError("automation_id, title, or control_type is required")
        control = window.child_window(**criteria).wrapper_object()

        if capability_id == "uia.invoke":
            if hasattr(control, "invoke"):
                control.invoke()
            else:
                control.click_input()
            return ActionResult(
                success=True,
                capability_id=capability_id,
                result={"invoked": criteria},
            )

        if capability_id == "uia.set_value":
            value = str(parameters["value"])
            if hasattr(control, "set_edit_text"):
                control.set_edit_text(value)
            elif hasattr(control, "set_value"):
                control.set_value(value)
            else:
                raise AdapterError("selected control does not support value assignment")
            return ActionResult(
                success=True,
                capability_id=capability_id,
                result={"updated": criteria, "value_length": len(value)},
            )
        raise AdapterError(f"unsupported UIA capability: {capability_id}")


class ManifestAdapter(Adapter):
    """Adapter assembled from an Agent Plugin AAP extension manifest."""

    def __init__(
        self,
        manifest: AdapterManifest,
        generic: GenericProcessAdapter,
        uia: WindowsUIAutomationAdapter,
    ) -> None:
        self.manifest = manifest
        self._generic = generic
        self._uia = uia

    async def execute(
        self, capability_id: str, parameters: dict[str, Any], context: AdapterContext
    ) -> ActionResult:
        capability = self.get_capability(capability_id)
        if capability.operation == "generic.inspect":
            result = await self._generic.execute("process.inspect", parameters, context)
            result.capability_id = capability_id
            return result
        if capability.operation.startswith("uia."):
            result = await self._uia.execute(capability.operation, parameters, context)
            result.capability_id = capability_id
            return result
        raise AdapterError(
            f"operation {capability.operation!r} is not supported by the safe manifest runtime"
        )

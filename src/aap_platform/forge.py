from __future__ import annotations

import hashlib
import os
import platform
from pathlib import Path
from typing import Any

import psutil

from .models import (
    AdapterManifest,
    Capability,
    ForgeReport,
    ForgeSignal,
    ForgeSurface,
    IntegrationMethod,
    ProcessSnapshot,
    RiskLevel,
    TargetSelector,
)
from .policy import process_is_sensitive


class ForgeError(RuntimeError):
    pass


class AdapterForge:
    """Consent-scoped discovery of the least-invasive useful integration surface."""

    FRAMEWORK_MARKERS: dict[str, tuple[str, ...]] = {
        "electron": ("chrome_elf.dll", "electron.exe", "app.asar", "resources.pak"),
        "dotnet": ("coreclr.dll", "clr.dll", "hostfxr.dll", "mscoree.dll"),
        "qt": ("qt5core.dll", "qt6core.dll", "qwindows.dll"),
        "java": ("jvm.dll", "java.exe", "javaw.exe"),
        "unity": ("unityplayer.dll", "globalgamemanagers"),
        "unreal": ("ue4editor", "unrealeditor", "engine/binaries"),
        "chromium": ("chrome.dll", "libcef.dll", "icudtl.dat"),
    }

    def snapshot(self, pid: int) -> ProcessSnapshot:
        try:
            process = psutil.Process(pid)
            with process.oneshot():
                return ProcessSnapshot(
                    pid=pid,
                    name=process.name(),
                    exe=self._safe(process.exe),
                    username=self._safe(process.username),
                    cmdline=self._safe(process.cmdline) or [],
                    create_time=self._safe(process.create_time),
                    status=self._safe(process.status),
                    platform=platform.system().lower(),
                )
        except psutil.NoSuchProcess as exc:
            raise ForgeError(f"process {pid} no longer exists") from exc
        except psutil.AccessDenied as exc:
            raise ForgeError(f"access denied while inspecting process {pid}") from exc

    @staticmethod
    def _safe(callable_value: Any) -> Any:
        try:
            return callable_value()
        except (psutil.AccessDenied, psutil.Error, OSError):
            return None

    def analyze(
        self,
        pid: int,
        *,
        include_static_inspection: bool = False,
        include_uia_probe: bool = True,
    ) -> ForgeReport:
        snapshot = self.snapshot(pid)
        if process_is_sensitive(snapshot.pid, snapshot.name, current_pid=os.getpid()):
            raise ForgeError(
                "Adapter Forge blocks its own process, protected operating-system processes, "
                "and anti-cheat services"
            )
        try:
            process = psutil.Process(pid)
        except psutil.NoSuchProcess as exc:
            raise ForgeError(f"process {pid} no longer exists") from exc
        evidence = self._collect_evidence(process, snapshot)
        signals = self._framework_signals(evidence)
        surfaces = self._rank_surfaces(snapshot, signals, evidence, include_uia_probe)
        warnings = [
            "The Forge only inspected the selected process and adjacent application files.",
            "Generated write actions remain disabled until a user reviews the adapter and issues a grant.",
        ]
        static_metadata: dict[str, Any] = {}
        if include_static_inspection and snapshot.exe:
            static_metadata, static_warnings = self._static_pe_probe(Path(snapshot.exe))
            warnings.extend(static_warnings)
            if static_metadata:
                signals.append(
                    ForgeSignal(
                        category="static_analysis",
                        value="portable_executable",
                        confidence=0.7,
                        evidence=list(static_metadata.get("imports", []))[:10],
                    )
                )
                surfaces.append(
                    ForgeSurface(
                        method=IntegrationMethod.STATIC_ANALYSIS,
                        score=0.55,
                        description="Static PE metadata can help identify documented or stable integration seams.",
                        evidence=["PE import/export metadata collected"],
                        safe_default=True,
                    )
                )
        candidate = self._draft_adapter(snapshot, signals, surfaces, static_metadata)
        return ForgeReport(
            process=snapshot,
            signals=signals,
            surfaces=sorted(surfaces, key=lambda item: item.score, reverse=True),
            candidate_adapter=candidate,
            warnings=warnings,
        )

    def _collect_evidence(self, process: psutil.Process, snapshot: ProcessSnapshot) -> set[str]:
        evidence = {snapshot.name.casefold()}
        if snapshot.exe:
            exe = Path(snapshot.exe)
            evidence.add(str(exe).casefold())
            try:
                for child in exe.parent.iterdir():
                    evidence.add(child.name.casefold())
            except OSError:
                pass
        try:
            for mapping in process.memory_maps(grouped=False)[:500]:
                if mapping.path:
                    evidence.add(Path(mapping.path).name.casefold())
        except (psutil.AccessDenied, psutil.Error, OSError):
            pass
        evidence.update(part.casefold() for part in snapshot.cmdline)
        return evidence

    def _framework_signals(self, evidence: set[str]) -> list[ForgeSignal]:
        signals: list[ForgeSignal] = []
        joined = "\n".join(evidence)
        for framework, markers in self.FRAMEWORK_MARKERS.items():
            matched = sorted(marker for marker in markers if marker.casefold() in joined)
            if matched:
                confidence = min(0.45 + 0.15 * len(matched), 0.95)
                signals.append(
                    ForgeSignal(
                        category="framework",
                        value=framework,
                        confidence=confidence,
                        evidence=matched,
                    )
                )
        return signals

    def _rank_surfaces(
        self,
        snapshot: ProcessSnapshot,
        signals: list[ForgeSignal],
        evidence: set[str],
        include_uia_probe: bool,
    ) -> list[ForgeSurface]:
        surfaces = [
            ForgeSurface(
                method=IntegrationMethod.OFFICIAL_API,
                score=0.35,
                description="Process metadata and any documented local API should be used before instrumentation.",
                evidence=["Generic process API is always available after explicit attachment"],
                safe_default=True,
            )
        ]
        lower_evidence = "\n".join(evidence)
        plugin_markers = [marker for marker in ("plugins", "extensions", "scripts", "addons") if marker in lower_evidence]
        if plugin_markers:
            surfaces.append(
                ForgeSurface(
                    method=IntegrationMethod.NATIVE_PLUGIN,
                    score=0.9,
                    description="The application appears to expose a native plugin or scripting surface.",
                    evidence=plugin_markers,
                    safe_default=True,
                )
            )
        frameworks = {signal.value for signal in signals if signal.category == "framework"}
        if "electron" in frameworks or "chromium" in frameworks:
            surfaces.append(
                ForgeSurface(
                    method=IntegrationMethod.DOM_CDP,
                    score=0.82,
                    description="A Chromium/Electron surface may support DOM or DevTools integration.",
                    evidence=["Chromium-family runtime markers detected"],
                    safe_default=True,
                )
            )
        if include_uia_probe and snapshot.platform == "windows":
            surfaces.append(
                ForgeSurface(
                    method=IntegrationMethod.WINDOWS_UIA,
                    score=0.72,
                    description="Windows UI Automation can expose controls without modifying the process.",
                    evidence=["Selected process is running on Windows"],
                    safe_default=True,
                )
            )
        surfaces.append(
            ForgeSurface(
                method=IntegrationMethod.INPUT_AUTOMATION,
                score=0.25,
                description="Input automation is a fallback and must be paired with deterministic verification.",
                evidence=["Universal but fragile fallback"],
                safe_default=False,
            )
        )
        return surfaces

    def _draft_adapter(
        self,
        snapshot: ProcessSnapshot,
        signals: list[ForgeSignal],
        surfaces: list[ForgeSurface],
        static_metadata: dict[str, Any],
    ) -> AdapterManifest:
        executable = snapshot.name.casefold()
        slug = "".join(ch if ch.isalnum() else "-" for ch in executable).strip("-") or "app"
        methods = [surface.method for surface in surfaces if surface.safe_default and surface.score >= 0.5]
        capabilities = [
            Capability(
                id=f"{slug}.inspect",
                name=f"Inspect {snapshot.name}",
                description="Read process state through the safe generic adapter.",
                operation="generic.inspect",
                risk=RiskLevel.READ,
                requires_grant=True,
            )
        ]
        if IntegrationMethod.WINDOWS_UIA in methods:
            capabilities.append(
                Capability(
                    id=f"{slug}.uia_snapshot",
                    name=f"Read {snapshot.name} UI tree",
                    description="Read a bounded UI Automation snapshot. No controls are invoked.",
                    operation="uia.snapshot",
                    risk=RiskLevel.READ,
                    requires_grant=True,
                )
            )
        executable_hash = self._sha256(Path(snapshot.exe)) if snapshot.exe else None
        return AdapterManifest(
            id=f"forge.{slug}",
            name=f"{snapshot.name} Forge Candidate",
            version="0.1.0",
            description="Generated candidate. Review and version-pin before enabling write actions.",
            target=TargetSelector(
                executable_names=[snapshot.name],
                frameworks=[signal.value for signal in signals if signal.category == "framework"],
                executable_hashes=[executable_hash] if executable_hash else [],
            ),
            methods=methods,
            capabilities=capabilities,
            enabled=False,
            metadata={
                "generated_by": "adapter-forge",
                "static_probe": static_metadata,
                "review_required": True,
            },
        )

    @staticmethod
    def _sha256(path: Path) -> str | None:
        digest = hashlib.sha256()
        try:
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            return digest.hexdigest()
        except OSError:
            return None

    @staticmethod
    def _static_pe_probe(path: Path) -> tuple[dict[str, Any], list[str]]:
        warnings: list[str] = []
        if os.name != "nt" and path.suffix.casefold() != ".exe":
            return {}, ["Static PE inspection skipped: selected executable is not a Windows PE file."]
        try:
            import pefile
        except ImportError:
            return {}, ["Install the [windows] extra to enable PE import/export inspection."]
        try:
            pe = pefile.PE(str(path), fast_load=True)
            pe.parse_data_directories(
                directories=[
                    pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                    pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"],
                ]
            )
            imports = []
            for entry in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []):
                dll = entry.dll.decode(errors="replace") if entry.dll else "unknown"
                imports.append(dll)
            exports = []
            export_dir = getattr(pe, "DIRECTORY_ENTRY_EXPORT", None)
            if export_dir:
                for symbol in export_dir.symbols[:200]:
                    exports.append(
                        symbol.name.decode(errors="replace") if symbol.name else f"ordinal:{symbol.ordinal}"
                    )
            return {
                "machine": hex(pe.FILE_HEADER.Machine),
                "timestamp": pe.FILE_HEADER.TimeDateStamp,
                "imports": sorted(set(imports))[:200],
                "exports": exports[:200],
            }, warnings
        except Exception as exc:
            warnings.append(f"Static PE inspection failed safely: {exc}")
            return {}, warnings

from __future__ import annotations

SENSITIVE_PROCESS_NAMES = frozenset(
    {
        "lsass.exe",
        "csrss.exe",
        "wininit.exe",
        "services.exe",
        "smss.exe",
        "winlogon.exe",
        "system",
        "registry",
        "securityhealthservice.exe",
        "msmpeng.exe",
        "senseir.exe",
        "sensece.exe",
        "easyanticheat.exe",
        "easyanticheat_eos.exe",
        "beservice.exe",
        "vgc.exe",
        "vgtray.exe",
        "faceitservice.exe",
    }
)

SYSTEM_PROCESS_IDS = frozenset({0, 4})


def process_is_sensitive(pid: int, name: str, *, current_pid: int) -> bool:
    return (
        pid in SYSTEM_PROCESS_IDS
        or pid == current_pid
        or name.casefold() in SENSITIVE_PROCESS_NAMES
    )

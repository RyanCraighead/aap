from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import webbrowser
from dataclasses import dataclass
from typing import Any


class OverlayError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class WindowRect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)


def companion_geometry(target: WindowRect, bar_height: int = 38) -> tuple[int, int, int, int]:
    """Return x, y, width, height for a bar snapped above the target frame."""
    return target.left, max(0, target.top - bar_height), max(320, target.width), bar_height


class WindowsCompanionBar:
    """External topmost companion bar; it does not inject into the target process."""

    def __init__(self, pid: int, dashboard_url: str) -> None:
        if os.name != "nt":
            raise OverlayError("The companion bar currently supports Windows only")
        self.pid = pid
        self.dashboard_url = dashboard_url
        self.user32 = ctypes.windll.user32
        self.hwnd = self._find_main_window(pid)
        if not self.hwnd:
            raise OverlayError(f"no visible top-level window found for PID {pid}")
        self.paused = False
        self._root: Any = None
        self._status_label: Any = None

    def _find_main_window(self, pid: int) -> int:
        candidates: list[int] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        @WNDENUMPROC
        def callback(hwnd: int, lparam: int) -> bool:
            process_id = ctypes.c_ulong()
            self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
            if process_id.value == pid and self.user32.IsWindowVisible(hwnd):
                if self.user32.GetWindowTextLengthW(hwnd) > 0:
                    candidates.append(hwnd)
            return True

        self.user32.EnumWindows(callback, 0)
        return candidates[0] if candidates else 0

    def _target_rect(self) -> WindowRect | None:
        if not self.user32.IsWindow(self.hwnd) or self.user32.IsIconic(self.hwnd):
            return None
        rect = ctypes.wintypes.RECT()
        if not self.user32.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            return None
        return WindowRect(rect.left, rect.top, rect.right, rect.bottom)

    def run(self) -> None:
        import tkinter as tk

        root = tk.Tk()
        self._root = root
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg="#111521")

        frame = tk.Frame(root, bg="#111521", highlightthickness=1, highlightbackground="#31384d")
        frame.pack(fill="both", expand=True)
        title = tk.Label(
            frame,
            text=f"AAP · PID {self.pid}",
            bg="#111521",
            fg="#f5f7ff",
            font=("Segoe UI", 10, "bold"),
        )
        title.pack(side="left", padx=(12, 8))
        self._status_label = tk.Label(
            frame,
            text="Projected agent attached",
            bg="#111521",
            fg="#67e8a5",
            font=("Segoe UI", 9),
        )
        self._status_label.pack(side="left", padx=8)
        tk.Button(
            frame,
            text="Open swarm",
            command=lambda: webbrowser.open(self.dashboard_url),
            bg="#755cff",
            fg="white",
            relief="flat",
            padx=10,
        ).pack(side="right", padx=6, pady=5)
        tk.Button(
            frame,
            text="Pause tracking",
            command=self._toggle_pause,
            bg="#252b3c",
            fg="#e9ecf8",
            relief="flat",
            padx=10,
        ).pack(side="right", padx=2, pady=5)
        tk.Button(
            frame,
            text="×",
            command=root.destroy,
            bg="#252b3c",
            fg="#e9ecf8",
            relief="flat",
            padx=10,
        ).pack(side="right", padx=2, pady=5)
        self._follow()
        root.mainloop()

    def _toggle_pause(self) -> None:
        self.paused = not self.paused
        if self._status_label:
            self._status_label.configure(
                text="Window tracking paused" if self.paused else "Projected agent attached",
                fg="#f7c66d" if self.paused else "#67e8a5",
            )

    def _follow(self) -> None:
        if not self._root:
            return
        if self.paused:
            self._root.after(80, self._follow)
            return
        rect = self._target_rect()
        if rect is None:
            self._root.withdraw()
        else:
            x, y, width, height = companion_geometry(rect)
            self._root.geometry(f"{width}x{height}+{x}+{y}")
            self._root.deiconify()
        self._root.after(80, self._follow)

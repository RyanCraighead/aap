from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import threading
import time
import webbrowser
from dataclasses import replace
from pathlib import Path

import uvicorn

from . import __version__
from .app import create_app
from .config import Settings
from .forge import AdapterForge
from .overlay import WindowsCompanionBar
from .registry import ProcessDiscovery


def _settings_from_args(args: argparse.Namespace) -> Settings:
    settings = Settings.from_env()
    updates = {}
    for field in ("host", "port"):
        value = getattr(args, field, None)
        if value is not None:
            updates[field] = value
    if getattr(args, "data_dir", None):
        updates["data_dir"] = Path(args.data_dir)
    if getattr(args, "plugin_dir", None):
        updates["plugin_dir"] = Path(args.plugin_dir)
    if getattr(args, "allow_remote", False):
        updates["allow_remote"] = True
    return replace(settings, **updates).normalized()


def serve(args: argparse.Namespace) -> int:
    settings = _settings_from_args(args)
    if args.open_browser:

        def open_later() -> None:
            time.sleep(0.8)
            webbrowser.open(settings.base_url)

        threading.Thread(target=open_later, daemon=True).start()
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_level=args.log_level,
    )
    return 0


def doctor(args: argparse.Namespace) -> int:
    checks = {
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "windows": os.name == "nt",
    }
    for module in ("a2a", "mcp", "pywinauto", "pefile"):
        try:
            __import__(module)
            checks[module] = "available"
        except Exception as exc:
            checks[module] = f"unavailable: {exc.__class__.__name__}"
    print(json.dumps(checks, indent=2))
    return 0


def discover(args: argparse.Namespace) -> int:
    records = ProcessDiscovery().list(args.query, args.limit)
    print(json.dumps([record.model_dump(mode="json") for record in records], indent=2))
    return 0


def forge(args: argparse.Namespace) -> int:
    report = AdapterForge().analyze(
        args.pid,
        include_static_inspection=args.static,
        include_uia_probe=not args.no_uia,
    )
    print(report.model_dump_json(indent=2))
    return 0


def overlay(args: argparse.Namespace) -> int:
    settings = _settings_from_args(args)
    WindowsCompanionBar(args.pid, settings.base_url).run()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aap",
        description="AAP — project safe logical agents onto existing applications.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    serve_parser = sub.add_parser("serve", help="Run the local AAP control plane")
    serve_parser.add_argument("--host", default=None)
    serve_parser.add_argument("--port", type=int, default=None)
    serve_parser.add_argument("--data-dir")
    serve_parser.add_argument("--plugin-dir")
    serve_parser.add_argument("--allow-remote", action="store_true")
    serve_parser.add_argument("--open-browser", action="store_true")
    serve_parser.add_argument("--log-level", default="info")
    serve_parser.set_defaults(func=serve)

    doctor_parser = sub.add_parser("doctor", help="Inspect optional integrations")
    doctor_parser.set_defaults(func=doctor)

    discover_parser = sub.add_parser("discover", help="List candidate processes without attaching")
    discover_parser.add_argument("--query", default="")
    discover_parser.add_argument("--limit", type=int, default=100)
    discover_parser.set_defaults(func=discover)

    forge_parser = sub.add_parser("forge", help="Analyze one explicitly selected process")
    forge_parser.add_argument("--pid", type=int, required=True)
    forge_parser.add_argument("--static", action="store_true")
    forge_parser.add_argument("--no-uia", action="store_true")
    forge_parser.set_defaults(func=forge)

    overlay_parser = sub.add_parser("overlay", help="Attach the Windows companion bar to a PID")
    overlay_parser.add_argument("--pid", type=int, required=True)
    overlay_parser.add_argument("--host", default=None)
    overlay_parser.add_argument("--port", type=int, default=None)
    overlay_parser.add_argument("--data-dir")
    overlay_parser.add_argument("--plugin-dir")
    overlay_parser.add_argument("--allow-remote", action="store_true")
    overlay_parser.set_defaults(func=overlay)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

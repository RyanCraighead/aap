from __future__ import annotations

import subprocess
import sys

import pytest

from aap_platform.adapters import AdapterError
from aap_platform.forge import ForgeError


def test_adapter_manager_validates_json_schema(services):
    with pytest.raises(AdapterError, match="required property"):
        services.adapters.validate_parameters(
            "builtin.windows-uia", "uia.set_value", {"title": "Editor"}
        )

    capability = services.adapters.validate_parameters(
        "builtin.windows-uia",
        "uia.set_value",
        {"title": "Editor", "value": "hello"},
    )
    assert capability.id == "uia.set_value"


def test_forge_analyzes_explicit_child_process(services):
    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        report = services.forge.analyze(process.pid, include_static_inspection=False)
        assert report.process.pid == process.pid
        assert report.surfaces
        assert report.candidate_adapter.enabled is False
        assert report.candidate_adapter.capabilities[0].operation == "generic.inspect"
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_forge_blocks_the_aap_process_itself(services):
    with pytest.raises(ForgeError, match="blocks its own process"):
        services.forge.analyze(__import__("os").getpid())

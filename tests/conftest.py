from __future__ import annotations

from collections.abc import Iterator

import pytest

from aap_platform.config import Settings
from aap_platform.services import Services, build_services


@pytest.fixture
def settings(tmp_path):
    return Settings(
        host="127.0.0.1",
        port=9700,
        data_dir=tmp_path / "data",
        plugin_dir=tmp_path / "plugins",
        allow_remote=False,
        enable_a2a=False,
        csrf_token="test-csrf-token",
        model_provider="echo",
        model_name="echo",
    ).normalized()


@pytest.fixture
def services(settings) -> Iterator[Services]:
    value = build_services(settings)
    try:
        yield value
    finally:
        value.db.close()

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, replace
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True, slots=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 9700
    data_dir: Path = Path(".aap-data")
    plugin_dir: Path = Path("plugins")
    allow_remote: bool = False
    enable_a2a: bool = True
    a2a_bearer_token: str | None = None
    public_base_url: str | None = None
    csrf_token: str = ""
    model_provider: str = "echo"
    model_base_url: str = "http://127.0.0.1:11434/v1"
    model_name: str = "qwen3"
    model_api_key_env: str = "OPENAI_API_KEY"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            host=os.getenv("AAP_HOST", "127.0.0.1"),
            port=int(os.getenv("AAP_PORT", "9700")),
            data_dir=Path(os.getenv("AAP_DATA_DIR", ".aap-data")),
            plugin_dir=Path(os.getenv("AAP_PLUGIN_DIR", "plugins")),
            allow_remote=_env_bool("AAP_ALLOW_REMOTE", False),
            enable_a2a=_env_bool("AAP_ENABLE_A2A", True),
            a2a_bearer_token=os.getenv("AAP_A2A_BEARER_TOKEN") or None,
            public_base_url=os.getenv("AAP_PUBLIC_BASE_URL") or None,
            csrf_token=secrets.token_urlsafe(32),
            model_provider=os.getenv("AAP_MODEL_PROVIDER", "echo"),
            model_base_url=os.getenv("AAP_MODEL_BASE_URL", "http://127.0.0.1:11434/v1"),
            model_name=os.getenv("AAP_MODEL_NAME", "qwen3"),
            model_api_key_env=os.getenv("AAP_MODEL_API_KEY_ENV", "OPENAI_API_KEY"),
        ).normalized()

    def normalized(self) -> "Settings":
        data_dir = self.data_dir.expanduser().resolve()
        plugin_dir = self.plugin_dir.expanduser().resolve()
        csrf = self.csrf_token or secrets.token_urlsafe(32)
        return replace(self, data_dir=data_dir, plugin_dir=plugin_dir, csrf_token=csrf)

    @property
    def database_path(self) -> Path:
        return self.data_dir / "aap.db"

    @property
    def identity_dir(self) -> Path:
        return self.data_dir / "identity"

    @property
    def base_url(self) -> str:
        if self.public_base_url:
            return self.public_base_url.rstrip("/")
        display_host = "127.0.0.1" if self.host in {"0.0.0.0", "::"} else self.host
        return f"http://{display_host}:{self.port}"

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.identity_dir.mkdir(parents=True, exist_ok=True)
        self.plugin_dir.mkdir(parents=True, exist_ok=True)

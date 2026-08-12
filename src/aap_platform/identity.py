from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


class IdentityManager:
    """Persistent Ed25519 identity for the local AAP host."""

    def __init__(self, identity_dir: Path) -> None:
        self.identity_dir = identity_dir
        self.identity_dir.mkdir(parents=True, exist_ok=True)
        self.private_key_path = identity_dir / "host_ed25519.pem"
        self._private_key = self._load_or_create()

    def _load_or_create(self) -> Ed25519PrivateKey:
        if self.private_key_path.exists():
            data = self.private_key_path.read_bytes()
            key = serialization.load_pem_private_key(data, password=None)
            if not isinstance(key, Ed25519PrivateKey):
                raise TypeError("AAP identity file is not an Ed25519 private key")
            return key

        key = Ed25519PrivateKey.generate()
        pem = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        self.private_key_path.write_bytes(pem)
        try:
            os.chmod(self.private_key_path, 0o600)
        except OSError:
            pass
        return key

    @property
    def public_key(self) -> Ed25519PublicKey:
        return self._private_key.public_key()

    @property
    def public_key_b64(self) -> str:
        raw = self.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    @property
    def fingerprint(self) -> str:
        raw = self.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return "ed25519:" + hashlib.sha256(raw).hexdigest()[:32]

    def sign_bytes(self, data: bytes) -> str:
        return base64.urlsafe_b64encode(self._private_key.sign(data)).decode("ascii").rstrip("=")

    def sign_payload(self, payload: dict[str, Any]) -> str:
        return self.sign_bytes(canonical_json_bytes(payload))

    def verify_payload(self, payload: dict[str, Any], signature: str) -> bool:
        return self.verify_with_public_key(payload, signature, self.public_key_b64)

    @staticmethod
    def verify_with_public_key(
        payload: dict[str, Any], signature: str, public_key_b64: str
    ) -> bool:
        try:
            public_padding = "=" * (-len(public_key_b64) % 4)
            sig_padding = "=" * (-len(signature) % 4)
            public_raw = base64.urlsafe_b64decode(public_key_b64 + public_padding)
            signature_raw = base64.urlsafe_b64decode(signature + sig_padding)
            Ed25519PublicKey.from_public_bytes(public_raw).verify(
                signature_raw, canonical_json_bytes(payload)
            )
            return True
        except Exception:
            return False

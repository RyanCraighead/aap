from __future__ import annotations

import hashlib
from typing import Any

from .db import Database
from .identity import IdentityManager, canonical_json_bytes
from .models import AuditEvent


class AuditService:
    def __init__(self, db: Database, identity: IdentityManager) -> None:
        self.db = db
        self.identity = identity

    def record(
        self,
        actor: str,
        action: str,
        target: str,
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        with self.db.locked():
            event = AuditEvent(
                actor=actor,
                action=action,
                target=target,
                details=details or {},
                previous_hash=self.db.last_audit_hash(),
            )
            hash_payload = {
                "id": event.id,
                "timestamp": event.timestamp.isoformat(),
                "actor": event.actor,
                "action": event.action,
                "target": event.target,
                "details": event.details,
                "previous_hash": event.previous_hash,
            }
            event.event_hash = hashlib.sha256(canonical_json_bytes(hash_payload)).hexdigest()
            event.signature = self.identity.sign_payload({"event_hash": event.event_hash})
            event.sequence = self.db.append_audit(event)
            return event

    def list(self, limit: int = 100) -> list[AuditEvent]:
        return [AuditEvent.model_validate(item) for item in self.db.list_audit_raw(limit=limit)]

    def verify_chain(self) -> dict[str, Any]:
        raw_events = self.db.list_audit_raw(limit=1_000_000, ascending=True)
        previous_hash = ""
        errors: list[str] = []
        for raw in raw_events:
            event = AuditEvent.model_validate(raw)
            if event.previous_hash != previous_hash:
                errors.append(f"sequence {event.sequence}: previous hash mismatch")
            hash_payload = {
                "id": event.id,
                "timestamp": event.timestamp.isoformat(),
                "actor": event.actor,
                "action": event.action,
                "target": event.target,
                "details": event.details,
                "previous_hash": event.previous_hash,
            }
            calculated = hashlib.sha256(canonical_json_bytes(hash_payload)).hexdigest()
            if calculated != event.event_hash:
                errors.append(f"sequence {event.sequence}: event hash mismatch")
            if not self.identity.verify_payload(
                {"event_hash": event.event_hash}, event.signature
            ):
                errors.append(f"sequence {event.sequence}: signature mismatch")
            previous_hash = event.event_hash
        return {
            "valid": not errors,
            "events": len(raw_events),
            "head": previous_hash,
            "errors": errors,
        }

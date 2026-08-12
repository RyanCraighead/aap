from __future__ import annotations

import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any

from .audit import AuditService
from .db import Database
from .identity import IdentityManager
from .models import CapabilityGrant, GrantState, utcnow


class GrantError(PermissionError):
    pass


class GrantService:
    KIND = "grant"

    def __init__(self, db: Database, identity: IdentityManager, audit: AuditService) -> None:
        self.db = db
        self.identity = identity
        self.audit = audit

    def issue(
        self,
        *,
        subject_agent_id: str,
        audience_agent_id: str,
        capability_ids: list[str],
        constraints: dict[str, Any] | None = None,
        max_invocations: int = 1,
        expires_at: datetime,
        reason: str = "",
        actor: str = "local-user",
    ) -> CapabilityGrant:
        if not capability_ids:
            raise ValueError("a grant must include at least one capability")
        if not 1 <= max_invocations <= 10_000:
            raise ValueError("max_invocations must be between 1 and 10000")
        if expires_at <= utcnow():
            raise ValueError("expires_at must be in the future")
        grant = CapabilityGrant(
            issuer_fingerprint=self.identity.fingerprint,
            subject_agent_id=subject_agent_id,
            audience_agent_id=audience_agent_id,
            capability_ids=sorted(set(capability_ids)),
            constraints=constraints or {},
            max_invocations=max_invocations,
            expires_at=expires_at,
            nonce=secrets.token_urlsafe(24),
            reason=reason,
        )
        grant.signature = self.identity.sign_payload(grant.signed_payload())
        self.db.upsert(self.KIND, grant.id, grant)
        self.audit.record(
            actor,
            "grant.issue",
            grant.id,
            {
                "subject": subject_agent_id,
                "audience": audience_agent_id,
                "capabilities": grant.capability_ids,
                "expires_at": grant.expires_at.isoformat(),
                "max_invocations": max_invocations,
            },
        )
        return grant

    def list(self) -> list[CapabilityGrant]:
        grants = self.db.list(self.KIND, CapabilityGrant)
        changed = False
        for grant in grants:
            self._validate_signature(grant)
            if grant.state == GrantState.ACTIVE and grant.expires_at <= utcnow():
                grant.state = GrantState.EXPIRED
                self._resign(grant)
                self.db.upsert(self.KIND, grant.id, grant)
                changed = True
        if changed:
            grants = self.db.list(self.KIND, CapabilityGrant)
        return grants

    def get(self, grant_id: str) -> CapabilityGrant:
        grant = self.db.get(self.KIND, grant_id, CapabilityGrant)
        if not grant:
            raise GrantError("grant not found")
        return grant

    def revoke(self, grant_id: str, actor: str = "local-user") -> CapabilityGrant:
        grant = self.get(grant_id)
        self._validate_signature(grant)
        grant.state = GrantState.REVOKED
        self._resign(grant)
        self.db.upsert(self.KIND, grant.id, grant)
        self.audit.record(actor, "grant.revoke", grant.id)
        return grant

    def authorize(
        self,
        *,
        grant_id: str,
        subject_agent_id: str,
        audience_agent_id: str,
        capability_id: str,
        parameters: dict[str, Any],
        consume: bool = True,
    ) -> CapabilityGrant:
        # Keep validation and use-count mutation atomic within this host process.
        with self.db.locked():
            grant = self.get(grant_id)
            self._validate_signature(grant)
            if grant.state != GrantState.ACTIVE:
                raise GrantError(f"grant is {grant.state.value}")
            if grant.expires_at <= utcnow():
                grant.state = GrantState.EXPIRED
                self._resign(grant)
                self.db.upsert(self.KIND, grant.id, grant)
                raise GrantError("grant has expired")
            if grant.used_invocations >= grant.max_invocations:
                grant.state = GrantState.EXHAUSTED
                self._resign(grant)
                self.db.upsert(self.KIND, grant.id, grant)
                raise GrantError("grant is exhausted")
            if grant.subject_agent_id != subject_agent_id:
                raise GrantError("grant subject mismatch")
            if grant.audience_agent_id != audience_agent_id:
                raise GrantError("grant audience mismatch")
            if capability_id not in grant.capability_ids:
                raise GrantError("capability is outside the grant")
            self._check_constraints(grant.constraints, parameters)
            if consume:
                grant.used_invocations += 1
                if grant.used_invocations >= grant.max_invocations:
                    grant.state = GrantState.EXHAUSTED
                self._resign(grant)
                self.db.upsert(self.KIND, grant.id, grant)
                self.audit.record(
                    subject_agent_id,
                    "grant.consume",
                    grant.id,
                    {
                        "audience": audience_agent_id,
                        "capability": capability_id,
                        "invocation": grant.used_invocations,
                    },
                )
            return grant

    def _resign(self, grant: CapabilityGrant) -> None:
        grant.signature = self.identity.sign_payload(grant.signed_payload())

    def _validate_signature(self, grant: CapabilityGrant) -> None:
        if grant.issuer_fingerprint != self.identity.fingerprint:
            raise GrantError("grant issuer is not this AAP host")
        if not self.identity.verify_payload(grant.signed_payload(), grant.signature):
            raise GrantError("grant signature is invalid")

    def _check_constraints(self, constraints: dict[str, Any], parameters: dict[str, Any]) -> None:
        unknown_top_level = set(constraints) - {"parameters"}
        if unknown_top_level:
            raise GrantError(
                f"unsupported grant constraint sections: {sorted(unknown_top_level)}"
            )
        parameter_rules = constraints.get("parameters", {})
        if not isinstance(parameter_rules, dict):
            raise GrantError("grant parameter constraints must be an object")
        allowed_operators = {
            "required",
            "equals",
            "allowed_values",
            "max",
            "min",
            "max_length",
            "min_length",
            "pattern",
            "path_prefixes",
        }
        for name, rule in parameter_rules.items():
            if not isinstance(rule, dict):
                raise GrantError(f"constraint for parameter {name} must be an object")
            unknown = set(rule) - allowed_operators
            if unknown:
                raise GrantError(
                    f"unsupported constraint operators for {name}: {sorted(unknown)}"
                )
            value = parameters.get(name)
            if rule.get("required") and name not in parameters:
                raise GrantError(f"required parameter is missing: {name}")
            if name not in parameters:
                continue
            if "equals" in rule and value != rule["equals"]:
                raise GrantError(f"parameter {name} must equal the granted value")
            if "allowed_values" in rule and value not in rule["allowed_values"]:
                raise GrantError(f"parameter {name} is not in the allowed set")
            if "max" in rule:
                try:
                    if value > rule["max"]:
                        raise GrantError(f"parameter {name} exceeds the granted maximum")
                except TypeError as exc:
                    raise GrantError(f"parameter {name} cannot be compared to max") from exc
            if "min" in rule:
                try:
                    if value < rule["min"]:
                        raise GrantError(f"parameter {name} is below the granted minimum")
                except TypeError as exc:
                    raise GrantError(f"parameter {name} cannot be compared to min") from exc
            if "max_length" in rule:
                try:
                    if len(value) > int(rule["max_length"]):
                        raise GrantError(f"parameter {name} exceeds the granted maximum length")
                except TypeError as exc:
                    raise GrantError(f"parameter {name} has no length") from exc
            if "min_length" in rule:
                try:
                    if len(value) < int(rule["min_length"]):
                        raise GrantError(f"parameter {name} is below the granted minimum length")
                except TypeError as exc:
                    raise GrantError(f"parameter {name} has no length") from exc
            if "pattern" in rule:
                if not isinstance(value, str) or re.fullmatch(str(rule["pattern"]), value) is None:
                    raise GrantError(f"parameter {name} does not match the granted pattern")
            if "path_prefixes" in rule:
                self._check_path_prefix(name, value, rule["path_prefixes"])

    @staticmethod
    def _check_path_prefix(name: str, value: Any, prefixes: list[str]) -> None:
        if not isinstance(value, str):
            raise GrantError(f"parameter {name} must be a path string")
        candidate = Path(value).expanduser().resolve(strict=False)
        allowed = [Path(prefix).expanduser().resolve(strict=False) for prefix in prefixes]
        if not any(candidate == root or root in candidate.parents for root in allowed):
            raise GrantError(f"path parameter {name} is outside the granted roots")

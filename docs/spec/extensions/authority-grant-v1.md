# AAP A2A extension: authority grant v1

Provisional URI:

```text
https://ryancraighead.com/aap/extensions/authority-grant/v1
```

## Purpose

Carries or references a signed, constrained authority grant for an application operation.

## Payload

```json
{
  "grant": {
    "id": "grant_...",
    "issuer_fingerprint": "ed25519:sha256:...",
    "subject_agent_id": "agent_remote_planner",
    "audience_agent_id": "agent_projected_notepad",
    "capability_ids": ["notepad.set_text"],
    "constraints": {
      "parameters": {
        "value": {"required": true, "max_length": 2000}
      }
    },
    "max_invocations": 1,
    "used_invocations": 0,
    "state": "active",
    "issued_at": "2026-08-12T00:00:00Z",
    "expires_at": "2026-08-12T00:05:00Z",
    "nonce": "base64url-random",
    "reason": "Apply the user-reviewed draft",
    "signature": "base64url-ed25519-signature"
  },
  "presentation": {
    "taskId": "a2a-task-id",
    "requestedCapability": "notepad.set_text",
    "parameterDigest": "sha256:..."
  }
}
```

## Verification

The grant signature covers both immutable authority and mutable consumption state. AAP re-signs `used_invocations` and `state` whenever a grant is consumed, expired, exhausted, or revoked.

The audience must verify:

1. trusted issuer key
2. signature over canonical grant payload
3. authenticated caller maps to subject
4. target app agent maps to audience
5. capability inclusion
6. expiry and state
7. nonce/replay status
8. invocation allowance
9. all constraints
10. parameter digest, when present

## Delegation

Version 1 does not imply delegation. A subject cannot transfer the grant. A future profile may add an explicit maximum delegation depth and signed delegation chain.

## Result receipt

A completed action should return a signed receipt containing grant ID, task ID, normalized parameter digest, adapter identity/version, result digest, verification evidence, timestamp, and audit event hash.

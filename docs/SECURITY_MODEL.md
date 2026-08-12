# Security model

## Status

AAP is alpha software. Its current design is suitable for local experimentation with explicitly selected applications. It has not received an independent security audit and should not be treated as a hardened enterprise control plane.

## Security goals

AAP aims to guarantee:

1. Application attachment requires an explicit user-selected process.
2. Model messages do not automatically authorize application effects.
3. Every effectful adapter call is tied to a signed capability grant.
4. Grants are narrow in subject, audience, capability, parameters, time, and use count.
5. Adapter inputs are schema-validated.
6. Adapter results and verification evidence are auditable.
7. Host identity survives restart.
8. Remote exposure is opt-in and authenticated.
9. Plugin paths cannot escape their package by ordinary path traversal.
10. Unsupported operations fail closed.

## Non-goals in the alpha

AAP does not yet guarantee:

- kernel-level isolation from a hostile target process
- containment of a malicious native adapter in the same OS account
- enterprise multi-tenant separation
- secure operation on a compromised host
- protection from an administrator/root attacker
- full supply-chain verification of plugin packages
- endpoint detection/response functionality
- bypassing application security controls

## Threat actors

### Untrusted model output

A model may hallucinate capability names, insert malicious parameters, follow prompt injection from application content, or attempt to broaden its own authority.

Mitigation: the runtime produces proposals only; grants and adapter schema/policy determine executable authority.

### Malicious remote agent

A remote A2A agent may forge identity claims, replay messages, request dangerous actions, or send hostile content.

Mitigation: remote server authentication, future signed A2A extension grants, narrow capability grants, no public raw execution route, and text-safe UI rendering.

### Malicious plugin package

A plugin may attempt path traversal, launch an unexpected process, declare a dangerous operation as read-only, or exploit an adapter runtime.

Mitigation: path containment, manifest validation, unsupported operations failing closed, risk display, and future signatures/sandboxing. The current loader does not make arbitrary native plugin code safe.

### Hostile target application

A target process may expose misleading accessibility metadata, change windows during a call, or attack an in-process bridge.

Mitigation: least-invasive out-of-process methods first, version/hash pinning in manifests, explicit verification, and minimizing in-process code.

### Local web attacker

A malicious page may attempt cross-site requests to the loopback API.

Mitigation: mutation token required through `X-AAP-CSRF`, no permissive CORS, loopback binding by default, and trusted Host validation.

## Identity

On first run, AAP creates an Ed25519 private key and public key in the data directory. The public-key fingerprint identifies the host.

Private-key requirements for deployment:

- restrict filesystem access to the AAP user
- include the key in encrypted backups only
- do not commit `.aap-data`
- rotate the identity if compromise is suspected

Identity rotation invalidates verification assumptions for grants signed by the old key unless the old public key is retained as a trust record.

## Capability grant

A grant is a signed authorization record:

```json
{
  "id": "grant_...",
  "issuer_fingerprint": "ed25519:...",
  "subject_agent_id": "agent_planner",
  "audience_agent_id": "agent_notepad",
  "capability_ids": ["notepad.set_text"],
  "constraints": {
    "parameters": {
      "value": {"required": true, "max_length": 2000}
    }
  },
  "max_invocations": 1,
  "used_invocations": 0,
  "state": "active",
  "issued_at": "...",
  "expires_at": "...",
  "nonce": "...",
  "reason": "Write the reviewed draft",
  "signature": "..."
}
```

Authorization checks:

- signature verifies against the host identity
- state is active
- current time is before expiry
- invocation allowance remains
- caller matches subject
- application agent matches audience
- requested capability is included
- each constrained parameter satisfies its rule

The alpha supports:

- exact equality
- allowed-value sets
- numeric minimum/maximum
- string-length maximum
- filesystem path prefixes

Unknown constraint operators reject the request.

## Grant consumption and replay

AAP increments the use count before adapter execution. This prevents two concurrent requests from both consuming the last allowed invocation. The current use count and grant state are themselves part of the signed payload and are re-signed on consume, expiry, exhaustion, and revocation, so a database edit cannot silently restore spent authority. An adapter failure still consumes that authorization because an attempt occurred and may have partially affected the target.

A production distributed implementation should additionally maintain a globally unique nonce-consumption ledger and use transactional or consensus-backed consumption when several hosts verify the same grant.

## Prompt injection boundary

Application content must be treated as untrusted input. An app agent can describe or summarize content, but instructions embedded in a document cannot amend its system prompt or grant.

Recommended adapter pattern:

1. Read state through a read capability.
2. Label returned content as untrusted application data.
3. Ask a logical agent for a proposed operation.
4. Normalize the proposal to a typed capability call.
5. Show complete parameters and consequences to the user or policy engine.
6. Issue a narrow grant.
7. Execute and independently verify.

## Adapter risk levels

- `read`: observes state without intended mutation
- `write`: changes ordinary application state
- `destructive`: deletes, overwrites, sends, publishes, pays, or irreversibly changes state
- `privileged`: crosses an OS/application privilege boundary or controls a high-impact subsystem

Risk labels are metadata, not enforcement by themselves. Policy should use the label to determine approval requirements and UI severity.

## Verification

A capability may define a verification rule. Examples:

- process remains alive
- expected file exists
- UI value matches
- application reports a new document revision
- output artifact hash matches

Execution success and effect verification are distinct. A click can succeed while the intended state transition fails.

## Sensitive processes

AAP blocks a defensive set of process-name categories by default, including security tooling and common anti-cheat/protected-process names. This is not a complete security catalogue. Future releases should combine:

- signed publisher policy
- process protection level
- integrity level
- executable location
- user/administrator policy
- adapter allowlists

## UI rendering

The dashboard creates DOM nodes and places remote/plugin/application values in `textContent`. It does not concatenate those values into event-handler attributes or trusted HTML.

## Remote mode

Remote mode is disabled by default. Enabling it requires:

```text
AAP_ALLOW_REMOTE=true
AAP_A2A_BEARER_TOKEN=<strong random token>
```

Generated Agent Cards declare the configured bearer scheme, and the dashboard asks for the credential only after the static shell loads. The browser stores it in `sessionStorage`, not persistent local storage. The current bearer boundary is appropriate only for controlled development networks. A production deployment should add:

- TLS
- an identity-aware reverse proxy
- short-lived client credentials
- per-agent authentication
- rate limiting
- request-size limits
- origin and host policy
- structured security logging
- separate dashboard and A2A audiences

## Plugin and MCP execution

The Agent Plugin loader validates metadata. It does not yet sandbox every declared MCP server. Starting a plugin command grants that process the rights of the AAP OS user unless an external sandbox is applied.

Required future controls:

- package signatures and publisher trust
- explicit install approval
- dependency lockfiles
- subprocess sandbox profile
- filesystem/network capability declarations
- resource limits
- process supervision
- update rollback

## Dynamic instrumentation

The current runtime does not inject arbitrary hooks. Any future instrumentation feature must require:

- user ownership/authorization attestation
- per-application adapter package
- executable version/hash pinning
- documented hook purpose
- signed native bridge
- crash containment
- uninstall/recovery path
- protected-process exclusion
- explicit opt-in separate from ordinary attachment

## Disclosure

Report vulnerabilities privately using the instructions in [`../SECURITY.md`](../SECURITY.md). Do not publish a working exploit before a coordinated fix is available.

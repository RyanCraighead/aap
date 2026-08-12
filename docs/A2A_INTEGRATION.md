# A2A integration

## Decision

AAP uses **A2A 1.0** as its interoperable agent communication protocol.

AAP does not maintain parallel proprietary endpoints for generic chat, agent discovery, task status, cancellation, streaming, or artifacts. Those concerns belong to A2A.

AAP adds application-specific semantics through host policy and negotiated extensions.

## Responsibility split

### A2A owns

- Agent Cards
- supported interfaces and protocol binding
- skills
- messages and parts
- task identity and context identity
- task lifecycle
- streaming and updates
- artifacts
- cancellation
- authentication declarations
- remote interoperability

### AAP owns

- process/application selection
- application binding identity
- adapter selection and invocation
- signed capability grants
- local policy and approval UI
- logical-agent context isolation
- model routing
- workflow DAGs
- plugin installation and adapter provenance
- audit and result receipts

## Projected Agent Cards

Each logical agent is mounted at a stable URL prefix:

```text
/a2a/agents/{agent_id}/.well-known/agent-card.json
/a2a/agents/{agent_id}/
```

The card advertises the logical agent's role and available high-level skills. A bound application agent's card should not expose unapproved low-level operations as automatically executable powers. Capability presence means the application façade understands an operation; policy still determines whether a caller can exercise it.

## A2A executor

The A2A executor maps incoming task text to a logical-agent turn:

1. Resolve A2A task/context.
2. Mark the task working.
3. invoke `LogicalAgentRuntime.run_turn()` with an isolated context ID.
4. publish the resulting text as an artifact.
5. complete the task.

Action proposals in the result remain proposals. They do not bypass the grant path.

## Authentication

The alpha supports a server bearer token when remote mode is enabled. Agent Cards remain discoverable while task and management routes require credentials. When a bearer token is configured, generated Agent Cards declare an A2A HTTP bearer security scheme and matching security requirement.

The dashboard shell is public so it can load, then asks for the token and keeps it in browser `sessionStorage`; the control API never returns that token. Production profiles should replace this development boundary with TLS and identity-aware authentication. AAP grant subjects must be mapped to the authenticated A2A principal, not a self-asserted message field.

## AAP extensions

AAP extension URIs should be stable, versioned, and independently documented:

```text
https://ryancraighead.com/aap/extensions/app-binding/v1
https://ryancraighead.com/aap/extensions/authority-grant/v1
https://ryancraighead.com/aap/extensions/workflow/v1
```

Until those URLs are published, the repository documents their payloads in [`spec/extensions`](spec/extensions).

### App binding

Communicates which concrete application instance a projected agent represents. It can include a privacy-preserving host identity, application product, adapter identity, target fingerprint, and binding status.

### Authority grant

Carries or references a signed capability grant. It is not a general bearer token. The audience, subject, capabilities, expiry, and constraints are part of the signed payload.

### Workflow

Carries workflow correlation such as workflow ID, node ID, parent task, dependency IDs, role, attempt, and budget.

## Authorization-required tasks

A side-effecting task should follow this flow:

```text
remote caller sends task
        │
        ▼
app agent determines an exact typed action is needed
        │
        ▼
A2A task enters authorization-required state
        │
        ▼
AAP displays full parameters and consequences
        │
        ▼
user/policy issues signed capability grant
        │
        ▼
app agent resumes and invokes ActionService
        │
        ▼
artifact + signed result receipt returned
```

The current A2A bridge implements task-backed logical conversation. End-to-end extension negotiation and task resumption after a remote grant are next-stage work.

## Local optimization

Logical agents on one AAP host do not need to serialize every internal message over HTTP. AAP may use in-process calls while retaining A2A-compatible message/task objects at the boundary.

This preserves:

- local speed
- one model pool
- one policy engine
- remote interoperability

## Discovery

AAP supports three discovery paths conceptually:

1. direct configured Agent Card URL
2. registry/catalogue
3. local network discovery that resolves to an Agent Card

Local discovery should advertise an A2A card URL, not invent a second capability schema.

## Why not a custom transport

A custom A2A binding would need to reproduce task semantics, errors, authentication, streaming, artifacts, versioning, and interoperability. AAP initially uses the standard JSON-RPC HTTP binding from the official SDK.

## Compatibility strategy

- Pin a supported major range of the official SDK.
- Keep A2A types inside the gateway boundary.
- Convert AAP domain objects to/from A2A in one module.
- Run official conformance tests once public extension endpoints stabilize.
- Never leak adapter internals as an assumed A2A implementation detail.

# Architecture

## Purpose

AAP is a local-first control plane that projects logical agents onto existing applications while keeping application authority explicit, constrained, and auditable.

It is not a replacement for A2A or MCP. It coordinates them around a concrete application instance and a human-controlled trust boundary.

## System context

```text
┌─────────────────────────────────────────────────────────────────────┐
│ AAP Shell                                                          │
│ Dashboard · app companion bar · approvals · topology · audit       │
└───────────────────────────────┬─────────────────────────────────────┘
                                │ local authenticated management API
┌───────────────────────────────▼─────────────────────────────────────┐
│ AAP Host / Control Plane                                            │
│                                                                     │
│  persistent identity     signed grants       audit hash chain       │
│  process registry        plugin loader        Adapter Forge          │
│  logical-agent runtime   model scheduler      workflow engine        │
│  A2A gateway             app bindings         action service         │
└───────────────┬────────────────────────────────┬────────────────────┘
                │                                │
       local deterministic adapters             A2A 1.0
                │                                │
┌───────────────▼─────────────────┐    ┌─────────▼────────────────────┐
│ Existing applications           │    │ Remote agents and other AAP  │
│ API · plugin · MCP · UIA · DOM  │    │ hosts                        │
└─────────────────────────────────┘    └──────────────────────────────┘
```

## Trust domains

AAP separates five domains:

1. **Human control plane** — local dashboard or trusted operator.
2. **AAP host** — identity, state, grants, adapters, and execution policy.
3. **Logical agents** — untrusted or partially trusted model-driven roles.
4. **Application adapters** — deterministic code with explicit capabilities.
5. **Remote A2A peers** — independently authenticated agents outside the process.

A model response is data. It does not become authority merely because it appears in an assistant message.

## Primary components

### Settings

`config.py` defines immutable runtime configuration and normalizes storage/plugin paths. The server is loopback-only by default. Remote mode requires an explicit bearer token.

### Database

`db.py` is a small SQLite persistence layer with:

- WAL mode
- JSON object storage by kind and ID
- logical-agent conversation storage
- append-only audit rows
- transactions serialized through a process-local lock

The generic object store makes the alpha implementation easy to evolve. A future production release can migrate high-volume resources into normalized tables without changing service boundaries.

### Identity manager

`identity.py` creates a persistent Ed25519 key pair on first boot. The private key remains in the configured data directory. The public key fingerprint becomes the stable host identity.

It signs:

- capability grants
- audit events
- future A2A extension receipts

### Audit service

`audit.py` appends canonicalized events to a signed hash chain:

```text
H(event[n]) = SHA-256(previous_hash || canonical_event_payload)
```

Each event includes its sequence, previous hash, event hash, and Ed25519 signature. Verification checks sequence continuity, previous-hash continuity, recomputed event hashes, and signatures.

### Process discovery

`registry.py::ProcessDiscovery` reads process metadata with `psutil`. Discovery is read-only and does not attach, inject, or manipulate a process.

### App registry

The registry owns:

- `AppBinding`: one adapter bound to one concrete process snapshot
- `LogicalAgent`: the AAP identity projected over the binding
- lifecycle persistence
- sensitive-process policy
- adapter compatibility checks

A binding is not an implicit authorization. It says what app an agent represents, not what another agent may do to that app.

### Adapter manager

`adapters/base.py` defines the deterministic adapter contract:

```python
async def execute(
    capability_id: str,
    parameters: dict[str, Any],
    context: AdapterContext,
) -> ActionResult:
    ...
```

Every adapter publishes an `AdapterManifest` containing:

- target selector
- integration methods
- capabilities
- JSON input schemas
- risk classifications
- verification rules
- plugin provenance

The manager validates capability parameters before invocation.

### Built-in adapters

`builtin.generic-process` exposes one read-only operation: `process.inspect`.

`builtin.windows-uia` is optional and exposes bounded UI-tree reads plus explicitly selected invoke/value operations. It imports `pywinauto` only when invoked on Windows.

### Adapter Forge

`forge.py` gathers bounded evidence about a selected process and ranks possible integration surfaces. It creates a disabled candidate manifest, not an enabled hook.

### Agent Plugin loader

`plugins.py` reads the portable Agent Plugins 1.0 core and the AAP reverse-domain extension. It enforces package path containment and fails closed on unknown operation implementations.

### Grant service

`grants.py` creates and verifies signed capability grants. Authorization binds:

- issuer fingerprint
- subject agent
- audience/application agent
- capability list
- constraints
- expiry
- maximum invocation count
- nonce

A successful call consumes an invocation before adapter execution so concurrent calls cannot reuse the final allowance.

### Action service

`registry.py::ActionService` is the only supported application-effect path. It:

1. Resolves the binding and adapter.
2. Resolves and schema-validates the capability.
3. Verifies and consumes the grant.
4. Executes the deterministic adapter.
5. Records success/failure and verification data in the audit ledger.

### Model pool

`model_pool.py` separates physical model providers from logical agents. A model profile owns a semaphore, enabling serialized time-slicing or bounded concurrency.

Backends:

- `echo`: deterministic offline development backend
- `openai_compatible`: local or hosted `/v1/chat/completions`

### Logical-agent runtime

`runtime.py` gives each agent a separate context and system prompt. Conversation history is persisted by `(agent_id, context_id)`.

The runtime recognizes an explicit fenced `aap-actions` proposal format but does not execute the proposal. A caller must turn it into a constrained grant-backed action.

### Workflow orchestrator

`orchestrator.py` validates acyclic workflow specs and executes ready nodes. Supported node kinds:

- `agent`
- `app_action`
- `merge`
- `human_gate`

Independent ready nodes can run concurrently, subject to model-profile semaphores. Sequential mode limits execution to one ready node.

### A2A gateway

`a2a_gateway.py` uses the official A2A Python SDK when present. Each logical agent receives:

- a public Agent Card
- a dedicated URL prefix
- an executor backed by the logical-agent runtime
- A2A task and artifact semantics

AAP-specific authority and binding metadata belong in negotiated extensions rather than a proprietary replacement transport.

### UI and companion bar

The browser UI is an operator control plane. Mutation requests carry a per-process CSRF token.

`overlay.py` is an external companion-window prototype. It follows a selected target window rather than injecting UI solely to draw a bar.

## Important object relationships

```text
ProcessSnapshot
      │
      ▼
AppBinding ─────► AdapterManifest ─────► Capability
      │
      ▼
LogicalAgent ───► ModelProfile
      │
      ├────────► A2A Agent Card
      └────────► WorkflowNode

CapabilityGrant
      ├── subject_agent_id
      ├── audience_agent_id (the bound application agent)
      └── capability_ids
```

## App projection lifecycle

1. Discover process metadata.
2. User explicitly selects a process.
3. Forge or plugin resolves an adapter.
4. Registry validates process policy and adapter target.
5. Registry persists `AppBinding`.
6. Registry creates an application-scoped `LogicalAgent`.
7. A2A gateway publishes the logical agent.
8. User or orchestrator grants a caller bounded authority.
9. Action service invokes the adapter and audits the result.
10. Binding becomes stale/detached if the process identity changes or exits.

## Why projection instead of in-process replication

AAP does not copy a complete model runtime, credential store, HTTP server, and database into every application. It creates a logical projection in the trusted host and deploys only the minimum bridge needed by the adapter.

Benefits:

- one hardened identity and policy boundary
- no repeated model memory use
- centralized updates and revocation
- lower crash risk inside target applications
- easier auditing
- app agents remain distinct over A2A

## Extension points

- New deterministic adapters
- New Forge probes
- New model backends
- New workflow node kinds
- MCP process supervision
- New A2A extension profiles
- Native Windows shell/overlay implementation
- Signed integration registry

## Failure behavior

Trust-sensitive paths fail closed:

- unknown capability → reject
- invalid JSON schema → reject
- expired/revoked/exhausted grant → reject
- subject/audience mismatch → reject
- constraint mismatch → reject
- unsupported manifest operation → reject
- missing optional integration dependency → reject with diagnosis
- generated adapter not reviewed → remains disabled

The system does not reinterpret an unknown operation using an LLM.

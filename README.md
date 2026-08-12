# AAP — Agentic Application Platform

AAP turns **existing applications** into scoped, interoperable agents without requiring those applications to have been designed for AI.

A user explicitly selects a running application. AAP finds the least-invasive integration surface, binds a deterministic adapter to that application, projects a logical agent over it, publishes the agent through **A2A 1.0**, and routes every side effect through a short-lived, signed capability grant.

> **A2A is the communication plane. AAP is the application-projection, authority, adapter, orchestration, and local-model execution plane.**

AAP is currently an **alpha reference implementation**. It is local-first and binds to `127.0.0.1` by default. Do not expose it to another machine until you have configured remote authentication and understood the security model.

## What is implemented

This repository is not only a protocol sketch. The current control plane includes:

- Explicit process discovery and attachment
- Per-application logical agents and A2A Agent Cards
- A safe generic process adapter
- An optional Windows UI Automation adapter
- Adapter Forge analysis with least-invasive surface ranking
- Agent Plugins 1.0 package discovery
- AAP's `com.ryancraighead.aap` plugin extension
- Persistent Ed25519 host identity
- Signed, expiring, invocation-bounded capability grants
- Parameter and path constraints
- A single grant-gated action execution path
- Tamper-evident, signed audit records
- Persistent SQLite state
- Logical-agent contexts and mailboxes
- A configurable local/OpenAI-compatible model pool
- A Virtual Swarm that time-slices one model across isolated roles
- Workflow DAG execution, dependency handling, merge nodes, and human gates
- A2A 1.0-compatible per-agent server mounts when the official SDK is installed
- A browser control plane and a native Windows companion-bar prototype
- Tests and CI for the trust-sensitive core

## Core idea

Traditional automation asks a model to operate a monolithic computer interface. AAP instead creates a network of **application-bound agents**:

```text
                         A2A network
                              │
                    ┌─────────▼─────────┐
                    │ App-Agent Façade  │
                    │ card · tasks      │
                    └─────────┬─────────┘
                              │
                    scoped internal call
                              │
                    ┌─────────▼─────────┐
                    │ Deterministic     │
                    │ App Adapter       │
                    └─────────┬─────────┘
                              │
      API · plugin · MCP · UIA · DOM · instrumentation
                              │
                    ┌─────────▼─────────┐
                    │ Existing Program  │
                    └───────────────────┘
```

The projected agent has its own identity, role, prompt, context, mailbox, model route, capabilities, application binding, and authority limits. The model may propose an operation, but the adapter—not free-form model output—executes it.

## Standards boundary

AAP deliberately does not invent another general agent transport.

| Layer | Responsibility |
|---|---|
| **A2A 1.0** | Agent Cards, messages, tasks, task states, streaming, artifacts, remote interoperability |
| **MCP** | Tool/resource access behind an adapter or application agent |
| **Agent Plugins 1.0** | Portable package containing skills, MCP servers, and client extensions |
| **AAP** | App discovery, app projection, adapters, signed authority, workflow scheduling, logical agents, UI, and audit |

AAP defines three extension profiles for data A2A intentionally leaves implementation-specific:

- `app-binding/v1` — which concrete application instance an agent represents
- `authority-grant/v1` — what authority was granted, by whom, under which limits
- `workflow/v1` — how an A2A task participates in an AAP workflow DAG

See [`docs/A2A_INTEGRATION.md`](docs/A2A_INTEGRATION.md) and [`docs/spec/extensions`](docs/spec/extensions).

## Security invariant

All application actions flow through one path:

```text
caller agent
    │
    ▼
ActionService
    │ verifies signature, subject, audience, capability,
    │ expiry, invocation count, and parameter constraints
    ▼
AdapterManager
    │ validates input schema and invokes deterministic adapter
    ▼
application
    │
    ▼
signed audit event + verification result
```

The public A2A interface never exposes a raw `/execute` bypass. Incoming model messages do not automatically gain application authority. A grant is a signed, narrow authorization object rather than a peer name stored in memory. Its consumption count and state are also signed, preventing silent replay through database edits.

Read [`docs/SECURITY_MODEL.md`](docs/SECURITY_MODEL.md) before adding write-capable adapters.

## Quick start

### Windows PowerShell

```powershell
git clone https://github.com/RyanCraighead/aap.git
cd aap
powershell -ExecutionPolicy Bypass -File .\scripts\install-windows.ps1
.\.venv\Scripts\Activate.ps1
aap serve
```

Open `http://127.0.0.1:9700`.

The installer includes the optional Windows dependencies used for UI Automation and static PE inspection.

### Portable Python setup

Python 3.11 or newer is required.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
aap serve
```

To install all optional integration dependencies:

```bash
python -m pip install -e ".[all,dev]"
```

### Run without installing a console script

```bash
python -m aap_platform serve
```

## First demonstration

1. Open **Applications**.
2. Search for a harmless process such as Notepad.
3. Select **Forge** to inspect available integration surfaces.
4. Select **Attach** to project a logical agent using the safe process adapter.
5. Select **Inspect safely**. The dashboard issues a signed, one-use, two-minute grant and consumes it through the guarded action path.
6. Open **Agent swarm** and create a Virtual Swarm.
7. Run the generated workflow with a high-level goal.
8. Open **Audit ledger** and verify the hash chain.

The default model provider is `echo`, so the workflow remains deterministic and usable without a model server. Configure an OpenAI-compatible endpoint to use a real local or hosted model.

## Local model configuration

AAP can talk to any OpenAI-compatible `/v1/chat/completions` endpoint, including many local inference servers.

```powershell
$env:AAP_MODEL_PROVIDER = "openai_compatible"
$env:AAP_MODEL_BASE_URL = "http://127.0.0.1:11434/v1"
$env:AAP_MODEL_NAME = "qwen3"
$env:OPENAI_API_KEY = "local-placeholder"
aap serve
```

Environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `AAP_HOST` | `127.0.0.1` | HTTP bind address |
| `AAP_PORT` | `9700` | HTTP port |
| `AAP_DATA_DIR` | `.aap-data` | Identity, database, and persistent state |
| `AAP_PLUGIN_DIR` | `plugins` | Agent Plugin package directory |
| `AAP_ENABLE_A2A` | `true` | Mount official A2A routes when the SDK is present |
| `AAP_ALLOW_REMOTE` | `false` | Permit a non-loopback deployment |
| `AAP_A2A_BEARER_TOKEN` | unset | Required when remote mode is enabled; also declared in generated A2A Agent Cards |
| `AAP_PUBLIC_BASE_URL` | unset | External origin placed in Agent Cards |
| `AAP_MODEL_PROVIDER` | `echo` | `echo` or `openai_compatible` |
| `AAP_MODEL_BASE_URL` | `http://127.0.0.1:11434/v1` | OpenAI-compatible base URL |
| `AAP_MODEL_NAME` | `qwen3` | Model name sent to the endpoint |
| `AAP_MODEL_API_KEY_ENV` | `OPENAI_API_KEY` | Name of the environment variable containing the key |

## CLI

```text
aap serve                     Start the control plane
aap doctor                    Print dependency, identity, and configuration diagnostics
aap discover [query]          List running processes without attaching
aap forge <pid>               Analyze a selected process
aap overlay <pid>             Start the Windows companion bar prototype
```

Use `aap <command> --help` for complete options.

## Adapter Forge

The Forge follows an escalation ladder rather than immediately decompiling or injecting:

1. Official API, CLI, scripting interface, or extension system
2. Existing MCP, OpenAPI, COM, RPC, socket, or named-pipe surface
3. Native plugin API
4. Browser DOM/CDP or Windows UI Automation
5. Deterministic input automation with state verification
6. Static analysis for commands, schemas, exports, imports, or extension seams
7. Explicitly approved dynamic instrumentation

The current implementation performs bounded process/framework discovery, ranks safe surfaces, optionally examines PE imports/exports, and produces a **disabled candidate adapter**. It does not silently install generated hooks.

See [`docs/ADAPTER_FORGE.md`](docs/ADAPTER_FORGE.md).

## Agent Plugins

AAP consumes the portable Agent Plugins 1.0 core:

```text
my-integration/
├── plugin.json
├── skills/
│   └── operate-app/
│       └── SKILL.md
├── mcp.json
└── com.ryancraighead.aap/
    └── adapter.json
```

The reverse-domain extension describes application selectors, deterministic operations, risk levels, schemas, and verification rules. Unknown adapter operations fail closed.

An example package is included at [`plugins/example-notepad`](plugins/example-notepad).

## Virtual Swarm

A logical agent is separated from the physical model that serves its turn. Therefore a single local model can power several genuinely isolated roles:

```text
Planner → Application Analyst → Executor → Verifier
```

Each role receives a separate system prompt, conversation history, context ID, mailbox, tool scope, and model budget. The one loaded model is time-sliced through a per-profile semaphore. This is logical multi-agent execution with serialized inference, not one transcript pretending to be several people.

See [`docs/VIRTUAL_SWARM.md`](docs/VIRTUAL_SWARM.md).

## Repository layout

```text
src/aap_platform/
├── a2a_gateway.py        Official A2A server projection
├── adapters/             Adapter interface and safe built-ins
├── api.py                Local control API
├── app.py                FastAPI composition and security middleware
├── audit.py              Signed hash-chain ledger
├── db.py                 SQLite persistence
├── forge.py              Integration-surface analysis
├── grants.py             Signed capability authority
├── identity.py           Persistent Ed25519 host identity
├── model_pool.py         Physical model backends and scheduling
├── orchestrator.py       Workflow DAG and Virtual Swarm
├── overlay.py            External Windows companion bar
├── plugins.py            Agent Plugins + AAP extension loader
├── registry.py           Processes, app bindings, logical agents, actions
├── runtime.py            Isolated logical-agent turns and mailboxes
└── static/               Control-plane UI
```

Architecture details are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## API surface

The local management API is under `/api/v1`. Major resources include:

- `/processes`, `/forge/analyze`, `/bindings`, `/adapters`
- `/agents`, `/agents/{id}/chat`, `/virtual-swarms`
- `/models`
- `/workflows`, `/workflows/{id}/run`, `/runs/{id}`
- `/grants`, `/actions/execute`
- `/plugins`, `/plugins/scan`, `/plugins/{id}/skills/{name}`
- `/audit`, `/audit/verify`
- `/a2a/status`, `/a2a/cards`

FastAPI publishes interactive OpenAPI documentation at `/docs`.

## Development

```bash
python -m pip install -e ".[dev]"
ruff check .
pytest
```

CI runs syntax compilation, Ruff, and the test suite on Python 3.11 through 3.13.

## Current limitations

AAP is intentionally honest about what is not complete:

- The native companion bar is a prototype rather than a packaged Windows shell.
- Generated adapters are not yet compiled, signed, or installed automatically.
- UI Automation capabilities are generic and require application-specific selectors for reliability.
- The workflow engine persists state but does not yet resume an interrupted asynchronous run automatically.
- The A2A bridge exposes logical-agent conversations and task artifacts; complete remote capability-grant negotiation is specified but not yet negotiated end-to-end with an independent client.
- MCP package metadata is validated, but AAP does not yet supervise every declared MCP process.
- There is no production certificate, account, organization, or multi-user control plane.
- Remote mode uses an A2A-declared bearer-token boundary; the dashboard stores the supplied token only in `sessionStorage`. This is not a substitute for a hardened reverse proxy with TLS and identity-aware access.
- Dynamic instrumentation is design work only; the current runtime does not inject code into arbitrary processes.

See [`docs/ROADMAP.md`](docs/ROADMAP.md) for the implementation sequence.

## Responsible use

Attach only to software and systems you own or are authorized to test. Do not use AAP to bypass access controls, anti-cheat systems, DRM, security tools, protected processes, or software licensing. The project blocks a set of sensitive process categories by default, but that blocklist is defense in depth—not authorization.

## License

MIT. See [`LICENSE`](LICENSE).

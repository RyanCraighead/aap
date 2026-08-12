# Roadmap

AAP is organized around demonstrable vertical slices rather than a long list of disconnected agent features.

## Phase 0 — secure local foundation (implemented)

- [x] local-first FastAPI control plane
- [x] explicit process discovery and attachment
- [x] persistent Ed25519 identity
- [x] signed capability grants with signed consumption state
- [x] parameter constraints and use-count consumption
- [x] deterministic adapter interface
- [x] safe generic process adapter
- [x] optional Windows UI Automation adapter
- [x] SQLite persistence
- [x] signed hash-chain audit ledger
- [x] logical-agent runtime
- [x] physical model pool
- [x] workflow DAG engine
- [x] Virtual Swarm generator
- [x] Agent Plugins loader with AAP extension
- [x] Adapter Forge evidence/ranking pass
- [x] official A2A SDK gateway boundary
- [x] browser control plane
- [x] Windows companion-bar prototype
- [x] tests and CI

## Phase 1 — credible Notepad vertical slice

Goal: prove the complete authority and application-projection model in a familiar Windows app.

- [ ] signed Notepad adapter package
- [ ] reliable UIA read/write selectors
- [ ] exact text-diff approval view
- [ ] grant constraints for max text length and operation count
- [ ] independent post-write verification
- [ ] A2A caller requests a write
- [ ] task transitions to authorization-required
- [ ] user approves in companion bar
- [ ] task resumes and returns receipt
- [ ] update/staleness tests across supported Notepad versions

## Phase 2 — Agent Plugin runtime

- [ ] package signature format
- [ ] publisher trust store
- [ ] install/update/rollback UI
- [ ] MCP subprocess supervisor
- [ ] per-plugin data directory
- [ ] filesystem/network/resource declarations
- [ ] Windows job-object sandboxing
- [ ] skills injected only into matched logical agents
- [ ] plugin conformance command

## Phase 3 — Adapter Forge teach mode

- [ ] process/framework fingerprint database
- [ ] UIA event recorder
- [ ] filesystem before/after observer
- [ ] local IPC inventory
- [ ] official plugin/API discovery probes
- [ ] user-demonstrated operation capture
- [ ] correlation engine
- [ ] generated capability schema proposal
- [ ] generated verification proposal
- [ ] dry-run harness
- [ ] candidate review UI
- [ ] signed activation pipeline

## Phase 4 — production A2A authority extension

- [ ] publish stable extension URIs
- [ ] JSON Schemas and examples
- [ ] authenticated principal-to-agent mapping
- [ ] authorization-required task resumption
- [ ] remote grant presentation/verification
- [ ] nonce/replay ledger
- [ ] signed result receipts
- [ ] cross-host trust bootstrap
- [ ] A2A conformance suite
- [ ] streaming progress and cancellation

## Phase 5 — native Windows shell

- [ ] packaged WinUI 3 or equivalent shell
- [ ] foreground-window tracking
- [ ] non-activating companion bar
- [ ] DPI/multi-monitor correctness
- [ ] fullscreen behavior
- [ ] app-specific native embedding where supported
- [ ] approval cards with complete parameters
- [ ] swarm graph and task status
- [ ] hotkey and accessibility support
- [ ] signed installer and auto-update

## Phase 6 — resilient orchestration

- [ ] durable asynchronous run queue
- [ ] crash/restart resumption
- [ ] retries with idempotency keys
- [ ] per-node budgets
- [ ] distributed workers
- [ ] remote A2A agent routing
- [ ] scheduler resource awareness
- [ ] speculative parallel branches
- [ ] verifier-driven replanning
- [ ] provenance-linked artifact graph

## Phase 7 — advanced application integration

Only after the safer surfaces and policy controls are mature:

- [ ] signed in-process bridge SDK
- [ ] managed (.NET/Java) instrumentation adapters
- [ ] native symbol/signature resolver
- [ ] hook version/hash pinning
- [ ] crash isolation and automatic disable
- [ ] explicit privileged-integration consent
- [ ] protected-process and anti-cheat exclusion enforcement
- [ ] adapter laboratory with disposable VMs

## Phase 8 — ecosystem

- [ ] public signed adapter registry
- [ ] package quality/security scoring
- [ ] adapter compatibility matrix
- [ ] reproducible integration builds
- [ ] community review workflow
- [ ] organization policy packs
- [ ] enterprise identity and delegated administration
- [ ] telemetry that is opt-in, minimal, and privacy-preserving

## Success metrics

AAP is successful when it can demonstrate:

1. A user can safely project an agent onto an app they did not author.
2. A remote standard A2A agent can discover and task that projected agent.
3. The projected agent cannot exceed a signed, visible grant.
4. One local model can operate several isolated logical roles.
5. An application update invalidates an unsafe/stale adapter instead of silently proceeding.
6. Every material action can be traced from task to approval to adapter call to verification artifact.

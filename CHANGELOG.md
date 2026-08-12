# Changelog

## 0.3.0 — platform redesign

- Reframed AAP as the **Agentic Application Platform** instead of a competing wire protocol.
- Added A2A 1.0 gateway integration using the official Python SDK, extension declarations, dynamic per-agent route lifecycle, and bearer security declarations.
- Added persistent Ed25519 host identity, signed capability grants (including signed consumption state), constraint checking, and a hash-chained audit log.
- Added process discovery, explicit app binding, logical app-agent projection, and an adapter SDK.
- Added the Adapter Forge with framework and integration-surface probes.
- Added conforming Agent Plugins 1.0 loading with strict portable manifests, isolated component failure boundaries, Agent Skills validation/content pinning, MCP containment/TLS checks, and an AAP client extension namespace.
- Added model profiles, isolated logical-agent contexts, and a one-model/few-model Virtual Swarm runtime.
- Added workflow DAG validation and orchestration with agent, app-action, merge, and human-gate nodes.
- Added a functional local dashboard and a Windows companion-bar prototype.
- Replaced unauthenticated remote tool execution with grant-gated adapter actions, active caller/audience checks, CSRF enforcement, and a remote bearer boundary.
- Added tests, CI, security documentation, extension specifications, and Windows setup scripts.

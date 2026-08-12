# Security policy

AAP can control other applications. Treat every adapter, plugin, remote agent, model response, and discovered process as untrusted input.

## Supported status

The repository is an **alpha, local-first implementation**. It binds to `127.0.0.1` by default. Remote exposure is disabled unless `AAP_ALLOW_REMOTE=true` and should not be enabled without a reverse proxy that provides TLS and authentication.

## Hard security invariants

- No public endpoint directly invokes an adapter capability.
- App actions require a valid, unexpired, signed capability grant.
- Grants are bound to a subject agent, audience app agent, capability, constraints, invocation count, and expiry.
- Process attachment is user-selected and allowlisted; AAP never auto-attaches to every process.
- Protected/system/anti-cheat processes are out of scope by default.
- Plugin-relative paths are contained beneath the plugin root.
- Remote values are rendered as text in the dashboard, not interpolated as HTML.
- The audit chain detects deletion or modification of recorded events.

## Reporting

Use GitHub's private vulnerability reporting feature for vulnerabilities. Include reproduction steps, the affected commit, and whether the issue requires remote access, a malicious local process, a malicious plugin, or a malicious model output.

See `docs/SECURITY_MODEL.md` for the full threat model and current limitations.

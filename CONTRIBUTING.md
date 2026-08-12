# Contributing

AAP is intentionally split into small trust domains. Changes should preserve those boundaries:

1. **A2A is the external agent protocol.** Do not add another general chat/task wire format.
2. **MCP and adapter RPC are capability surfaces.** Never expose an adapter operation directly to an untrusted caller.
3. **Every side effect requires authority.** New write/destructive capabilities must declare a risk level and pass through `GrantService`.
4. **Application attachment is explicit.** Do not scan, inject into, or instrument every process automatically.
5. **Adapters fail closed.** Version/hash mismatches must disable the adapter rather than attempt a best guess.

## Development

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows
pip install -e ".[dev,windows,mcp]"
pytest
ruff check .
aap serve
```

Keep platform-specific imports lazy so the core test suite can run on Linux and macOS. Add tests for policy, persistence, and failure behavior before adding a new execution path.

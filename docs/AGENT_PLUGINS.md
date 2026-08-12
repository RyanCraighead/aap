# Agent Plugins integration

## Role in AAP

Agent Plugins is AAP's portable packaging layer. The Agent Plugins 1.0 portable core carries:

- Agent Skills at `skills/<skill-name>/SKILL.md`
- MCP server declarations at `mcp.json`

AAP adds application-projection behavior through the client-owned reverse-domain namespace and directory:

```text
com.ryancraighead.aap
```

The portable components remain usable by other Agent Plugins clients. The AAP extension is deliberately isolated from the portable manifest fields.

> Agent Plugins 1.0.0 is currently a Working Draft. AAP pins the canonical 1.0.0 schema identifiers and does not download schemas while loading packages.

## Package layout

```text
my-app-integration/
├── plugin.json
├── skills/
│   ├── inspect-project/
│   │   └── SKILL.md
│   └── export-artifact/
│       └── SKILL.md
├── mcp.json
└── com.ryancraighead.aap/
    ├── adapter.json
    ├── permissions.json        # planned
    ├── probes/                 # planned
    ├── verification/           # planned
    └── hooks/                  # planned; signed native components only
```

## `plugin.json`

The portable schema is closed. The plugin `name` is also its stable package identifier: lowercase alphanumeric characters, hyphens, and periods only, 1–64 characters, with no leading/trailing punctuation, `--`, or `..`.

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
  "name": "my-app-integration",
  "version": "1.0.0",
  "description": "Projects My App as an AAP agent.",
  "extensions": {
    "com.ryancraighead.aap": {
      "adapter": "com.ryancraighead.aap/adapter.json"
    }
  }
}
```

Unknown top-level fields are reported and ignored as required by Agent Plugins. Other portable-manifest schema failures reject the package before any component is discovered. A non-object `extensions` field is reported and ignored.

## Skills and progressive disclosure

AAP validates each immediate `skills/` child against the Agent Skills metadata rules:

- a contained regular `SKILL.md`
- YAML frontmatter
- a conforming `name` matching the parent directory
- a non-empty `description`
- correct optional metadata types

Invalid skills are skipped without disabling valid sibling skills or MCP servers. AAP stores only catalog metadata and a SHA-256 content pin during discovery. Activating a skill reads the file again, verifies the pin, and returns the instructions. A changed file must be rescanned before activation. This prevents a package from silently replacing already-reviewed instructions during a running session.

Skills teach a logical agent how to accomplish a higher-level goal. They never confer adapter authority. Actions still require the normal capability schema, signed grant, constraints, and audit path.

## MCP configuration

AAP supports the Agent Plugins 1.0 `stdio`, `streamable-http`, and legacy `sse` declarations. The loader enforces:

- exactly the canonical `mcp.json` top-level fields
- matching 1.0.0 schema identifiers
- closed transport variants
- a single bare or `./`-relative stdio command token
- contained `command` and `cwd` paths
- string-only `args` and `env`
- protected `PLUGIN_ROOT` and `PLUGIN_DATA`
- absolute HTTP(S) URLs without user information or fragments
- HTTPS for non-loopback endpoints
- valid, case-unique literal HTTP headers

An invalid `mcp.json` disables MCP for only that plugin. An invalid individual server is skipped while other servers, skills, and the AAP extension continue loading.

AAP currently validates and inventories MCP declarations. Automatic subprocess launch and remote connection are intentionally deferred until the host includes explicit start approval, environment sanitization, resource controls, process supervision, credential handling, redirect-origin protection, and lifecycle UI.

## AAP adapter extension

`adapter.json` maps an integration package to AAP domain types. The path must remain beneath the top-level `com.ryancraighead.aap/` directory. A malformed AAP extension disables only AAP projection; it does not invalidate an otherwise conforming portable plugin.

Supported safe manifest operations in this alpha are:

- `generic.inspect`
- `uia.snapshot`
- `uia.invoke`
- `uia.set_value`

Unknown operations remain visible in diagnostics but fail closed when invoked.

## Package and data containment

Package files must resolve beneath the plugin root after symlink, junction, and reparse-point resolution. AAP assigns writable plugin state to:

```text
<AAP_DATA_DIR>/plugin-data/<plugin-name>/
```

`PLUGIN_ROOT` and `PLUGIN_DATA` expansion is allowed only where Agent Plugins defines it (`args`, `env` values, and `cwd`). It is never applied to commands, URLs, or HTTP headers.

Containment is not subprocess sandboxing. Any future MCP launcher must add operating-system isolation and explicit user policy on top.

## Trust levels

The next package-security increment will distinguish:

- local unsigned development package
- user-reviewed package
- signed publisher package
- verified registry package
- revoked package

Trust level is separate from capability risk. A signed package can still request a destructive capability, and a read-only local development adapter can remain low risk.

## Updates

An update can change executable code, instructions, and capability meaning. The update design is:

1. verify package identity and publisher signature
2. compare skills, MCP declarations, adapters, and permissions
3. display material changes
4. install side-by-side
5. run conformance and adapter tests
6. activate the new version
7. preserve rollback state

Existing grants must not silently transfer when capability semantics or the executable identity of an adapter changes.

## Example

See [`../plugins/example-notepad`](../plugins/example-notepad) for a conforming portable package with a read-only AAP projection.

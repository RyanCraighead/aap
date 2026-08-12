# Adapter Forge

## Objective

The Adapter Forge converts an explicitly selected application into a reviewed, deterministic AAP adapter by finding the safest reliable integration surface.

It does **not** begin from the assumption that decompilation or process injection is necessary. Reverse engineering is one tool in an escalation ladder.

## Escalation ladder

The Forge ranks candidate methods in this order unless evidence changes the ranking:

1. **Official API** — documented SDK, scripting interface, CLI, automation API, or file format.
2. **MCP or local service** — existing MCP server, OpenAPI endpoint, COM object, RPC, named pipe, or local socket.
3. **Native plugin** — supported extension mechanism loaded by the application.
4. **UI automation** — Windows UI Automation, accessibility tree, browser DOM, or CDP.
5. **Input automation** — deterministic input only when the resulting state can be verified.
6. **Static analysis** — identify commands, exports, imports, schemas, plugins, and hidden automation seams.
7. **Dynamic instrumentation** — approved, version-pinned hooks when no safer surface exists.

The score is a decision aid, not an automatic authorization.

## Current implementation

`AdapterForge.analyze()` gathers:

- process name, path, command line, status, platform, and user
- executable suffix and directory structure
- framework markers in path/module names
- Electron, Chromium, .NET, Java, Qt, Unity, Unreal, Python, and other hints
- likely plugin/extension directories
- optional Windows UI Automation applicability
- optional bounded PE import/export metadata when `pefile` is installed

It returns:

- evidence signals
- ranked integration surfaces
- warnings
- a disabled candidate `AdapterManifest`

The candidate exposes only the universally safe `process.inspect` capability until a reviewed capability is added.

## Planned Forge pipeline

```text
Select process
    │
    ▼
Fingerprint executable and runtime
    │
    ▼
Discover documented/declared surfaces
    │
    ▼
Observe a user-demonstrated operation
    │
    ▼
Correlate UI, IPC, files, exports, and state changes
    │
    ▼
Propose typed capability + verification rule
    │
    ▼
Dry-run / read-only validation
    │
    ▼
User review, version pinning, signing
    │
    ▼
Install adapter package
```

## Teach mode design

Teach mode should record a narrow observation window while a user performs one operation. It should correlate:

- foreground-window and UIA events
- menu/command identifiers
- filesystem changes
- process/module changes
- network or local IPC metadata where authorized
- application logs
- plugin callback activity
- before/after state snapshots

The output is a hypothesis, not executable code.

Example hypothesis:

```json
{
  "capability": "document.export",
  "invocation": {
    "method": "windows_uia",
    "selector": {
      "automation_id": "ExportButton"
    }
  },
  "parameters": {
    "output_path": "observed file dialog value"
  },
  "verification": {
    "kind": "file_exists",
    "path_parameter": "output_path"
  },
  "confidence": 0.86
}
```

The user can reject, edit, or promote it into an adapter test.

## Adapter manifest

An adapter manifest pins behavior to a target and describes typed capabilities:

```json
{
  "schema_version": "aap.adapter/1.0",
  "id": "com.example.notepad",
  "name": "Notepad Adapter",
  "version": "1.0.0",
  "target": {
    "executable_names": ["notepad.exe"],
    "publishers": ["Microsoft Corporation"],
    "executable_hashes": []
  },
  "methods": ["windows_uia"],
  "capabilities": [
    {
      "id": "notepad.read_text",
      "name": "Read document text",
      "description": "Read text from the main editable control.",
      "input_schema": {"type": "object", "additionalProperties": false},
      "risk": "read",
      "requires_grant": true,
      "operation": "uia.snapshot",
      "verification": {"kind": "none", "config": {}}
    }
  ],
  "enabled": false
}
```

## Version and identity pinning

A reliable adapter must not assume that an internal function or UI selector survives every update.

Recommended matching fields:

- exact executable name
- publisher certificate identity
- product version range
- architecture
- executable/module hashes for instrumentation
- framework/runtime version
- plugin API version
- required privilege/integrity level

If the current application falls outside the tested target, AAP should mark the binding stale and require revalidation.

## Capability design rules

A capability should be:

- semantically meaningful (`document.export`) rather than mechanical (`click_x_330_y_90`)
- typed with a JSON Schema
- bounded in scope
- assigned a risk level
- paired with preconditions
- paired with independent verification where possible
- idempotent or supplied an idempotency key if retried
- explicit about irreversible effects

Bad:

```text
run_script(code: string)
```

Better:

```text
render_scene(scene_id, output_path, resolution, frame_range)
```

## Static analysis policy

Static inspection should prioritize metadata and extension seams:

- imports and exports
- embedded command names
- plugin registration tables
- scripting runtimes
- COM interfaces
- IPC endpoint strings
- file schemas
- menu/resource identifiers
- debug/public symbols

It should not automatically transform arbitrary decompiled functions into exposed capabilities. Decompilation output is evidence for an adapter developer.

## Dynamic instrumentation policy

Instrumentation is the final tier. A hook package must specify:

- target module and version/hash
- symbol/signature resolution strategy
- calling convention and data schema
- thread/reentrancy constraints
- expected side effects
- detach behavior
- crash-recovery strategy
- verification tests
- explicit user authorization

Raw offsets should never be reused after a binary update without revalidation.

## Generated adapter lifecycle

States should evolve as:

```text
candidate → reviewed → test-only → signed → enabled → stale → revalidated
```

The alpha currently produces `candidate` output with `enabled: false`.

## Testing an adapter

A production adapter package should contain:

- manifest validation tests
- target recognition fixtures
- input-schema tests
- dry-run tests
- success verification tests
- failure-mode tests
- update/staleness tests
- cleanup/detach tests
- concurrency tests
- permission/grant tests

## Ethical boundary

The Forge is for applications the user owns or is authorized to integrate. It is not intended to bypass licensing, access controls, DRM, anti-cheat, endpoint security, or protected-process policy.

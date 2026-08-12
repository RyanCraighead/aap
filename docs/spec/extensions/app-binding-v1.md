# AAP A2A extension: app binding v1

Provisional URI:

```text
https://ryancraighead.com/aap/extensions/app-binding/v1
```

## Purpose

Describes the concrete application projection represented by an A2A agent.

## Payload

```json
{
  "bindingId": "binding_...",
  "hostIdentity": "ed25519:sha256:...",
  "application": {
    "name": "notepad.exe",
    "product": "Windows Notepad",
    "version": "11.2405.13.0",
    "publisher": "Microsoft Corporation"
  },
  "adapter": {
    "id": "com.example.notepad",
    "version": "1.0.0",
    "methods": ["windows_uia"]
  },
  "targetFingerprint": "sha256:...",
  "status": "attached",
  "projectedAt": "2026-08-12T00:00:00Z"
}
```

## Privacy

A public Agent Card should avoid exposing PID, username, local filesystem path, machine name, or full executable hash unless the deployment explicitly requires it. Extended authenticated cards may disclose more detail.

## Semantics

- `bindingId` is unique within the AAP host.
- `hostIdentity` identifies the projecting host.
- `targetFingerprint` is adapter-policy-defined and may be privacy-preserving.
- `status` can be `attached`, `stale`, `detached`, or `blocked`.
- Presence of a capability does not imply the caller is authorized to use it.

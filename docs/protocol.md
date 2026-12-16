# AAP 2.0 HTTP reference

The [Pydantic models](../app/agent_protocol.py) define the request and response fields. A running server also exposes OpenAPI at `/openapi.json` and an interactive client at `/docs`. Send JSON bodies with `Content-Type: application/json`.

## From discovery to a decision

1. Read `GET /.well-known/agent.json` to find the agent ID, base URL, capabilities, parameter schemas and review flags.
2. Register the other app with `POST /agent/peers/register` and a body such as `{"base_url":"http://127.0.0.1:8001"}`. The initiating runtime calls the other agent's `/agent/introduce` route. Both store a peer and start with manual review.
3. A registered peer sends an action to `POST /agent/request`. Supply the ID used during introduction. The receiving runtime uses the name it recorded during the handshake.

```json
{
  "from_agent_id": "notes",
  "from_name": "Notes",
  "tool": "hello",
  "parameters": {"name": "Ada"},
  "reason": "Check the connection"
}
```

The server generates a request ID if one is omitted. A pending response includes that ID and a `pending` status. Review `GET /agent/requests/pending` and send the returned ID to `POST /agent/approve`.

```json
{"request_id": "replace-with-returned-id", "approved": true}
```

| Status | Meaning |
| --- | --- |
| `pending` | Waiting for the receiving operator to decide. The tool has not run. |
| `approved` | The tool ran successfully. The response includes its result. |
| `denied` | The request was declined, was invalid or failed during execution. Check the message. |
| `expired` | No matching pending request remains. Decisions consume requests once. |

The approval response goes to the operator making the decision. The runtime does not push a later decision back to the original caller. A successful HTTP response alone does not establish that a tool ran.

## Routes

| Method | Path | Use |
| --- | --- | --- |
| GET | `/.well-known/agent.json` | Discover the agent and its capabilities |
| GET | `/agent/status` | Read runtime counts, uptime and optional feature flags |
| POST | `/agent/execute` | Call a tool using `tool` and `parameters`. A supplied `sender` invokes peer policy. |
| POST | `/agent/chat` | Send a `message` and optionally continue a `conversation_id` |
| GET | `/agent/peers` | List local connections and permission levels |
| POST | `/agent/peers/register` | Start a handshake using a peer's `base_url` |
| POST | `/agent/peers/unregister` | Remove a local peer by `agent_id` query parameter and discard its pending requests |
| POST | `/agent/introduce` | Receive an introduction with identity and callback URL |
| POST | `/agent/introduce-peers` | Introduce two apps using `peer_a_url` and `peer_b_url` query parameters |
| POST | `/agent/request` | Submit a peer action |
| GET | `/agent/requests/pending` | Inspect waiting actions and parameters |
| POST | `/agent/approve` | Consume a pending request with a decision |
| POST | `/agent/permissions` | Set `peer_agent_id`, `level` and optionally `allowed_tools` |
| GET, POST | `/agent/memory` | List live entries or send a batch with `sender` and `entries` |
| GET | `/agent/discover` | Read received UDP announcements |
| POST | `/agent/discover/broadcast` | Announce the runtime when discovery is enabled |
| GET | `/sidecar/status` | Inspect the active target and counts |
| GET | `/sidecar/config` | Read the full local configuration and path |
| POST | `/sidecar/reload` | Read the configuration from disk again |
| POST | `/sidecar/inspect` | Preview a project with `{}` or `{"root":"./project"}`. Set `write_config` to true to create a config. |

## Trust model

`ask_always` queues peer requests, `tools_only` allows named tools and `auto_approve` allows ordinary tools. A capability's mandatory review flag takes precedence. Peer relationships (`peer`, `child`, `orchestrator`) describe topology. They grant no additional privileges.

This local reference implementation trusts the operator. Connections and sender IDs are unauthenticated. Direct administrative endpoints such as config writing and approval are available to any client that can reach the server. Keep the server on loopback.

# Agentic App Protocol (AAP)

[![Checks](https://github.com/RyanCraighead/aap/actions/workflows/checks.yml/badge.svg)](https://github.com/RyanCraighead/aap/actions/workflows/checks.yml)

**AAP lets one app ask another to complete a task. You choose what happens automatically and what needs your approval.**

Imagine you write “Call Sam on Friday” in your meeting notes. If your notes app and task manager both support AAP, the notes app could ask the task manager to add a reminder. You could approve or decline the reminder without retyping it.

Each app shares a list of things it can do, so other apps and AI assistants know what they can ask for.

**Try it yourself.** In the local demo, you can connect two copies of AAP, send a request from one to the other, and approve or deny it in your browser. No AI account is needed.

![AAP tool explorer showing the live JSON response from get_app_info](docs/console.png)

## How AAP works

This repository is the Python and FastAPI reference implementation of **AAP 2.0**. Each app publishes a JSON manifest at `/.well-known/agent.json`. It lists the app’s tools, the inputs each tool accepts and whether it requires approval.

A connected app requests a tool by name and supplies the inputs. The receiving app checks its permission rules before running the tool. If the request needs review, you can see who sent it and check the exact inputs before deciding.

The browser console uses the same HTTP API as connected apps. FastAPI serves the interface directly, so you can run tools and review requests without a separate frontend build.

## Run locally

Use Python 3.11 or newer. From the repository root, create a virtual environment with `python -m venv .venv`. Activate it with `.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` on macOS and Linux.

```sh
python -m pip install -r requirements.txt
python -m uvicorn app.app:app --host 127.0.0.1 --port 8000
```

Open the [console](http://127.0.0.1:8000), [capability manifest](http://127.0.0.1:8000/.well-known/agent.json) or [interactive API docs](http://127.0.0.1:8000/docs).

### Try it in a minute

1. **Run a tool.** Choose `hello`, enter `Ada` and click **Run tool**. The response contains `Hello, Ada!`.
2. **Inspect the repo.** Run `inspect_target_repo` with the root blank. The inspector detects frameworks and scripts, then proposes a configuration without writing files.
3. **Review an action.** Select `reload_sidecar` and click **Request approval**. Open **Approvals** to see the caller and parameters. Deny it to discard the request, or approve it to refresh the configuration.

The same greeting works from a Python client.

```python
import requests

response = requests.post(
    "http://127.0.0.1:8000/agent/execute",
    json={"tool": "hello", "parameters": {"name": "Ada"}},
    timeout=5,
)
response.raise_for_status()
print(response.json()["result"])  # {'message': 'Hello, Ada!'}
```

## Connect two apps

Keep the first server running. In a second terminal, activate the same environment and run `python -m uvicorn app.app:app --host 127.0.0.1 --port 8001`.

1. In [Peers on port 8000](http://127.0.0.1:8000/#peers), connect to `http://127.0.0.1:8001`. The handshake exchanges agent IDs, callback URLs and capabilities.
2. On port 8000, select `request_peer_action`. Enter `AAP Console` as the peer, `hello` as the tool and `{"name":"Ada"}` as the parameters.
3. Approve the outgoing request on port 8000. Then open [Approvals on port 8001](http://127.0.0.1:8001/#approvals) and approve the incoming action to see the result.

Peers start with **Always ask**. In **Peers**, choose **Selected tools** to allow only specific calls, or **Auto-approve** for ordinary tools. A tool marked `requires_approval` still needs manual review. Denied and completed requests leave the queue.

## Wrap an existing app

An AAP sidecar maps a tool name and parameter schema to a CLI command, HTTP operation or file read. The wrapped application keeps its own code and entry point.

To try the [example configuration](examples/aap.sidecar.example.json), set `AAP_SIDECAR_CONFIG` in the server terminal before starting AAP. Use the file in place so its relative target root resolves to this repository.

```powershell
$env:AAP_SIDECAR_CONFIG = "examples/aap.sidecar.example.json"
python -m uvicorn app.app:app --host 127.0.0.1 --port 8000
```

```sh
AAP_SIDECAR_CONFIG=examples/aap.sidecar.example.json python -m uvicorn app.app:app --host 127.0.0.1 --port 8000
```

Run `read_repo_file` with `README.md` and approve it. The example also exposes `run_tests` (requires development dependencies) and `call_http_endpoint` (try `GET` and `/agent/status`).

For another project, set `AAP_TARGET_ROOT` to its directory and unset `AAP_SIDECAR_CONFIG`. Review the inspector's suggested commands and HTTP base URL before enabling them. The inspector samples up to 400 files. It recognizes common package files, web frameworks and OpenAPI descriptions. Its suggestions are starting points and may need edits.

AAP looks for `aap.sidecar.json`, `aap.integration.json` or `.aap/sidecar.json` in that order. `target.root` is relative to the configuration file. The config writer only creates new files at those locations and never replaces an existing one.

## Implementation

The [HTTP reference](docs/protocol.md) covers the handshake, request lifecycle, decision statuses and endpoint list.

| Component | Responsibility |
| --- | --- |
| [FastAPI routes](app/app.py) | Serve the console, manifest, approval queue and sidecar administration endpoints |
| [Protocol models](app/agent_protocol.py) | Define the Pydantic schemas exchanged between agents |
| [Agent](app/agent.py) | Handle peer introductions, action policies, shared memory with expiry and optional chat |
| [Tool registry](app/agent_tools.py) | Register Python functions with `@tool` and combine them with sidecar capabilities |
| [Sidecar](app/sidecar.py) | Inspect projects, load configuration and execute CLI, HTTP and filesystem operations |
| [Console](static/) | Render the manifest as an interactive tool explorer using HTML, CSS and JavaScript |

<details>
<summary>Explore the protocol and add a Python tool</summary>

### How apps coordinate

- **Discovery and introductions.** With discovery enabled, apps announce themselves over UDP. Choose an app in **Discovery** to connect. An orchestrator can also introduce two apps through `/agent/introduce-peers`. An app that records another as its `orchestrator` appears as a `child` to that app. These roles describe the connection. Each app still controls its own permissions.
- **Shared memory.** Connected apps can share a value through `/agent/memory`, such as the name of the current project. They can set an expiry time in seconds. Sharing a value does not run a tool.
- **Chat.** When a model is configured, you can describe a task in your own words. The agent can use shared context to choose a tool. Tool calls from chat follow the same approval rules as direct calls.

### Add a tool

Add this function to [`app/agent_tools.py`](app/agent_tools.py) and restart the server. The `@tool` decorator registers it with the agent, and the browser builds the input form from the manifest.

```python
@tool(
    name="count_words",
    description="Count the words in a note.",
    parameters={
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    },
    examples=["How many words are in this note?"],
)
def count_words(text):
    return {"words": len(text.split())}
```

Choose `count_words` in **Tools** and enter `Call Sam on Friday`. The result is `{"words": 4}`. The corresponding entry in the JSON manifest includes these fields.

```json
{
  "name": "count_words",
  "description": "Count the words in a note.",
  "parameters": {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"]
  },
  "examples": ["How many words are in this note?"],
  "requires_approval": false
}
```

To customize the native agent’s identity, set `AAP_APP_NAME`, `AAP_APP_DESC` and `AAP_APP_ICON` in the server environment. The defaults and tags live in [`app/runtime.py`](app/runtime.py).

</details>

### Optional settings

| Environment variable | Purpose |
| --- | --- |
| `AAP_APP_NAME`, `AAP_AGENT_ID` | Set a display name and a stable ID. Use a different ID for each running agent. |
| `AAP_DISCOVERY=1` | Enable UDP listening and the manual broadcast button. The default discovery port is 9700. |
| `LLM_PROVIDER`, `LLM_MODEL` | Set the provider to `openai` or `cerebras` and choose a chat model available to your account. |
| `LLM_API_KEY` | Supply a key for the selected provider, or use its matching `OPENAI_API_KEY` or `CEREBRAS_API_KEY`. |

Chat sends conversation context, peer information, shared memory and tool results to the configured provider. Keep keys in the server environment.

### Trust and persistence

This is a **single-process, local development server**. Keep it on loopback and use only trusted peers and configurations. The API has no authentication. Peer IDs are self-reported, and anyone with API access can approve requests, change permissions and use administrative endpoints. CLI adapters run with the server user's privileges. Review configurations before loading them.

Peer registrations, policies, approvals, chat history and memory live in process and reset on restart. Sidecar files persist on disk.

## Development

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
```

The [test suite](tests/) exercises the API, permission rules, peer handshakes, memory expiry, repository inspection and adapter behavior. External chat and HTTP calls are mocked. [GitHub Actions](.github/workflows/checks.yml) runs the suite on Python 3.11 and 3.13 and checks the console JavaScript with Node.js.

## License

MIT

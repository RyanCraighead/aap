# Virtual Swarm

## Concept

A **logical agent** is not the same thing as a loaded model.

A logical agent owns:

- identity
- role
- system prompt
- private conversation context
- mailbox
- application binding
- capability visibility
- policy scope
- model-profile route
- task history

A physical model backend owns:

- model weights or remote endpoint
- inference concurrency
- token limits
- timeout
- credentials

Several logical agents can therefore time-slice one local model while remaining separate agents from the workflow's perspective.

## Why this is not role-play in one transcript

The following is not sufficient:

```text
Planner: ...
Executor: ...
Critic: ...
```

That approach shares all context and makes role boundaries cosmetic.

AAP instead persists conversations by:

```text
(agent_id, context_id)
```

A role sees another role's result only when the workflow passes that result as a dependency artifact or explicit message.

## Default four-role swarm

The generated Virtual Swarm contains:

1. **Planner** — decomposes the goal into bounded, testable work.
2. **Application Analyst** — maps the plan onto the selected application's observable state and capabilities.
3. **Executor** — proposes exact typed operations and expected effects.
4. **Verifier** — challenges assumptions, checks evidence, and produces a final assessment.

The default workflow is sequential so one local model can serve it predictably:

```text
Planner → Analyst → Executor → Verifier
```

## Shared model scheduling

Each `ModelProfile` owns an asynchronous semaphore. A concurrency of one gives serialized inference:

```text
planner turn
    ↓
analyst turn
    ↓
executor turn
    ↓
verifier turn
```

Tool work, file processing, rendering, and remote A2A tasks can continue while the local model is idle or serving another role.

Increasing profile concurrency allows parallel ready nodes when the backend can safely serve them.

## Context construction

An agent turn receives:

- its immutable system prompt
- a description of its app binding and visible capabilities
- private recent conversation history
- the new task/dependency content
- metadata describing workflow and node identity

The runtime does not concatenate every other agent's private history.

## Proposed actions

The executor may emit a fenced proposal:

````text
```aap-actions
[
  {
    "binding_id": "binding_...",
    "capability_id": "document.export",
    "parameters": {"output_path": "E:/Exports/model.glb"},
    "reason": "Produce the reviewed deliverable"
  }
]
```
````

The runtime parses this as data and removes it from ordinary display text. It does not execute it.

A later stage must:

1. resolve the binding and capability
2. validate parameters
3. display consequences
4. issue a signed grant
5. call the guarded action service
6. verify the result

## Multiple physical models

Different roles can use different profiles:

| Role | Suggested route |
|---|---|
| Router/summarizer | small fast local model |
| Planner | strong reasoning model |
| Application analyst | model with app-specific skill context |
| Executor | reliable structured-output model |
| Verifier | isolated strong model or remote A2A reviewer |

The workflow remains unchanged if a logical role moves from a local model to a remote provider.

## Model backends

### Echo

The echo backend makes development and tests deterministic. It returns a role-labelled response without network access.

### OpenAI-compatible

The backend posts messages to:

```text
{base_url}/chat/completions
```

This works with local servers that expose the OpenAI-compatible API shape. Keys are read from the environment named by the model profile, never persisted in the profile object.

## Budgets (planned)

Each role and workflow node should support:

- max input tokens
- max output tokens
- max turns
- wall-clock timeout
- model-cost budget
- GPU/CPU allocation
- retry limit
- tool/action budget

Budgets should be inherited downward and never expanded by a child agent.

## Mailboxes (planned expansion)

The current runtime has isolated persisted contexts. A full mailbox layer should add:

- addressed agent messages
- delivery state
- correlation/task IDs
- artifact references
- priority
- expiry
- read receipts
- user-visible forwarding history

Local mailboxes can map directly to A2A messages at a remote boundary.

## Failure handling

The verifier should not automatically repair an execution failure with broader authority. A failed action produces evidence and returns to planning. Any new action needs a new or still-valid grant within the existing constraints.

## Example workflow input

```json
{
  "goal": "Inspect the current application and produce a safe plan to export its open project. Do not perform writes."
}
```

The final verifier output is the workflow's terminal artifact.

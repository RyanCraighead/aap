# AAP A2A extension: workflow v1

Provisional URI:

```text
https://ryancraighead.com/aap/extensions/workflow/v1
```

## Purpose

Correlates an A2A task with an AAP orchestration graph without exposing the orchestrator's private implementation.

## Payload

```json
{
  "workflowId": "workflow_...",
  "runId": "run_...",
  "nodeId": "verify-output",
  "parentTaskId": "a2a-parent-task",
  "dependsOnTaskIds": ["a2a-render-task"],
  "role": "verifier",
  "attempt": 1,
  "budget": {
    "maxSeconds": 120,
    "maxOutputTokens": 4096,
    "maxActionInvocations": 0
  },
  "artifactInputs": [
    {"taskId": "a2a-render-task", "artifactId": "render-output"}
  ]
}
```

## Semantics

- Workflow identity is scoped to the orchestrating host/domain.
- `dependsOnTaskIds` are correlation hints, not permission grants.
- Budgets are upper bounds. A worker may apply stricter limits.
- A child task cannot expand inherited authority or budget.
- Private workflow nodes need not be disclosed to a remote worker.

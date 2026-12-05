# Plan and track a PAC run

PAC dispatches tasks and tracks their outcome; it does not perform the work. Run these commands from the signed-in operator's shell on the host that starts the graph. Agree on the target agent, task, and evidence of completion before dispatch. For a first run, choose an existing, authorized agent that is available to take PAC work. Use the full URI from `mobe agent list --json`.

Save this format-2 example as `task.yaml`, substituting the actual agent URI for `agent:owner:host:reviewer` and a task the user has approved. The explicit `owner` borrows an existing agent; this graph does not create or reclaim that agent.

```yaml
version: 2
name: readiness-check
on_failure: terminate
nodes:
  - id: check
    owner: 'agent:owner:host:reviewer'
    task: 'Report whether you can receive this task. Do not change any files.'
    timeout: 10m
```

```text
mobe workflow plan task.yaml --json
mobe workflow run task.yaml --operation-key RUN_KEY
mobe workflow inspect GRAPH_ID --json
mobe workflow inspect GRAPH_ID --node check --json
```

1. `plan` validates the shape without dispatching. Review owners, dependencies, time limits and failure policy. A valid plan is not proof the worker can be reached or has the credentials needed for the task.
2. After user approval, dispatch with a unique `RUN_KEY` for this intended run and confirm the CLI prompt. For a deliberately non-interactive run after the same review and approval, `--yes --json` gives a JSON receipt. Keep the graph ID. If submission is ambiguous, inspect existing runs with `mobe workflow list --json`; retry only the same operation key and unchanged input, not with a fresh key.
3. Inspect the graph and its nodes until the outcome is known. Check the recorded node outcome and evidence; a queued or running node and an ordinary chat reply do not complete a PAC request. If a run is blocked, report the node and reason and keep the graph ID. Cancel only on request (`mobe workflow cancel GRAPH_ID`), then inspect the resulting state. Do not stop the borrowed agent as cleanup.

Use the installed `mobe workflow --help` for available operations. The managed worker's tools handle its own completion or failure; the public skill does not settle a request on the worker's behalf.

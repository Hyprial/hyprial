# PAC requests and dispatch

## Settle your node

A PAC notice includes a `summary`. Read the full dispatch using the [inbox instructions](../SKILL.md) before acting. Keep its exact `graphId`, `nodeId`, and `requestId`. Rework or a new request has its own ID. Use the current request and the worker's bound identity.

- On success call `workflow_complete` with those IDs and a `reasonRef` pointing to evidence, such as the verified artifact or commit. On failure call `workflow_fail` with the same IDs and a `reasonRef` identifying the failure evidence. The graph's declared failure policy then applies.
- Either tool accepts `outputText` for a short result or failure explanation stored with the request. If the result only exists inline, `output:<node-id>` can be the `reasonRef`. The inline result limit is 65,536 UTF-8 bytes.
- If the tool is unavailable and you already have a shell authorized for this worker and request, use the equivalent CLI in the worker's bound session. The CLI refuses an invalid or dead session claim with `PAC_PRINCIPAL_UNVERIFIED`.

```bash
mobe workflow complete <graph-id> <node-id> --request-id <current-request> --reason-ref <verified-evidence>
mobe workflow fail <graph-id> <node-id> --request-id <current-request> --reason-ref <failure-evidence>
```

Check that the result applies to the original request. An imported remote request may return `returnState: pending`, which records a durably queued result. Inspect the request until the origin accepts or rejects it. A stale or refused request is not a success, and a missing settlement capability is a blocker. Do not repeat the task or substitute a new request ID to make a stale result appear accepted.

Settle the inbox item separately using its `messageId` and the batch's expected action. A PAC dispatch with `expected=ack` uses `harness_ack` after handling. An ordinary Harness reply does not complete the node, and completing the node does not acknowledge the delivery.

## Dispatch when authorized

When the session's authorized CLI supports PAC submission, describe the work in a format 2 workflow and make the result checkpoint and evidence explicit. Declare dependencies and any approval as graph nodes. Plan the document before submitting it. Use a stable operation key for one dispatch and retain the returned graph ID.

```bash
mobe workflow plan task.yaml --json
mobe workflow run task.yaml --operation-key <stable-business-key> --yes --json
mobe workflow inspect <graph-id> --json
```

Observe the graph's node states and evidence on its origin. If a result is delayed, inspect the accepted graph instead of sending a duplicate task as chat. If the session lacks PAC submission capability, report the blocker. An ordinary send has no graph or worker-lifecycle semantics.

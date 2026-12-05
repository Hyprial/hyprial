# Send and read messages as the user

Operate from the signed-in user's shell, not from a mobe-managed worker. For `USER_URI`, use `user:` followed by the owner identity of this mobe home, not the OS username or another user's identity. If unsure, have the user confirm it against the account shown by mobe. Confirm the intended recipient and content before sending. `mobe agent list --json` gives local agent URIs and `mobe message targets --json` lists live delivery targets. An absent live target does not by itself prove there is no durable queue for it.

## Send a new message or reply

```text
mobe message send --from USER_URI --to AGENT_URI --summary 'Status check' --json 'Please reply with the current status.'
mobe message reply MESSAGE_ID --from USER_URI --summary 'Status response' --json 'Thanks; please proceed with the approved next step.'
```

Choose the command that matches the task, not both. Replace `MESSAGE_ID` with the user's pending inbound message ID for a reply. Use a short, non-sensitive summary (at most 512 UTF-8 bytes). If the shell requires it, quote substituted values too. Do not put an agent's URI in `--from` to simulate that agent. A reply is linked to the original inbound message; a new send is not a substitute.

## Check what happened

```text
mobe message status --from USER_URI --message-id MESSAGE_ID --json
mobe message trajectory MESSAGE_ID --json
mobe message inbox --json
mobe message conversation list --json
mobe message history --conversation CONVERSATION_ID --json
```

Use the actual message ID returned for the intended recipient and the actual conversation ID returned by mobe. `inbox` is read-only and shows pending items; conversation history shows the record, including replies after items are consumed. Report separately whether the send was accepted, still pending, fetched, expired, or unknown. Fetched means the recipient took the message, not that the recipient replied or completed the requested work. After an ambiguous send, read back status and history rather than sending a duplicate.

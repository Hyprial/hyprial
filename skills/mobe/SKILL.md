---
name: mobe
description: Help a person install, sign in to, configure, or operate mobe from their own agent harness. Use for mobe setup, model credentials, agent lifecycle, Lark integration, sending or tracing messages, PAC workflows, and daemon troubleshooting. Not for implementing mobe or settling deliveries inside a mobe-managed session.
---

# Operate mobe

This skill is for the person operating mobe and the harness helping them. It can be read before mobe is installed. Adding the skill does not install mobe, sign in, or grant access to a daemon or an agent's tools. If the current session is a mobe-managed agent receiving a delivery or a PAC request, use the instructions and tools that session actually provides instead. Do not claim another sender or worker identity.

## Start with the user's task

| Task | Open |
| --- | --- |
| Find or install mobe, initialize, sign in, join with an invite, or diagnose a host | [Setup and diagnostics](references/setup.md) |
| Configure model access, create an agent, or check, start or stop it | [Agents and models](references/agents.md) |
| Send as the signed-in user, read a conversation, or trace delivery | [Messages](references/messages.md) |
| Connect a Lark App, authorize it, bind an agent, or verify delivery | [Lark](references/lark.md) |
| Plan, dispatch, inspect, or cancel a PAC run | [PAC workflows](references/workflows.md) |

If `mobe` is already on `PATH`, start with `mobe version` and the relevant `mobe <command> --help`. Check which host/home the user intends to operate. Keep the existing install and account unless a change is requested. Commands in the references describe the current CLI; if installed help differs, use the actual supported interface or report the version mismatch. Do not fall back to editing state files, changing identity overrides, or adding unsupported flags.

Before changing state or contacting another person or service, make sure the user has authorized the specific action and target. Have the user complete browser authentication and approvals. Never request passwords, API keys, device codes, or invite tokens in chat or repeat them in a report. Scripts should use `--json` where supported and inspect both the exit code and the returned fields. Report the read-back result: saved is not validated, queued is not delivered, and running is not completed. If a prerequisite is missing or a result is unknown, say what you could not verify before continuing.

# E2E-016: source-mode routine through PAC

## Preconditions

Use `run-selfdrive-routine.py` with Taskwarrior installed. The runner owns an
isolated TASKDATA, TASKRC, home, daemon and authenticated passive coordinator.
The coordinator is explicitly created, and its official `a.<id>` URI is read
from the creation receipt. Its passive carrier registers the current channel
protocol, renews its lease while polling, and re-registers the same binding
after the planned daemon restart.

## Steps

Run `uv run python contract/e2e/run-selfdrive-routine.py`.
The runner dispatches one request, pauses its routine, and restarts the isolated
daemon. It completes the original request while paused, verifies the outcome,
resumes the routine, then cleans up.

## Assertions

Before registering a routine, the runner checks that the new agent has a
provisioned home and a Cell with the same harness URI. It sends a message from
the owner and reads its body through the registered session while the routine
list is still empty.

The last routine of a separate borrowed agent is removed while the source-mode
routine is registered. The remaining routine dispatches and settles its task.
Tagged task selection and untagged positive control; source-mode
routine registration; route:self dispatch to the explicit borrowed actor; an
ordinary DONE reply leaves the graph running; owner/session/current-request
completion records evidence under the original request ID and deadline after
restart; the paused routine records one outcome for the only graph;
routine registration and outcome ledger survive daemon restart; exact daemon
cleanup precedes PASS. Each PAC run is checked by its durable
`routine:<routine>:<task UUID>:<slot ms>` operation key, so the same admitted
slot cannot appear twice while a later slot may create another run. No model or
production task database is used.

The fixture uses a `dispatch` tag and asserts the exported tag set before
starting the daemon. This avoids Taskwarrior versions that parse `+route:self`
as description text and correctly send that unmatched task to default escalation.
Routine removal must confirm `removed: true` and preserve the borrowed actor.

The former reply-match completion, implicit report and repeated task execution
assertions are retired. `run-routine-template-pac-journal.py` separately exercises
the packaged PAC-journal source against a real managed workflow assignment, with
full URI ownership and an explicit completion flag.

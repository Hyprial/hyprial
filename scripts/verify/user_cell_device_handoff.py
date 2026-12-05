"""Exercise two already provisioned UC08 fixture peers over their private Zenoh link."""

from __future__ import annotations

import argparse
import json
import subprocess
import threading
import time
from contextlib import ExitStack
from queue import Queue

A = "d.11111111111141118111111111111111"
B = "d.22222222222242228222222222222222"


class Peer:
    def __init__(self, command):
        self.proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )
        self.lines = Queue()
        self.reader = threading.Thread(target=self._read)
        self.reader.start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def call(self, action, *, ok=True, **params):
        self.proc.stdin.write(json.dumps({"action": action, **params}) + "\n")
        self.proc.stdin.flush()
        line = self.lines.get(timeout=40)
        if line is None:
            raise RuntimeError(f"{action}: peer exited")
        reply = json.loads(line)
        if reply["ok"] != ok:
            raise RuntimeError(f"{action}: {reply.get('error', 'unexpected result')}")
        return reply.get("value", reply.get("error"))

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.reader.join(5)
        self.proc.stdout.close()


def scenario(old, new):
    first = old.call("identity")
    second = new.call("identity")
    events = [first["event"], second["event"]]
    document = old.call("bind", events=events)
    new.call("bind", events=events, replica=document)
    approvals = {A: old.call("approve"), B: new.call("approve")}
    selected = old.call("select", approvals=approvals)
    new.call("bind", events=events, replica=selected)
    deadline = time.monotonic() + 10
    while not new.call("connected"):
        if time.monotonic() >= deadline:
            raise TimeoutError("peers did not discover the receiving endpoint")
        time.sleep(0.1)
    lost = new.call("send", key="lost-reply", drop=True)
    assert not lost["result"]["accepted"] and old.call("count") == 1
    resumed = new.call("send", key="lost-reply")
    assert resumed["result"]["native_message_id"] == "posted-1" and resumed[
        "actions"
    ] == ["push", "receipt"]
    old.call("lose-native")
    pending = new.call("send", key="pending")
    assert not pending["result"]["accepted"] and old.call("count") == 2
    ready = new.call("offer")
    assert "original operation" in old.call("release", ok=False, ready=ready)
    assert not new.call("send", key="fenced")["result"]["accepted"]
    assert old.call("count") == 2 and new.call("count") == 0
    assert old.call("recover", key="pending")["accepted"]
    transfer = old.call("release", ready=ready)
    after = new.call("accept", transfer=transfer)
    assert json.loads(after)["params"]["user.delivery"]["device"] == B
    recovered = new.call("send", key="pending")
    assert (
        recovered["result"]["native_message_id"] == "posted-2"
        and recovered["actions"][-1] == "receipt"
    )
    last = new.call("send", key="after-switch")
    assert (
        last["result"]["accepted"] and new.call("count") == 1 and old.call("count") == 2
    )
    return {
        "hosts": [first["hostname"], second["hostname"]],
        "oldPushes": 2,
        "newPushes": 1,
        "recovered": ["posted-1", "posted-2"],
        "requests": last["actions"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--old-command",
        required=True,
        type=json.loads,
        help="JSON argv for the listening fixture",
    )
    parser.add_argument(
        "--new-command",
        required=True,
        type=json.loads,
        help="JSON argv for the connecting fixture",
    )
    parser.add_argument("--require-two-hosts", action="store_true")
    args = parser.parse_args()
    with ExitStack() as stack:
        old = Peer(args.old_command)
        stack.callback(old.close)
        new = Peer(args.new_command)
        stack.callback(new.close)
        result = scenario(old, new)
        if args.require_two_hosts and len(set(result["hosts"])) != 2:
            raise RuntimeError("the physical two-host check requires different hosts")
        old.call("close")
        new.call("close")
    print(json.dumps(result))


if __name__ == "__main__":
    main()

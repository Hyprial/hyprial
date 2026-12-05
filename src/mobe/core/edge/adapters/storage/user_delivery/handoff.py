"""Durable receiver admission fence and transferable operation receipts."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from mobe.core.runtime.ports.interface import HandoffError


def _wire(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


class HandoffJournal:
    def __init__(self, path: Path, authority: str, issuer: str, device: str):
        self.path = path
        with self._write() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS identity (slot INTEGER PRIMARY KEY, scope TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS receiver (slot INTEGER PRIMARY KEY, policy TEXT NOT NULL, successor TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS receipts (operation TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, reply TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS bootstrap_vote (slot INTEGER PRIMARY KEY, proposal TEXT NOT NULL)"
            )
            scope = _wire([authority, issuer, device])
            db.execute("INSERT OR IGNORE INTO identity VALUES (1, ?)", (scope,))
            if (
                db.execute("SELECT scope FROM identity WHERE slot=1").fetchone()[0]
                != scope
            ):
                raise HandoffError("receiver journal identity mismatch")

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def vote(self, proposal: str) -> None:
        with self._write() as db:
            db.execute(
                "INSERT OR IGNORE INTO bootstrap_vote VALUES (1, ?)", (proposal,)
            )
            if (
                db.execute(
                    "SELECT proposal FROM bootstrap_vote WHERE slot=1"
                ).fetchone()[0]
                != proposal
            ):
                raise HandoffError(
                    "device has already approved a different initial selection"
                )

    def initialize(self, policy: dict) -> None:
        with self._write() as db:
            current = db.execute(
                "SELECT policy, successor FROM receiver WHERE slot=1"
            ).fetchone()
            if current == (_wire(policy), None):
                return
            if current is not None or policy["epoch"] != 1:
                raise HandoffError("receiver already initialized or needs a handoff")
            db.execute("INSERT INTO receiver VALUES (1, ?, NULL)", (_wire(policy),))

    def admit(self, policy: dict, operation: str, fingerprint: str) -> bool:
        with self._write() as db:
            row = db.execute(
                "SELECT fingerprint FROM receipts WHERE operation=?", (operation,)
            ).fetchone()
            if row:
                if row[0] != fingerprint:
                    raise HandoffError("operation content conflict")
                return False
            current = db.execute(
                "SELECT policy, successor FROM receiver WHERE slot=1"
            ).fetchone()
            if current != (_wire(policy), None):
                raise HandoffError("device is not accepting new operations")
            db.execute(
                "INSERT INTO receipts VALUES (?, ?, NULL)", (operation, fingerprint)
            )
            return True

    def settle(self, operation: str, fingerprint: str, reply: dict) -> None:
        with self._write() as db:
            row = db.execute(
                "SELECT fingerprint, reply FROM receipts WHERE operation=?",
                (operation,),
            ).fetchone()
            encoded = _wire(reply)
            if row is None or row[0] != fingerprint or row[1] not in (None, encoded):
                raise HandoffError("receipt does not match the original operation")
            db.execute(
                "UPDATE receipts SET reply=? WHERE operation=?", (encoded, operation)
            )

    def receipt(self, operation: str, fingerprint: str) -> dict | None:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT fingerprint, reply FROM receipts WHERE operation=?",
                (operation,),
            ).fetchone()
        if row is None:
            raise HandoffError("unknown operation")
        if row[0] != fingerprint:
            raise HandoffError("operation content conflict")
        return json.loads(row[1]) if row[1] is not None else None

    def release(self, policy: dict, successor: dict) -> list[list[str]]:
        with self._write() as db:
            row = db.execute(
                "SELECT policy, successor FROM receiver WHERE slot=1"
            ).fetchone()
            if (
                row is None
                or row[0] != _wire(policy)
                or row[1] not in (None, _wire(successor))
            ):
                raise HandoffError("stale or conflicting handoff")
            db.execute(
                "UPDATE receiver SET successor=? WHERE slot=1", (_wire(successor),)
            )
            pending = db.execute(
                "SELECT 1 FROM receipts WHERE reply IS NULL LIMIT 1"
            ).fetchone()
            if pending is None:
                return [
                    list(r)
                    for r in db.execute(
                        "SELECT operation, fingerprint, reply FROM receipts ORDER BY operation"
                    )
                ]
        raise HandoffError("waiting for original operation receipts")

    def install(self, policy: dict, rows: list[list[str]]) -> None:
        with self._write() as db:
            current = db.execute(
                "SELECT policy, successor FROM receiver WHERE slot=1"
            ).fetchone()
            if current:
                if current == (_wire(policy), None):
                    return
                if (
                    current[1] is None
                    or json.loads(current[0])["epoch"] >= policy["epoch"]
                ):
                    raise HandoffError("stale or conflicting activation")
            for operation, fingerprint, reply in rows:
                existing = db.execute(
                    "SELECT fingerprint, reply FROM receipts WHERE operation=?",
                    (operation,),
                ).fetchone()
                if existing is not None and existing != (fingerprint, reply):
                    raise HandoffError("conflicting receipt in handoff")
                db.execute(
                    "INSERT OR IGNORE INTO receipts VALUES (?, ?, ?)",
                    (operation, fingerprint, reply),
                )
            db.execute(
                "INSERT OR REPLACE INTO receiver VALUES (1, ?, NULL)", (_wire(policy),)
            )


class OutboundAttempts:
    """Pin an outgoing operation to its first receiver before publishing it."""

    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS attempts (operation TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,"
                " destination TEXT NOT NULL, reply TEXT)"
            )

    def reserve(
        self, operation: str, fingerprint: str, destination: dict
    ) -> tuple[bool, dict, dict | None]:
        with closing(sqlite3.connect(self.path)) as db, db:
            inserted = db.execute(
                "INSERT OR IGNORE INTO attempts VALUES (?, ?, ?, NULL)",
                (operation, fingerprint, _wire(destination)),
            ).rowcount
            stored, original, reply = db.execute(
                "SELECT fingerprint, destination, reply FROM attempts WHERE operation=?",
                (operation,),
            ).fetchone()
            if fingerprint != stored:
                raise HandoffError("outgoing operation content conflict")
            return (
                bool(inserted),
                json.loads(original),
                json.loads(reply) if reply else None,
            )

    def settle(self, operation: str, fingerprint: str, reply: dict) -> dict:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "UPDATE attempts SET reply=? WHERE operation=? AND fingerprint=? AND reply IS NULL",
                (_wire(reply), operation, fingerprint),
            )
            result = db.execute(
                "SELECT reply FROM attempts WHERE operation=? AND fingerprint=?",
                (operation, fingerprint),
            ).fetchone()
            if result is None or result[0] is None:
                raise HandoffError("unknown outgoing operation")
            return json.loads(result[0])

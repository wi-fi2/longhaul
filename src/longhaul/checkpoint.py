"""SQLite storage for runs: one checkpoint row per graph step, plus the operation log.

Every write is its own transaction in WAL mode with synchronous=FULL, so a process killed with
SIGKILL at any instruction leaves the database at the last committed row. Use ":memory:" for runs
that need no durability.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    meta TEXT NOT NULL,
    status TEXT NOT NULL,
    interrupt TEXT,
    resume TEXT,
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS checkpoints (
    run_id TEXT NOT NULL,
    step INTEGER NOT NULL,
    node TEXT,
    next TEXT NOT NULL,
    state TEXT NOT NULL,
    visits TEXT NOT NULL,
    ts REAL NOT NULL,
    PRIMARY KEY (run_id, step)
);
CREATE TABLE IF NOT EXISTS ops (
    run_id TEXT NOT NULL,
    op_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    args TEXT NOT NULL,
    plan TEXT,
    status TEXT NOT NULL,
    result TEXT,
    attempts INTEGER NOT NULL DEFAULT 1,
    ts REAL NOT NULL,
    PRIMARY KEY (run_id, op_id)
);
"""


@dataclass
class Checkpoint:
    run_id: str
    step: int
    node: str | None
    next: str
    state: dict
    visits: dict[str, int]


@dataclass
class Op:
    op_id: str
    kind: str
    args: Any
    plan: Any
    status: str  # "intent" or "done"
    result: Any
    attempts: int


class Store:
    def __init__(self, path: str = ":memory:"):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        if self.path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # runs -------------------------------------------------------------------------------------
    def create_run(self, run_id: str, meta: dict, first: Checkpoint) -> None:
        """Create the run and its first checkpoint in one transaction: a run row always has a checkpoint to resume from."""
        now = time.time()
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            self.conn.execute("INSERT INTO runs VALUES (?, ?, 'running', NULL, NULL, ?, ?)", (run_id, json.dumps(meta), now, now))
            self.conn.execute(
                "INSERT INTO checkpoints VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, first.step, first.node, first.next, json.dumps(first.state), json.dumps(first.visits), now),
            )

    def run(self, run_id: str) -> dict:
        row = self.conn.execute("SELECT meta, status, interrupt, resume FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"no run {run_id!r} in {self.path}")
        meta, status, interrupt, resume = row
        return {"run_id": run_id, "meta": json.loads(meta), "status": status, "interrupt": _load(interrupt), "resume": _load(resume)}

    def runs(self) -> list[dict]:
        rows = self.conn.execute("SELECT run_id FROM runs ORDER BY created").fetchall()
        return [self.run(r[0]) for r in rows]

    def set_status(self, run_id: str, status: str, interrupt: Any = None) -> None:
        self.conn.execute(
            "UPDATE runs SET status = ?, interrupt = ?, resume = NULL, updated = ? WHERE run_id = ?",
            (status, _dump(interrupt), time.time(), run_id),
        )

    def set_resume(self, run_id: str, value: Any) -> None:
        """Store the answer to an interrupt durably, so a crash while acting on it does not lose it."""
        self.conn.execute(
            "UPDATE runs SET resume = ?, status = 'running', interrupt = NULL, updated = ? WHERE run_id = ?",
            (json.dumps({"value": value}), time.time(), run_id),
        )

    # checkpoints ------------------------------------------------------------------------------
    def save(self, cp: Checkpoint, status: str = "running") -> None:
        """Write the step's checkpoint and the run status in one transaction; consumes a stored resume answer."""
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            self.conn.execute(
                "INSERT INTO checkpoints VALUES (?, ?, ?, ?, ?, ?, ?)",
                (cp.run_id, cp.step, cp.node, cp.next, json.dumps(cp.state), json.dumps(cp.visits), time.time()),
            )
            self.conn.execute(
                "UPDATE runs SET status = ?, interrupt = NULL, resume = NULL, updated = ? WHERE run_id = ?",
                (status, time.time(), cp.run_id),
            )

    def latest(self, run_id: str) -> Checkpoint:
        row = self.conn.execute(
            "SELECT step, node, next, state, visits FROM checkpoints WHERE run_id = ? ORDER BY step DESC LIMIT 1", (run_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"run {run_id!r} has no checkpoint")
        step, node, nxt, state, visits = row
        return Checkpoint(run_id, step, node, nxt, json.loads(state), json.loads(visits))

    def history(self, run_id: str) -> list[Checkpoint]:
        rows = self.conn.execute("SELECT step, node, next, state, visits FROM checkpoints WHERE run_id = ? ORDER BY step", (run_id,))
        return [Checkpoint(run_id, s, n, x, json.loads(st), json.loads(v)) for s, n, x, st, v in rows]

    # operation log ----------------------------------------------------------------------------
    def op(self, run_id: str, op_id: str) -> Op | None:
        row = self.conn.execute(
            "SELECT kind, args, plan, status, result, attempts FROM ops WHERE run_id = ? AND op_id = ?", (run_id, op_id)
        ).fetchone()
        if row is None:
            return None
        kind, args, plan, status, result, attempts = row
        return Op(op_id, kind, json.loads(args), _load(plan), status, _load(result), attempts)

    def put_intent(self, run_id: str, op_id: str, kind: str, args: Any, plan: Any) -> None:
        self.conn.execute(
            "INSERT INTO ops VALUES (?, ?, ?, ?, ?, 'intent', NULL, 1, ?)",
            (run_id, op_id, kind, json.dumps(args), _dump(plan), time.time()),
        )

    def bump_attempt(self, run_id: str, op_id: str) -> None:
        self.conn.execute("UPDATE ops SET attempts = attempts + 1 WHERE run_id = ? AND op_id = ?", (run_id, op_id))

    def put_receipt(self, run_id: str, op_id: str, result: Any) -> None:
        self.conn.execute(
            "UPDATE ops SET status = 'done', result = ?, ts = ? WHERE run_id = ? AND op_id = ?",
            (json.dumps(result), time.time(), run_id, op_id),
        )

    def ops(self, run_id: str) -> list[Op]:
        rows = self.conn.execute("SELECT op_id FROM ops WHERE run_id = ? ORDER BY ts", (run_id,)).fetchall()
        return [op for (op_id,) in rows if (op := self.op(run_id, op_id))]


def _dump(value: Any) -> str | None:
    return None if value is None else json.dumps(value)


def _load(text: str | None) -> Any:
    return None if text is None else json.loads(text)

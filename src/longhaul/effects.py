"""Side-effect safety on resume: the operation log.

A crash can land between a tool's committed effect and the checkpoint that would record it. A
naive resume then runs the step again and the effect happens twice: a line appended twice, a
payment sent twice. The log closes that gap:

1. Before a tool with side effects runs, its intent (operation id, arguments, and the plan it will
   carry out) is committed. The operation id is the step number plus the tool, so a resumed run
   asks for the same id.
2. The tool applies the plan, passing an idempotency key derived from the operation id.
3. The receipt is committed.

On resume a receipt means the effect happened: the recorded result is returned and the tool is not
called. An intent without a receipt means the effect may or may not have happened, so the tool is
called again with the same plan and the same key.

**The contract a tool must meet:** applying the same plan twice with the same key has the effect
of applying it once. The file tools here meet it by compare-and-swap: the plan holds the file's
hash before and after, and applying finds the file already in its "after" state and does nothing.
They receive the key but do not check it (it is only written to the write log); compare-and-swap
alone makes the retry a no-op. An HTTP tool would meet the contract by sending the key as an
Idempotency-Key header to a server that honours it; none is included here.

Calls without side effects (the model, file reads) go through `memo`, which stores the result so
a resumed run reuses it instead of paying for it again.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .checkpoint import Store
from .crash import crashpoint


class EffectFailed(Exception):
    """An expected failure of a tool. Recorded in the receipt and shown to the agent."""


class OpLogConflict(Exception):
    """A resumed run asked for a recorded operation with different arguments."""


class OpLog:
    def __init__(self, store: Store, run_id: str, enabled: bool = True):
        self.store, self.run_id, self.enabled = store, run_id, enabled

    def key(self, op_id: str) -> str:
        return f"{self.run_id}:{op_id}"

    def _check(self, op_id: str, recorded: Any, args: Any) -> None:
        if recorded != args:
            raise OpLogConflict(f"operation {op_id} was recorded with other arguments: {recorded!r} != {args!r}")

    def memo(
        self, op_id: str, kind: str, args: Any, fn: Callable[[], Any], *, step: int, crash_point: str | None = None
    ) -> tuple[Any, bool]:
        """Run a call without side effects once; return (result, replayed).

        Crash points fire at the same moments with the log switched off, so the two modes can be compared.
        """
        if not self.enabled:
            result = fn()
            if crash_point:
                crashpoint(crash_point, step)
                crashpoint("after_receipt", step)
            return result, False
        op = self.store.op(self.run_id, op_id)
        if op and op.status == "done":
            self._check(op_id, op.args, args)
            return op.result, True
        result = fn()
        if crash_point:
            crashpoint(crash_point, step)
        if op is None:
            self.store.put_intent(self.run_id, op_id, kind, args, None)
        self.store.put_receipt(self.run_id, op_id, result)
        if crash_point:
            crashpoint("after_receipt", step)
        return result, False

    def effect(
        self, op_id: str, kind: str, args: Any, prepare: Callable[[], Any], apply: Callable[[Any, str], str], *, step: int
    ) -> tuple[dict, bool]:
        """Run a side effect at most once in effect; return ({"ok", "output"}, replayed).

        `prepare()` computes the plan from the current world and may raise EffectFailed (nothing is
        recorded then). `apply(plan, key)` must be idempotent under the key.
        """
        key = self.key(op_id)
        if not self.enabled:
            plan = prepare()
            crashpoint("after_intent", step)
            result = _attempt(apply, plan, key)
            crashpoint("after_effect", step)
            crashpoint("after_receipt", step)
            return result, False
        op = self.store.op(self.run_id, op_id)
        if op and op.status == "done":
            self._check(op_id, op.args, args)
            return op.result, True
        if op is None:
            plan = prepare()
            self.store.put_intent(self.run_id, op_id, kind, args, plan)
        else:
            self._check(op_id, op.args, args)
            plan = op.plan
            self.store.bump_attempt(self.run_id, op_id)
        crashpoint("after_intent", step)
        result = _attempt(apply, plan, key)
        crashpoint("after_effect", step)
        self.store.put_receipt(self.run_id, op_id, result)
        crashpoint("after_receipt", step)
        return result, False


def _attempt(apply: Callable[[Any, str], str], plan: Any, key: str) -> dict:
    try:
        return {"ok": True, "output": apply(plan, key)}
    except EffectFailed as exc:
        return {"ok": False, "output": str(exc)}

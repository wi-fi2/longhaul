"""A typed state graph with checkpoints after every step, step and cycle limits, and interrupts.

The semantics mirror LangGraph's on purpose, so the results carry over to a harness built on it:

- State is a dataclass. A node returns a partial update; it is type-checked and merged.
- After every node the whole state is checkpointed with the name of the next node, so a run
  resumes at the node boundary where it stopped.
- A node may call `ctx.interrupt(payload)`. The run is saved as interrupted; `resume(run_id, answer)`
  runs that node again from its start, and this time `interrupt()` returns the answer. Anything
  the node did before calling `interrupt()` therefore runs twice: put side effects after it, or
  route them through the operation log (effects.py).
- `max_steps` bounds the whole run and `max_visits` bounds how often any one node runs, so a
  cycle that never converges ends with a status rather than a hang.
"""

from __future__ import annotations

import dataclasses
import types
import typing
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from .checkpoint import Checkpoint, Store
from .crash import crashpoint
from .trace import NullTracer, Tracer

END = "__end__"
S = TypeVar("S")
_MISSING: Any = object()


class GraphError(Exception):
    pass


class GraphInterrupt(Exception):
    def __init__(self, payload: Any):
        super().__init__(f"interrupted: {payload!r}")
        self.payload = payload


@dataclass
class Context:
    """What a node knows about where it runs. `step` is the number its checkpoint will get."""

    run_id: str
    step: int
    node: str
    store: Store
    meta: dict
    tracer: Tracer | NullTracer
    _resume: Any = _MISSING

    def interrupt(self, payload: Any) -> Any:
        """Pause for a human; returns their answer when the run is resumed. One call per node run."""
        if self._resume is not _MISSING:
            value, self._resume = self._resume, _MISSING
            return value
        raise GraphInterrupt(payload)


@dataclass
class Result(Generic[S]):
    run_id: str
    status: str  # done | interrupted | step_limit | cycle_limit
    state: S
    step: int
    interrupt: Any = None


class Graph(Generic[S]):
    def __init__(self, state_type: type[S]):
        if not dataclasses.is_dataclass(state_type):
            raise TypeError("state must be a dataclass")
        self.state_type = state_type
        self.nodes: dict[str, Callable[[S, Context], dict | None]] = {}
        self.routers: dict[str, Callable[[S], str]] = {}
        self.targets: dict[str, set[str]] = {}
        self.entry: str | None = None

    def add_node(self, name: str, fn: Callable[[S, Context], dict | None]) -> Graph[S]:
        if name in self.nodes or name == END:
            raise GraphError(f"node {name!r} already exists or is reserved")
        self.nodes[name] = fn
        return self

    def add_edge(self, src: str, dst: str) -> Graph[S]:
        return self.add_conditional_edges(src, lambda _state: dst, {dst})

    def add_conditional_edges(self, src: str, router: Callable[[S], str], targets: set[str]) -> Graph[S]:
        if src in self.routers:
            raise GraphError(f"node {src!r} already has an outgoing edge")
        self.routers[src] = router
        self.targets[src] = set(targets)
        return self

    def set_entry(self, name: str) -> Graph[S]:
        self.entry = name
        return self

    def compile(
        self,
        store: Store | None = None,
        *,
        max_steps: int = 200,
        max_visits: int | None = None,
        tracer: Tracer | NullTracer | None = None,
    ) -> Runner[S]:
        if self.entry not in self.nodes:
            raise GraphError("entry node is not set or does not exist")
        for name in self.nodes:
            if name not in self.routers:
                raise GraphError(f"node {name!r} has no outgoing edge")
            unknown = self.targets[name] - set(self.nodes) - {END}
            if unknown:
                raise GraphError(f"node {name!r} routes to unknown nodes {sorted(unknown)}")
        return Runner(self, store or Store(), max_steps, max_visits, tracer or NullTracer())


class Runner(Generic[S]):
    def __init__(self, graph: Graph[S], store: Store, max_steps: int, max_visits: int | None, tracer: Tracer | NullTracer):
        self.graph, self.store, self.max_steps, self.max_visits, self.tracer = graph, store, max_steps, max_visits, tracer
        self.hints = typing.get_type_hints(graph.state_type)

    def start(self, state: S, run_id: str | None = None, meta: dict | None = None) -> Result[S]:
        run_id = run_id or uuid.uuid4().hex[:12]
        self.store.create_run(run_id, meta or {}, Checkpoint(run_id, 0, None, self.graph.entry, dataclasses.asdict(state), {}))
        return self._loop(run_id)

    def resume(self, run_id: str, answer: Any = _MISSING) -> Result[S]:
        """Continue a run from its last checkpoint; `answer` replies to a pending interrupt."""
        run = self.store.run(run_id)
        if answer is not _MISSING:
            if run["status"] != "interrupted":
                raise GraphError(f"run {run_id} is {run['status']}, not waiting for an answer")
            self.store.set_resume(run_id, answer)
        elif run["status"] == "interrupted":
            cp = self.store.latest(run_id)
            return Result(run_id, "interrupted", self.graph.state_type(**cp.state), cp.step, run["interrupt"])
        return self._loop(run_id)

    def _loop(self, run_id: str) -> Result[S]:
        run, cp = self.store.run(run_id), self.store.latest(run_id)
        state, step, nxt, visits = self.graph.state_type(**cp.state), cp.step, cp.next, dict(cp.visits)
        resume = run["resume"]["value"] if run["resume"] else _MISSING
        while nxt != END:
            for status, hit in (
                ("step_limit", step >= self.max_steps),
                ("cycle_limit", self.max_visits is not None and visits.get(nxt, 0) >= self.max_visits),
            ):
                if hit:
                    self.store.set_status(run_id, status)
                    return Result(run_id, status, state, step)
            ctx = Context(run_id, step + 1, nxt, self.store, run["meta"], self.tracer, resume)
            try:
                with self.tracer.span(f"node {nxt}", {"longhaul.step": step + 1, "longhaul.node": nxt}):
                    update = self.graph.nodes[nxt](state, ctx) or {}
            except GraphInterrupt as exc:
                self.store.set_status(run_id, "interrupted", exc.payload)
                return Result(run_id, "interrupted", state, step, exc.payload)
            resume = _MISSING
            state = self._merge(state, update)
            visits[nxt] = visits.get(nxt, 0) + 1
            step += 1
            node, nxt = nxt, self.graph.routers[nxt](state)
            if nxt not in self.graph.targets[node]:
                raise GraphError(f"node {node!r} routed to {nxt!r}, which is not one of its declared targets")
            self.store.save(
                Checkpoint(run_id, step, node, nxt, dataclasses.asdict(state), visits), status="done" if nxt == END else "running"
            )
            crashpoint("after_checkpoint", step)
        return Result(run_id, "done", state, step)

    def _merge(self, state: S, update: dict) -> S:
        for key, value in update.items():
            if key not in self.hints:
                raise GraphError(f"node returned unknown state key {key!r}")
            if not _type_ok(value, self.hints[key]):
                raise GraphError(f"state key {key!r} expects {self.hints[key]}, got {type(value).__name__}")
        return dataclasses.replace(state, **update)


def _type_ok(value: Any, hint: Any) -> bool:
    """A shallow runtime check of a value against a type hint (containers are not checked inside)."""
    if hint is Any:
        return True
    origin = typing.get_origin(hint)
    if origin in (typing.Union, types.UnionType):
        return any(_type_ok(value, arg) for arg in typing.get_args(hint))
    if hint is type(None):
        return value is None
    base = origin or hint
    if base is float:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if base is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, base) if isinstance(base, type) else True

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from longhaul import crash
from longhaul.checkpoint import Store
from longhaul.crash import SimulatedCrash
from longhaul.graph import END, Graph, GraphError


@dataclass
class S:
    n: int = 0
    log: list = field(default_factory=list)
    note: str | None = None


def counter(limit: int = 3) -> Graph[S]:
    g = Graph(S)
    g.add_node("inc", lambda s, ctx: {"n": s.n + 1, "log": [*s.log, ctx.step]})
    g.add_conditional_edges("inc", lambda s: END if s.n >= limit else "inc", {"inc", END})
    return g.set_entry("inc")


def test_runs_and_checkpoints_every_step():
    store = Store()
    result = counter().compile(store).start(S(), run_id="a")
    assert (result.status, result.state.n, result.state.log) == ("done", 3, [1, 2, 3])
    history = store.history("a")
    assert [cp.step for cp in history] == [0, 1, 2, 3]
    assert [cp.next for cp in history] == ["inc", "inc", "inc", END]
    assert store.run("a")["status"] == "done"


def test_state_updates_are_type_checked():
    g = Graph(S).add_node("bad", lambda s, ctx: {"n": "three"}).add_edge("bad", END).set_entry("bad")
    with pytest.raises(GraphError, match="expects"):
        g.compile().start(S())
    g = Graph(S).add_node("bad", lambda s, ctx: {"m": 1}).add_edge("bad", END).set_entry("bad")
    with pytest.raises(GraphError, match="unknown state key"):
        g.compile().start(S())
    g = Graph(S).add_node("ok", lambda s, ctx: {"note": None, "n": 2}).add_edge("ok", END).set_entry("ok")
    assert g.compile().start(S()).state.n == 2


def test_compile_validates_edges():
    with pytest.raises(GraphError, match="no outgoing edge"):
        Graph(S).add_node("a", lambda s, ctx: {}).set_entry("a").compile()
    g = Graph(S).add_node("a", lambda s, ctx: {}).add_edge("a", "nowhere").set_entry("a")
    with pytest.raises(GraphError, match="unknown nodes"):
        g.compile()


def test_router_must_pick_a_declared_target():
    g = Graph(S).add_node("a", lambda s, ctx: {}).add_conditional_edges("a", lambda s: "b", {END}).set_entry("a")
    with pytest.raises(GraphError, match="not one of its declared targets"):
        g.compile().start(S())


def test_step_and_cycle_limits_end_the_run_with_a_status():
    assert counter(limit=100).compile(max_steps=5).start(S()).status == "step_limit"
    result = counter(limit=100).compile(max_visits=4).start(S())
    assert (result.status, result.state.n) == ("cycle_limit", 4)


def approval_graph(calls: list) -> Graph[S]:
    def ask(s: S, ctx) -> dict:
        calls.append("ran")
        answer = ctx.interrupt({"question": "go?"})
        return {"note": answer}

    return Graph(S).add_node("ask", ask).add_edge("ask", END).set_entry("ask")


def test_interrupt_pauses_and_resume_reruns_the_node_with_the_answer(tmp_path):
    calls: list = []
    runner = approval_graph(calls).compile(Store(tmp_path / "db"))
    first = runner.start(S(), run_id="a")
    assert (first.status, first.interrupt) == ("interrupted", {"question": "go?"})
    assert runner.resume("a").status == "interrupted"  # no answer yet: still waiting
    # A fresh process: new store connection, new runner.
    runner2 = approval_graph(calls).compile(Store(tmp_path / "db"))
    done = runner2.resume("a", "yes")
    assert (done.status, done.state.note) == ("done", "yes")
    assert calls == ["ran", "ran"]  # the node ran again from its start, as in LangGraph
    with pytest.raises(GraphError, match="not waiting"):
        runner2.resume("a", "again")


def test_an_answer_survives_a_crash_while_the_node_acts_on_it(tmp_path):
    crashes = [True]

    def ask(s: S, ctx) -> dict:
        answer = ctx.interrupt("go?")
        if crashes.pop() if crashes else False:
            raise SimulatedCrash("after the answer, before the checkpoint")
        return {"note": answer}

    g = Graph(S).add_node("ask", ask).add_edge("ask", END).set_entry("ask")
    g.compile(Store(tmp_path / "db")).start(S(), run_id="a")
    with pytest.raises(SimulatedCrash):
        g.compile(Store(tmp_path / "db")).resume("a", "yes")
    store = Store(tmp_path / "db")
    assert store.run("a")["resume"] == {"value": "yes"}
    assert g.compile(store).resume("a").state.note == "yes"  # the stored answer is used, not asked for again
    assert store.run("a")["resume"] is None


@pytest.mark.parametrize("step", [1, 2, 3])
def test_resume_after_a_crash_at_a_checkpoint_matches_an_uninterrupted_run(tmp_path, step):
    crash.arm("after_checkpoint", step, mode="raise")
    with pytest.raises(SimulatedCrash):
        counter().compile(Store(tmp_path / "db")).start(S(), run_id="a")
    result = counter().compile(Store(tmp_path / "db")).resume("a")
    assert (result.status, result.state.n, result.state.log) == ("done", 3, [1, 2, 3])


def test_a_run_and_its_first_checkpoint_are_created_together():
    @dataclass
    class Bad:
        value: object = None

    g = Graph(Bad).add_node("a", lambda s, ctx: {}).add_edge("a", END).set_entry("a")
    store = Store()
    with pytest.raises(TypeError):  # the first checkpoint cannot be written ...
        g.compile(store).start(Bad(value=object()), run_id="r")
    assert store.runs() == []  # ... so no run row is left behind without one
    assert g.compile(store).start(Bad(), run_id="r").status == "done"  # and the id is free for a fresh start

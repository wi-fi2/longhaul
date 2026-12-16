from __future__ import annotations

import pytest

from conftest import Harness
from longhaul.agent import Settings, parse_action, render_call
from longhaul.bench.tasks import score, task_from_id
from longhaul.budget import Budget
from longhaul.policies import solve_steps

TASK = "0-001"


def test_parse_accepts_the_shapes_small_models_write():
    assert parse_action('Run them.\n<tool name="run_tests" />') == {"tool": "run_tests", "args": {}, "plan": "Run them."}
    assert parse_action("<tool name='run_tests'></tool>")["tool"] == "run_tests"
    fenced = parse_action('<tool name="write_file">\n<path>a.py</path>\n<content>\n```python\nx = 1\n```\n</content>\n</tool>')
    assert fenced["args"] == {"path": "a.py", "content": "x = 1"}
    assert "error" in parse_action("I think the bug is in money.py.")


def test_render_and_parse_round_trip_exact_code():
    args = {"path": "shop/x.py", "old": "    if a:\n        return b\n", "new": "\n  spaced  \n"}
    assert parse_action(render_call("replace_in_file", args, "Fix it."))["args"] == args


@pytest.mark.parametrize("config", ["bare", "gates", "handoff", "full"])
def test_the_scripted_agent_solves_a_task_in_every_configuration(tmp_path, config):
    h = Harness(tmp_path, TASK, solve_steps(task_from_id(TASK)), config)
    result = h.start()
    assert (result.status, result.state.status) == ("done", "finished")
    assert score(tmp_path / "workspace")[0]


def early_finish():
    steps = solve_steps(task_from_id(TASK))
    return [steps[0], ("finish", {"summary": "done, I think"}), *steps[1:]]


def test_the_test_gate_rejects_a_premature_finish(tmp_path):
    h = Harness(tmp_path, TASK, early_finish(), "gates")
    result = h.start()
    assert result.state.gate_rejections == 1
    assert result.state.status == "finished" and score(tmp_path / "workspace")[0]
    rejected = next(m["content"] for m in result.state.messages if "finish was rejected" in m["content"])
    assert "FAILED" in rejected


def test_without_gates_a_premature_finish_ends_the_run(tmp_path):
    result = Harness(tmp_path, TASK, early_finish(), "bare").start()
    assert (result.state.status, result.state.turns) == ("finished", 2)
    assert not score(tmp_path / "workspace")[0]


def test_the_syntax_gate_keeps_a_broken_edit_out(tmp_path):
    broken = [("replace_in_file", {"path": "shop/money.py", "old": "def to_cents", "new": "def to_cents("})]
    gated = Harness(tmp_path / "a", TASK, broken, "gates", Settings(max_turns=1)).start()
    assert gated.state.gate_rejections == 1 and "syntax error" in gated.state.messages[-1]["content"]
    assert "def to_cents((" not in (tmp_path / "a/workspace/shop/money.py").read_text()
    Harness(tmp_path / "b", TASK, broken, "bare", Settings(max_turns=1)).start()
    assert "def to_cents((" in (tmp_path / "b/workspace/shop/money.py").read_text()


def test_handoff_resets_context_and_carries_a_structured_note(tmp_path):
    h = Harness(tmp_path, TASK, solve_steps(task_from_id(TASK)), "handoff", Settings(context_tokens=2200))
    result = h.start()
    assert result.state.resets >= 1 and result.state.status == "finished"
    notes = [m["content"] for m in result.state.messages if "Handoff note" in m["content"]]
    assert notes and "Done so far:" in notes[0] and "Failing tests at the last run:" in notes[0]
    assert "tests/test_" in notes[0]  # the failing tests from the first run are in the note


def test_the_baseline_truncates_instead_and_keeps_the_task(tmp_path):
    h = Harness(tmp_path, TASK, solve_steps(task_from_id(TASK)), "bare", Settings(context_tokens=2200))
    result = h.start()
    assert result.state.resets >= 1 and result.state.window_start > 2
    assert result.state.status == "finished"


def test_the_token_budget_stops_the_run_and_survives_a_resume(tmp_path):
    settings = Settings(budget=Budget(max_tokens=8000))
    h = Harness(tmp_path, TASK, solve_steps(task_from_id(TASK)), "full", settings)
    result = h.start()
    assert result.state.status == "budget" and "tokens" in result.state.stop_reason
    spent = result.state.input_tokens + result.state.output_tokens
    assert spent >= 8000
    again = h.open().resume("r")  # a fresh runner: the usage comes back from the checkpoint
    assert again.state.status == "budget" and again.state.input_tokens + again.state.output_tokens == spent


def test_the_turn_limit_applies_to_every_configuration(tmp_path):
    loop = [("list_files", {})]
    result = Harness(tmp_path, TASK, loop, "bare", Settings(max_turns=3)).start()
    assert (result.state.status, result.state.turns) == ("turn_limit", 3)


@pytest.mark.parametrize("approve", [True, False])
def test_destructive_tools_wait_for_a_human(tmp_path, approve):
    steps = [("delete_file", {"path": "notes/scratch.txt"}), ("finish", {"summary": "x"})]
    h = Harness(tmp_path, TASK, steps, "full", gates=False)
    paused = h.start()
    assert paused.status == "interrupted" and paused.interrupt["args"] == {"path": "notes/scratch.txt"}
    assert (tmp_path / "workspace/notes/scratch.txt").exists()
    done = h.open().resume("r", {"approve": approve})
    assert done.status == "done" and done.state.interrupts == 1
    assert (tmp_path / "workspace/notes/scratch.txt").exists() is not approve


def test_traces_are_otlp_shaped_and_count_tokens(tmp_path):
    from longhaul.trace import attr, read_spans, to_otlp

    Harness(tmp_path, TASK, solve_steps(task_from_id(TASK)), "full").start()
    spans = read_spans(tmp_path / "trace.jsonl")
    chats = [s for s in spans if s["name"] == "chat"]
    nodes = {s["spanId"]: s for s in spans if s["name"].startswith("node ")}
    assert chats and all(c["parentSpanId"] in nodes for c in chats)
    assert all(len(s["traceId"]) == 32 and len(s["spanId"]) == 16 for s in spans)
    assert attr(chats[0], "gen_ai.usage.input_tokens") > 0
    assert to_otlp(spans)["resourceSpans"][0]["scopeSpans"][0]["spans"] == spans

from __future__ import annotations

import json

import pytest

from longhaul import crash
from longhaul.checkpoint import Store
from longhaul.crash import SimulatedCrash
from longhaul.effects import OpLog, OpLogConflict
from longhaul.tools import ToolError, Workspace


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "w").mkdir()
    (tmp_path / "w" / "log.txt").write_text("start\n")
    return Workspace(tmp_path / "w", applied_log=tmp_path / "applied.jsonl")


def physical_writes(ws: Workspace) -> list[str]:
    return [json.loads(line)["key"] for line in ws.applied_log.read_text().splitlines()] if ws.applied_log.exists() else []


def append(oplog: OpLog, ws: Workspace, step: int = 1):
    args = {"path": "log.txt", "text": "entry\n"}
    if oplog.enabled:
        return oplog.effect(f"s{step}:append", "append_file", args, lambda: ws.plan_write("append_file", args),
                            ws.apply_plan, step=step)
    return oplog.effect(f"s{step}:append", "append_file", args, lambda: args,
                        lambda a, key: ws.apply_direct("append_file", a, key), step=step)


def test_a_receipt_means_the_effect_is_not_repeated(ws):
    oplog = OpLog(Store(), "run")
    first, replayed = append(oplog, ws)
    again, replayed_again = append(oplog, ws)
    assert (first["ok"], replayed, replayed_again, again) == (True, False, True, first)
    assert (ws.root / "log.txt").read_text() == "start\nentry\n"
    assert len(physical_writes(ws)) == 1


@pytest.mark.parametrize("point", ["after_intent", "after_effect", "after_receipt"])
def test_a_crash_anywhere_around_the_write_never_duplicates_it(tmp_path, ws, point):
    crash.arm(point, 1, mode="raise")
    with pytest.raises(SimulatedCrash):
        append(OpLog(Store(tmp_path / "db"), "run"), ws)
    result, _ = append(OpLog(Store(tmp_path / "db"), "run"), ws)  # the resumed process asks for the same op id
    assert result["ok"]
    assert (ws.root / "log.txt").read_text() == "start\nentry\n"
    assert len(physical_writes(ws)) == 1


def test_the_retry_after_a_crash_reuses_the_plan_and_the_key(tmp_path, ws):
    crash.arm("after_effect", 1, mode="raise")
    with pytest.raises(SimulatedCrash):
        append(OpLog(Store(tmp_path / "db"), "run"), ws)
    store = Store(tmp_path / "db")
    result, _ = append(OpLog(store, "run"), ws)
    assert result["output"] == "appended to log.txt" and len(physical_writes(ws)) == 1
    op = store.op("run", "s1:append")
    assert (op.status, op.attempts) == ("done", 2)


def test_without_the_log_the_same_crash_appends_twice(tmp_path, ws):
    crash.arm("after_effect", 1, mode="raise")
    with pytest.raises(SimulatedCrash):
        append(OpLog(Store(tmp_path / "db"), "run", enabled=False), ws)
    append(OpLog(Store(tmp_path / "db"), "run", enabled=False), ws)
    assert (ws.root / "log.txt").read_text() == "start\nentry\nentry\n"
    assert physical_writes(ws) == ["run:s1:append", "run:s1:append"]


def test_compare_and_swap_refuses_a_file_changed_by_someone_else(ws):
    plan = ws.plan_write("append_file", {"path": "log.txt", "text": "x\n"})
    (ws.root / "log.txt").write_text("edited elsewhere\n")
    with pytest.raises(ToolError, match="changed since"):
        ws.apply_plan(plan, "k")


def test_a_failed_effect_is_recorded_and_not_retried(ws):
    store = Store()
    oplog = OpLog(store, "run")
    args = {"path": "log.txt", "old": "absent", "new": "x"}
    with pytest.raises(ToolError, match="not found"):  # planning failed: nothing recorded
        oplog.effect("s1:r", "replace_in_file", args, lambda: ws.plan_write("replace_in_file", args), ws.apply_plan, step=1)
    assert store.op("run", "s1:r") is None
    plan = ws.plan_write("append_file", {"path": "log.txt", "text": "y"})
    (ws.root / "log.txt").write_text("changed\n")
    result, _ = oplog.effect("s2:a", "append_file", {"path": "log.txt"}, lambda: plan, ws.apply_plan, step=2)
    assert not result["ok"] and store.op("run", "s2:a").result == result


def test_memo_replays_and_detects_a_different_request():
    store, calls = Store(), []
    oplog = OpLog(store, "run")
    fn = lambda: calls.append(1) or "reply"
    assert oplog.memo("s1:llm", "llm", {"turn": 0}, fn, step=1) == ("reply", False)
    assert oplog.memo("s1:llm", "llm", {"turn": 0}, fn, step=1) == ("reply", True)
    assert calls == [1]
    with pytest.raises(OpLogConflict):
        oplog.memo("s1:llm", "llm", {"turn": 5}, fn, step=1)


def test_a_model_reply_lost_before_its_receipt_is_paid_for_again(tmp_path):
    calls = []
    fn = lambda: calls.append(1) or "reply"
    crash.arm("after_llm", 1, mode="raise")
    with pytest.raises(SimulatedCrash):
        OpLog(Store(tmp_path / "db"), "run").memo("s1:llm", "llm", {}, fn, step=1, crash_point="after_llm")
    crash.arm("after_receipt", 1, mode="raise")
    with pytest.raises(SimulatedCrash):
        OpLog(Store(tmp_path / "db"), "run").memo("s1:llm", "llm", {}, fn, step=1, crash_point="after_llm")
    assert OpLog(Store(tmp_path / "db"), "run").memo("s1:llm", "llm", {}, fn, step=1, crash_point="after_llm") == ("reply", True)
    assert len(calls) == 2  # lost once mid-flight; the second reply had a receipt

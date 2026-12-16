"""Kill the agent at every crash point of every step, resume, and compare with a run that never crashed."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from longhaul import crash
from longhaul.bench.crash import crash_episode, reference_steps
from longhaul.crash import SimulatedCrash
from longhaul.runs import RunSpec, Session, resume

TASK = "0-004"  # two bugs, so the sweep stays fast


def spec(oplog: bool = True) -> RunSpec:
    return RunSpec(
        task=TASK,
        config="full",
        features={"oplog": oplog, "interrupts": False},
        script={"changelog": True},
        settings={"max_turns": 40},
    )


def files(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): p.read_text() for p in sorted(root.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


def keys(run_dir: Path) -> Counter:
    return Counter(json.loads(line)["key"] for line in (run_dir / "applied.jsonl").read_text().splitlines())


def crash_and_resume(run_dir: Path, s: RunSpec, point: str, step: int):
    crash.arm(point, step, mode="raise")
    with pytest.raises(SimulatedCrash):
        Session.create(s, run_dir).start("r")
    result = resume(run_dir)  # a fresh session: new database connection, new agent, state from disk only
    assert result.status == "done"
    return result


@pytest.fixture(scope="module")
def reference(tmp_path_factory):
    run_dir = tmp_path_factory.mktemp("reference")
    seen = reference_steps(spec(), run_dir)
    state = Session(run_dir, {"spec": spec().__dict__, "trace_id": "0" * 32}).store.latest("reference").state
    return seen, files(run_dir / "workspace"), state


def test_the_reference_run_reaches_every_crash_point(reference):
    seen, _, state = reference
    assert set(seen) == set(crash.POINTS) and state["status"] == "finished"


def test_resume_after_a_crash_at_any_point_matches_the_uncrashed_run(reference, tmp_path):
    seen, want, ref_state = reference
    cases = [(point, step) for point, steps in seen.items() for step in steps]
    assert len(cases) > 40
    for point, step in cases:
        run_dir = tmp_path / f"{point}-{step}"
        state = crash_and_resume(run_dir, spec(), point, step).state
        assert files(run_dir / "workspace") == want, (point, step)
        assert max(keys(run_dir).values()) == 1, (point, step)  # no write happened twice
        assert (state.status, state.turns) == (ref_state["status"], ref_state["turns"]), (point, step)
        respent = state.input_tokens + state.output_tokens - ref_state["input_tokens"] - ref_state["output_tokens"]
        assert respent == 0, (point, step)  # usage in the state counts each turn once


def test_without_the_operation_log_a_crash_after_a_write_duplicates_it(reference, tmp_path):
    seen, want, _ = reference
    append_step = next(s for s in seen["after_effect"] if s in seen["after_intent"] and s > 6)
    run_dir = tmp_path / "naive"
    crash_and_resume(run_dir, spec(oplog=False), "after_effect", append_step)
    changelog = (run_dir / "workspace/CHANGELOG.md").read_text()
    if changelog == want["CHANGELOG.md"]:  # the crash hit a replace, which fails rather than repeats
        assert "the text to replace was not found" in json.dumps(resume(run_dir).state.messages)
    else:
        assert len(changelog.splitlines()) == len(want["CHANGELOG.md"].splitlines()) + 1
        assert max(keys(run_dir).values()) == 2


@pytest.mark.parametrize("oplog", [True, False])
def test_a_real_kill_9_between_a_committed_append_and_its_checkpoint(reference, tmp_path, oplog):
    seen, want, _ = reference
    from longhaul.bench.tasks import task_from_id
    from longhaul.policies import solve_steps

    steps = solve_steps(task_from_id(TASK), changelog=True)
    append_turn = next(i for i, (tool, _) in enumerate(steps) if tool == "append_file")
    act_step = 2 * append_turn + 2  # think and act alternate; no resets happen in this short run
    record = crash_episode(spec(oplog), tmp_path / "run", "after_effect", act_step)
    assert record["crashed"] and record["completed"]
    assert (record["duplicated_writes"], record["changelog_duplicates"]) == ((0, 0) if oplog else (1, 1))


def _supervise(run_dir: Path, spec_path: Path) -> str:
    """What a process supervisor would do after a crash: resume the run if it exists, start it if not."""
    from longhaul.bench.crash import _cli
    from longhaul.checkpoint import Store

    for _ in range(10):
        runs = []
        if (run_dir / "longhaul.db").exists():
            store = Store(run_dir / "longhaul.db")
            runs = store.runs()
            store.close()
        if runs and runs[-1]["status"] == "done":
            return "done"
        args = ["resume", "--dir", str(run_dir)] if runs else ["run", "--dir", str(run_dir), "--spec", str(spec_path), "--run-id", "r"]
        _cli([*args, "--auto-approve"])
    return "gave up"


def test_sigkill_at_a_random_moment_on_a_timer(reference, tmp_path):
    """No named crash point: kill -9 after a random delay, wherever the process happens to be."""
    import os
    import random
    import signal
    import subprocess
    import sys
    import time

    _, want, _ = reference
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(spec().__dict__))
    t0 = time.monotonic()
    assert _supervise(tmp_path / "timing", spec_path) == "done"
    duration = time.monotonic() - t0
    rng, killed = random.Random(0), 0
    for i in range(8):
        run_dir = tmp_path / f"kill{i}"
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "longhaul",
                "run",
                "--dir",
                str(run_dir),
                "--spec",
                str(spec_path),
                "--run-id",
                "r",
                "--auto-approve",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(rng.uniform(0, duration))
        if proc.poll() is None:
            os.kill(proc.pid, signal.SIGKILL)
            killed += 1
        proc.wait()
        assert _supervise(run_dir, spec_path) == "done", i
        assert files(run_dir / "workspace") == want, i
        assert max(keys(run_dir).values()) == 1, i
    assert killed >= 4  # most delays land before the run ends


def test_random_crash_draws_are_keyed_by_replicate():
    from longhaul.bench.crash import plan_crashes

    seen = {"after_llm": [1, 3], "after_effect": [4]}
    plan = plan_crashes(seen, 40, seed="0:0-000")
    assert plan[:5] == plan_crashes(seen, 5, seed="0:0-000")  # asking for more crashes keeps the first draws
    assert len(set(plan)) < len(plan)  # only three positions: replicates repeat them, and every draw is kept
    assert plan != plan_crashes(seen, 40, seed="0:0-001")


def test_rerunning_the_crash_command_into_the_same_directories(tmp_path):
    from longhaul.bench.runner import read_results
    from longhaul.cli import main

    args = [
        "crash",
        "--tasks",
        "1",
        "--crashes",
        "1",
        "--modes",
        "oplog",
        "--out",
        str(tmp_path / "c.jsonl"),
        "--runs-dir",
        str(tmp_path / "runs"),
    ]
    assert main(args) == 0
    assert main(args) == 0  # finished episodes are skipped and the reference run is reused
    assert len(read_results(tmp_path / "c.jsonl")) == 1
    (tmp_path / "c.jsonl").unlink()
    assert main(args) == 0  # results gone, run directories kept: the episode is run again from a clean directory
    [record] = read_results(tmp_path / "c.jsonl")
    assert record["crashed"] and record["completed"] and record["replicate"] == 0

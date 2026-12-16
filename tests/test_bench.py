from __future__ import annotations

import subprocess
import sys

import pytest

from longhaul.bench.bugs import BUGS
from longhaul.bench.report import render, summarize
from longhaul.bench.stats import bootstrap_ci, min_tasks_for_significance, pass_hat_k, sign_test, wilson_interval
from longhaul.bench.tasks import LIBRARY, Task, generate, materialize, score, task_from_id


def test_the_pristine_library_passes_its_visible_and_hidden_tests(tmp_path):
    assert score(materialize(Task("clean", ()), tmp_path))[0]


@pytest.mark.parametrize("bug", BUGS, ids=[b.id for b in BUGS])
def test_every_bug_is_caught_by_a_visible_test_and_by_the_scorer(tmp_path, bug):
    assert (LIBRARY / bug.file).read_text().count(bug.good) == 1
    ws = materialize(Task("one", (bug.id,)), tmp_path)
    visible = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=ws, capture_output=True)
    assert visible.returncode == 1
    assert not score(ws)[0]


def test_tasks_are_deterministic_and_put_each_bug_in_its_own_file():
    tasks = [generate(0, i) for i in range(50)]
    assert tasks == [generate(0, i) for i in range(50)]
    assert tasks != [generate(1, i) for i in range(50)]
    for task in tasks:
        assert 2 <= len(task.bugs) <= 4
        assert len({b.file for b in task.bug_objs}) == len(task.bugs)
    assert all(len(task_from_id(f"3-{i:03d}-b12").bugs) in (1, 2) for i in range(20))
    assert task_from_id("0-007").bugs == generate(0, 7).bugs


def test_pass_hat_k_matches_tau_bench():
    assert pass_hat_k(3, 3, 3) == 1 and pass_hat_k(3, 2, 3) == 0
    assert pass_hat_k(4, 2, 2) == pytest.approx(1 / 6)
    assert pass_hat_k(5, 3, 1) == pytest.approx(0.6)


def test_intervals():
    lo, hi = wilson_interval(0, 20)
    assert lo == 0 and 0.1 < hi < 0.2
    assert sign_test(6, 0) < 0.05 < sign_test(5, 0)
    assert sign_test(0, 3) == 0.25  # three tasks up, none down
    assert min_tasks_for_significance(12) == 6 and min_tasks_for_significance(4) is None
    assert bootstrap_ci([1.0, 1.0, 1.0]) == (1.0, 1.0, 1.0)
    m, lo, hi = bootstrap_ci([0, 1] * 20)
    assert m == 0.5 and lo < 0.5 < hi


def ep(task, config, trial, passed, **extra):
    return {
        "task": task,
        "config": config,
        "trial": trial,
        "passed": passed,
        "status": "finished" if passed else "turn_limit",
        "input_tokens": 100,
        "output_tokens": 10,
        "turns": 5,
        "wall_seconds": 1.0,
        "resets": 0,
        "gate_rejections": 0,
        **extra,
    }


def test_summary_pairs_tasks_and_computes_pass_hat_k():
    records = []
    for t in range(4):
        for trial in range(2):
            records.append(ep(f"t{t}", "bare", trial, t == 0 or (t == 1 and trial == 0)))
            records.append(ep(f"t{t}", "gates", trial, t < 3))
    records.append(ep("t9", "bare", 0, True))  # no partner in gates: left out
    records.append({"task": "t0", "config": "bare", "trial": 2, "error": "llm: 503"})
    s = summarize(records, k=2, configs=["bare", "gates"])
    assert (s["tasks"], s["episodes"], s["errors"]) == (4, 16, 1)
    assert s["configs"]["bare"]["pass^k"][0] == 0.25 and s["configs"]["gates"]["pass^k"][0] == 0.75
    assert s["configs"]["bare"]["pass@1"][0] == pytest.approx(3 / 8)
    pair = s["paired"][0]
    assert (pair["tasks_better"], pair["tasks_worse"], pair["d_pass^k"]) == (2, 0, 0.5)
    assert (pair["d_pass@1_tasks_up"], pair["d_pass@1_tasks_down"]) == (2, 0)
    assert "pass^2" in render(s)


def test_k_below_the_trial_count_uses_every_trial():
    # 4 trials a task; pass^2 must be C(c,2)/C(4,2) over all four, not the all-pass rate of the first two
    outcomes = {"t0": [True, True, False, True], "t1": [False, False, True, True], "t2": [True] * 4}
    records = [ep(t, "bare", i, p) for t, ps in outcomes.items() for i, p in enumerate(ps)]
    s = summarize(records, k=2, configs=["bare"])
    assert s["episodes"] == 12
    want = [3 / 6, 1 / 6, 1.0]
    assert s["configs"]["bare"]["pass^k"][0] == pytest.approx(sum(want) / 3)
    assert s["configs"]["bare"]["pass@1"][0] == pytest.approx((3 / 4 + 2 / 4 + 1) / 3)
    lo, hi = s["configs"]["bare"]["pass^k"][1:]
    assert lo < hi  # a bootstrap interval: the per-task values are not 0/1, so Wilson does not apply

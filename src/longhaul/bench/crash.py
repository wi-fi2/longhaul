"""The crash study: kill a run with SIGKILL at a random point, resume it in a fresh process, and measure.

Each episode runs `longhaul run` in a subprocess armed to kill itself at (point, step), then calls
`longhaul resume` until the run ends. It reports whether the task still completed, how many writes
physically happened more than once, whether the changelog gained duplicate lines, and how many
model tokens were spent twice (tokens in the trace's model spans minus tokens in the final state).
A write counts as duplicated when the write log holds its operation key more than once; the record
lists the files those writes touched.

`oplog=False` is the naive baseline: the same durable checkpoints, without the intent/receipt log.
"""

from __future__ import annotations

import dataclasses
import json
import os
import random
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

from ..checkpoint import Store
from ..crash import ENV, POINTS
from ..runs import RunSpec
from ..trace import attr, read_spans
from .tasks import score


def _cli(args: list[str], env: dict | None = None, timeout: float = 3600) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "longhaul", *args], capture_output=True, text=True, env={**os.environ, **(env or {})}, timeout=timeout
    )


def crash_episode(spec: RunSpec, run_dir: Path, point: str, step: int, max_resumes: int = 5) -> dict:
    shutil.rmtree(run_dir, ignore_errors=True)  # an episode not in the results file is stale: start it clean
    run_dir.mkdir(parents=True)
    spec_path = run_dir / "spec.json"
    spec_path.write_text(json.dumps(spec.__dict__))
    first = _cli(["run", "--dir", str(run_dir), "--spec", str(spec_path), "--auto-approve"], env={ENV: f"{point}@{step}"})
    crashed = first.returncode == -9
    resumes = 0
    while resumes < max_resumes:
        store = Store(run_dir / "longhaul.db")
        status = store.runs()[-1]["status"] if store.runs() else "missing"
        store.close()
        if status in ("done", "step_limit", "cycle_limit"):
            break
        _cli(["resume", "--dir", str(run_dir), "--auto-approve"])
        resumes += 1
    store = Store(run_dir / "longhaul.db")
    run = store.runs()[-1]
    state = store.latest(run["run_id"]).state
    store.close()
    passed, _ = score(run_dir / "workspace")
    applied = (
        [json.loads(line) for line in (run_dir / "applied.jsonl").read_text().splitlines()]
        if (run_dir / "applied.jsonl").exists()
        else []
    )
    per_key = Counter(a["key"] for a in applied)
    duplicated = sum(n - 1 for n in per_key.values() if n > 1)
    paths = {a["key"]: a["path"] for a in applied}
    duplicated_paths = sorted(paths[key] for key, n in per_key.items() if n > 1)
    changelog = (run_dir / "workspace" / "CHANGELOG.md").read_text().splitlines()
    entries = [line for line in changelog if line.startswith("- ")]
    spans = [s for s in read_spans(run_dir / "trace.jsonl") if s["name"] == "chat"]
    trace_tokens = sum((attr(s, "gen_ai.usage.input_tokens") or 0) + (attr(s, "gen_ai.usage.output_tokens") or 0) for s in spans)
    state_tokens = state["input_tokens"] + state["output_tokens"]
    return {
        "task": spec.task,
        "oplog": spec.features.get("oplog", True),
        "agent": spec.agent,
        "point": point,
        "step": step,
        "crashed": crashed,
        "resumes": resumes,
        "run_status": run["status"],
        "agent_status": state["status"],
        "completed": run["status"] == "done" and state["status"] == "finished" and passed,
        "passed": passed,
        "duplicated_writes": duplicated,
        "duplicated_paths": duplicated_paths,
        "changelog_entries": len(entries),
        "changelog_duplicates": len(entries) - len(set(entries)),
        "tokens_state": state_tokens,
        "tokens_trace": trace_tokens,
        "tokens_respent": trace_tokens - state_tokens,
        "crash_stderr": first.stderr[-500:] if not crashed and first.returncode != 0 else "",
    }


def reference_steps(spec: RunSpec, run_dir: Path) -> dict[str, list[int]]:
    """Run once without a crash and record the steps at which each crash point is reached.

    The result is saved as points.json next to the run, so rerunning a study into the same
    directory reuses it; a missing or mismatched file means the reference run starts over clean.
    """
    from .. import crash
    from ..runs import Session

    saved = run_dir / "points.json"
    if saved.exists():
        data = json.loads(saved.read_text())
        if data.get("spec") == dataclasses.asdict(spec):
            return data["points"]
    shutil.rmtree(run_dir, ignore_errors=True)
    seen: dict[str, list[int]] = {}
    crash.record(seen)
    try:
        session = Session.create(spec, run_dir)
        result = session.start("reference")
        while result.status == "interrupted":
            result = session.resume(result.run_id, {"approve": True})
    finally:
        crash.record(None)
    saved.write_text(json.dumps({"spec": dataclasses.asdict(spec), "points": seen}))
    return seen


def plan_crashes(points_seen: dict[str, list[int]], n: int, seed: int | str) -> list[tuple[str, int]]:
    """n (point, step) pairs: a point uniformly, then a step at which that point is reached.

    Each replicate draws from its own generator, keyed by (seed, replicate index), so the draws are
    independent (two replicates may land on the same pair, and both are run) and the first n draws
    stay the same when more crashes are asked for.
    """
    usable = [p for p in POINTS if points_seen.get(p)]
    plan = []
    for i in range(n):
        rng = random.Random(f"{seed}:{i}")
        point = rng.choice(usable)
        plan.append((point, rng.choice(points_seen[point])))
    return plan

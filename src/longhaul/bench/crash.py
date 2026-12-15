"""The crash study: kill a run with SIGKILL at a random point, resume it in a fresh process, and measure.

Each episode runs `longhaul run` in a subprocess armed to kill itself at (point, step), then calls
`longhaul resume` until the run ends. It reports whether the task still completed, how many writes
physically happened more than once, whether the changelog gained duplicate lines, and how many
model tokens were spent twice (tokens in the trace's model spans minus tokens in the final state).

`oplog=False` is the naive baseline: the same durable checkpoints, without the intent/receipt log.
"""

from __future__ import annotations

import json
import os
import random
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
    return subprocess.run([sys.executable, "-m", "longhaul", *args], capture_output=True, text=True,
                          env={**os.environ, **(env or {})}, timeout=timeout)


def crash_episode(spec: RunSpec, run_dir: Path, point: str, step: int, max_resumes: int = 5) -> dict:
    run_dir.mkdir(parents=True, exist_ok=True)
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
    applied = [json.loads(line) for line in (run_dir / "applied.jsonl").read_text().splitlines()] \
        if (run_dir / "applied.jsonl").exists() else []
    duplicated = sum(n - 1 for n in Counter(a["key"] for a in applied).values() if n > 1)
    changelog = (run_dir / "workspace" / "CHANGELOG.md").read_text().splitlines()
    entries = [line for line in changelog if line.startswith("- ")]
    spans = [s for s in read_spans(run_dir / "trace.jsonl") if s["name"] == "chat"]
    trace_tokens = sum((attr(s, "gen_ai.usage.input_tokens") or 0) + (attr(s, "gen_ai.usage.output_tokens") or 0) for s in spans)
    state_tokens = state["input_tokens"] + state["output_tokens"]
    return {"task": spec.task, "oplog": spec.features.get("oplog", True), "agent": spec.agent, "point": point, "step": step,
            "crashed": crashed, "resumes": resumes, "run_status": run["status"], "agent_status": state["status"],
            "completed": run["status"] == "done" and state["status"] == "finished" and passed, "passed": passed,
            "duplicated_writes": duplicated, "changelog_entries": len(entries),
            "changelog_duplicates": len(entries) - len(set(entries)),
            "tokens_state": state_tokens, "tokens_trace": trace_tokens, "tokens_respent": trace_tokens - state_tokens,
            "crash_stderr": first.stderr[-500:] if not crashed and first.returncode != 0 else ""}


def reference_steps(spec: RunSpec, run_dir: Path) -> dict[str, list[int]]:
    """Run once without a crash and record the steps at which each crash point is reached."""
    from .. import crash
    from ..runs import Session

    seen: dict[str, list[int]] = {}
    crash.record(seen)
    try:
        session = Session.create(spec, run_dir)
        result = session.start("reference")
        while result.status == "interrupted":
            result = session.resume(result.run_id, {"approve": True})
    finally:
        crash.record(None)
    return seen


def plan_crashes(points_seen: dict[str, list[int]], n: int, seed: int) -> list[tuple[str, int]]:
    """n (point, step) pairs: points uniformly, then a step at which that point is reached."""
    rng = random.Random(seed)
    usable = [p for p in POINTS if points_seen.get(p)]
    return [(point, rng.choice(points_seen[point])) for point in (rng.choice(usable) for _ in range(n))]

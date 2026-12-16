"""Run tasks x configurations x trials and append one JSON line per episode.

The results file doubles as the bench's checkpoint: episodes already in it are skipped, so a run
that was stopped (or that hit a rate limit) continues where it left off. Episodes are ordered
task-major (every trial and configuration of a task before the next task, configurations
interleaved within a trial), so a run cut short still holds complete k-trial sets on its tasks.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..llm import LLMError
from ..runs import RunSpec, Session
from .tasks import score


def approve_outside_code(payload: dict) -> dict:
    """The bench's stand-in for a human: deleting anything outside shop/ and tests/ is fine."""
    path = payload.get("args", {}).get("path", "")
    return {"approve": not path.startswith(("shop/", "tests/"))}


def episode(spec: RunSpec, run_dir: Path, trial: int, approver: Callable[[dict], dict] = approve_outside_code) -> dict:
    wall = time.monotonic()
    record = {"task": spec.task, "config": spec.config, "trial": trial, "seed": spec.seed, "model": spec.llm.get("model", "scripted")}
    try:
        session = Session.create(spec, run_dir)
        result = session.start(f"{spec.task}-{spec.config}-{trial}")
        while result.status == "interrupted":
            result = session.resume(result.run_id, approver(result.interrupt))
    except LLMError as exc:
        return {**record, "error": f"llm: {exc}"}
    except Exception as exc:  # a harness bug must not silently drop an episode
        return {**record, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-2000:]}
    passed, detail = score(run_dir / "workspace")
    s = result.state
    (run_dir / "transcript.json").write_text(json.dumps(dataclasses.asdict(s), indent=1))
    return {
        **record,
        "passed": passed,
        "score_detail": detail,
        "graph_status": result.status,
        "status": s.status,
        "stop_reason": s.stop_reason,
        "turns": s.turns,
        "input_tokens": s.input_tokens,
        "output_tokens": s.output_tokens,
        "agent_seconds": round(s.seconds, 1),
        "wall_seconds": round(time.monotonic() - wall, 1),
        "resets": s.resets,
        "gate_rejections": s.gate_rejections,
        "parse_errors": s.parse_errors,
        "interrupts": s.interrupts,
    }


def read_results(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def run_bench(
    tasks: list[str],
    configs: list[str],
    k: int,
    base: RunSpec,
    out: Path,
    run_root: Path,
    workers: int = 1,
    keep_runs: bool = True,
    log: Callable[[str], None] = print,
) -> list[dict]:
    done = {(r["task"], r["config"], r["trial"]) for r in read_results(out) if "error" not in r}
    jobs = [(trial, task, config) for task in tasks for trial in range(k) for config in configs if (task, config, trial) not in done]
    log(f"{len(done)} episodes already in {out}; {len(jobs)} to run")
    lock = threading.Lock()
    out.parent.mkdir(parents=True, exist_ok=True)

    def one(job: tuple[int, str, str]) -> dict:
        trial, task, config = job
        run_dir = run_root / task / config / f"trial{trial}"
        if run_dir.exists():
            shutil.rmtree(run_dir)
        run_dir.mkdir(parents=True)
        spec = dataclasses.replace(base, task=task, config=config, seed=base.seed + trial)
        record = episode(spec, run_dir, trial)
        with lock:
            with open(out, "a") as fh:
                fh.write(json.dumps(record) + "\n")
            verdict = record.get("error") or ("pass" if record["passed"] else "fail")
            log(f"{task} {config:8s} t{trial} {verdict} turns={record.get('turns')} wall={record.get('wall_seconds')}s")
        if not keep_runs:
            shutil.rmtree(run_dir, ignore_errors=True)
        return record

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, jobs))

"""Start and resume agent runs on benchmark tasks. A run directory holds everything about a run:

    workspace/      the repository the agent edits
    longhaul.db     checkpoints, run status and the operation log (durable configurations)
    trace.jsonl     OpenTelemetry-style spans
    applied.jsonl   one line per physical write, for counting duplicated effects

The run's metadata (configuration, task, model settings, trace id; never an API key) is stored with
it, so `resume` rebuilds the same agent in a fresh process.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .agent import CONFIGS, AgentState, Features, Settings, build, initial_state
from .bench.tasks import materialize, task_from_id
from .budget import Budget
from .checkpoint import Store
from .graph import _MISSING, Result
from .llm import ChatClient
from .policies import LLMPolicy, ScriptedPolicy, solve_steps
from .tools import Workspace
from .trace import Tracer


@dataclass
class RunSpec:
    task: str
    config: str = "full"
    agent: str = "scripted"  # scripted | llm
    seed: int = 0
    llm: dict = field(default_factory=dict)  # ChatClient fields: base_url, model, api_key_env, temperature, ...
    features: dict = field(default_factory=dict)  # overrides of the configuration's switches
    settings: dict = field(default_factory=dict)  # overrides of Settings (budget as a dict)
    script: dict = field(default_factory=dict)  # scripted agent options: changelog, cleanup


def features_of(spec: RunSpec) -> Features:
    return dataclasses.replace(CONFIGS[spec.config], **spec.features)


def settings_of(spec: RunSpec) -> Settings:
    values = dict(spec.settings)
    if "budget" in values:
        values["budget"] = Budget(**values["budget"])
    return Settings(seed=spec.seed, **values)


class Session:
    """An agent bound to a run directory. Resume an in-memory run through the same session."""

    def __init__(self, run_dir: str | Path, meta: dict):
        self.run_dir, self.meta = Path(run_dir), meta
        spec = RunSpec(**meta["spec"])
        self.spec, self.features, self.task = spec, features_of(spec), task_from_id(spec.task)
        if spec.agent == "scripted":
            policy = ScriptedPolicy(solve_steps(self.task, **spec.script))
        else:
            policy = LLMPolicy(ChatClient(**spec.llm))
        self.store = Store(self.run_dir / "longhaul.db") if self.features.durable else Store()
        self.tracer = Tracer(self.run_dir / "trace.jsonl", trace_id=meta["trace_id"])
        settings = settings_of(spec)
        self.workspace = Workspace(
            self.run_dir / "workspace", applied_log=self.run_dir / "applied.jsonl", normalize_output=settings.normalize_test_output
        )
        self.runner = build(self.features, settings, policy, self.workspace, self.store, tracer=self.tracer)

    @classmethod
    def create(cls, spec: RunSpec, run_dir: str | Path) -> Session:
        run_dir = Path(run_dir)
        if not (run_dir / "workspace").exists():  # built aside and renamed, so a kill never leaves half a workspace
            tmp = run_dir / "workspace.partial"
            shutil.rmtree(tmp, ignore_errors=True)
            materialize(task_from_id(spec.task), tmp)
            os.replace(tmp, run_dir / "workspace")
        return cls(run_dir, {"spec": dataclasses.asdict(spec), "trace_id": uuid.uuid4().hex})

    def start(self, run_id: str | None = None) -> Result[AgentState]:
        run_id = run_id or uuid.uuid4().hex[:12]
        with self.tracer.span(
            "run",
            {
                "longhaul.run_id": run_id,
                "longhaul.task": self.spec.task,
                "longhaul.config": self.spec.config,
                "gen_ai.request.model": self.spec.llm.get("model", "scripted"),
            },
        ):
            return self.runner.start(initial_state(self.task.issue()), run_id=run_id, meta=self.meta)

    def resume(self, run_id: str, answer: Any = _MISSING) -> Result[AgentState]:
        with self.tracer.span("resume", {"longhaul.run_id": run_id}):
            return self.runner.resume(run_id, answer)


def start(spec: RunSpec, run_dir: str | Path, run_id: str | None = None) -> Result[AgentState]:
    return Session.create(spec, run_dir).start(run_id)


def resume(run_dir: str | Path, run_id: str | None = None, answer: Any = _MISSING) -> Result[AgentState]:
    """Resume a durable run from its checkpoint in a fresh process (the latest run if no id is given)."""
    run_dir = Path(run_dir)
    store = Store(run_dir / "longhaul.db")
    runs = store.runs()
    store.close()
    run = next((r for r in runs if r["run_id"] == run_id), None) if run_id else (runs[-1] if runs else None)
    if run is None:
        raise KeyError(f"no durable run {run_id or ''} in {run_dir}".replace("  ", " "))
    return Session(run_dir, run["meta"]).resume(run["run_id"], answer)

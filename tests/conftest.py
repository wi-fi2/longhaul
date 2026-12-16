from __future__ import annotations

from pathlib import Path

import pytest

from longhaul import crash
from longhaul.agent import CONFIGS, Settings, build, initial_state
from longhaul.bench.tasks import materialize, task_from_id
from longhaul.checkpoint import Store
from longhaul.policies import ScriptedPolicy
from longhaul.tools import Workspace
from longhaul.trace import Tracer


@pytest.fixture(autouse=True)
def _disarm():
    yield
    crash.disarm()
    crash.record(None)


class Harness:
    """An agent on a materialised task with a scripted policy, built directly from the parts."""

    def __init__(self, root: Path, task_id: str, steps, config: str = "full", settings: Settings | None = None, **features):
        import dataclasses

        self.root, self.task = root, task_id
        self.workspace = Workspace(materialize(task_from_id(task_id), root / "workspace"), applied_log=root / "applied.jsonl")
        self.features = dataclasses.replace(CONFIGS[config], **features)
        self.settings = settings or Settings()
        self.steps = steps
        self.runner = self.open()

    def open(self):
        store = Store(self.root / "longhaul.db") if self.features.durable else Store()
        return build(
            self.features, self.settings, ScriptedPolicy(self.steps), self.workspace, store, tracer=Tracer(self.root / "trace.jsonl")
        )

    def start(self):
        return self.runner.start(initial_state(task_from_id(self.task).issue()), run_id="r")

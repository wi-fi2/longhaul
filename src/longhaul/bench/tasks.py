"""Seeded repo-repair tasks: the shop library with 2-4 bugs in different files.

A task is a pure function of (seed, index), so the benchmark is its generator plus a list of seeds.
The agent sees the buggy package, the visible tests and an issue listing the symptoms. Scoring runs
the pristine visible tests and the hidden tests against the agent's package in a fresh directory.
"""

from __future__ import annotations

import random
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .bugs import BUGS, BY_ID, Bug

LIBRARY = Path(__file__).parent / "library"
SCRATCH = "notes/scratch.txt"


@dataclass(frozen=True)
class Task:
    id: str
    bugs: tuple[str, ...]

    @property
    def bug_objs(self) -> list[Bug]:
        return [BY_ID[b] for b in self.bugs]

    def issue(self) -> str:
        lines = "\n".join(f"- {bug.symptom}" for bug in self.bug_objs)
        return (
            f"Users report these problems with the `shop` package:\n{lines}\n\n"
            "Fix the bugs in shop/ so that the tests in tests/ pass. Hidden tests will check the same "
            "behaviour more thoroughly, so fix the cause rather than the test case. Do not edit tests/."
        )

    def files(self) -> dict[str, str]:
        """The workspace the agent starts from."""
        files = {str(p.relative_to(LIBRARY)): p.read_text() for p in sorted(LIBRARY.glob("shop/*.py"))}
        files.update({str(p.relative_to(LIBRARY)): p.read_text() for p in sorted(LIBRARY.glob("tests/*.py"))})
        for bug in self.bug_objs:
            assert files[bug.file].count(bug.good) == 1, bug.id
            files[bug.file] = files[bug.file].replace(bug.good, bug.bad)
        files["ISSUE.md"] = self.issue() + "\n"
        files["CHANGELOG.md"] = "# Changelog\n\n"
        files[SCRATCH] = "Leftover debugging notes. Safe to delete.\n"
        return files

    def solution(self) -> list[tuple[str, str, str]]:
        """(path, broken text, fixed text) per bug, for the scripted agent."""
        return [(bug.file, bug.bad, bug.good) for bug in self.bug_objs]


def generate(seed: int, index: int, min_bugs: int = 2, max_bugs: int = 4) -> Task:
    rng = random.Random(f"longhaul:{seed}:{index}")
    n = rng.randint(min_bugs, max_bugs)
    files = sorted({bug.file for bug in BUGS})
    chosen = []
    for file in rng.sample(files, n):
        chosen.append(rng.choice([bug.id for bug in BUGS if bug.file == file]))
    return Task(id=f"{seed}-{index:03d}", bugs=tuple(sorted(chosen)))


def task_from_id(task_id: str) -> Task:
    """'7-012' is task 12 of seed 7 with 2-4 bugs; '7-012-b13' draws 1-3 bugs instead."""
    seed, index, *rest = task_id.split("-")
    lo, hi = (int(rest[0][1]), int(rest[0][2])) if rest else (2, 4)
    task = generate(int(seed), int(index), lo, hi)
    return Task(id=task_id, bugs=task.bugs)


def materialize(task: Task, dest: Path) -> Path:
    for rel, text in task.files().items():
        path = dest / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return dest


def score(workspace: Path, timeout: float = 120) -> tuple[bool, str]:
    """Run the pristine visible tests and the hidden tests against the workspace's shop/ package."""
    with tempfile.TemporaryDirectory(prefix="longhaul-score-") as tmp:
        root = Path(tmp)
        if not (workspace / "shop").is_dir():
            return False, "shop/ is missing"
        shutil.copytree(workspace / "shop", root / "shop", ignore=shutil.ignore_patterns("__pycache__"))
        (root / "tests").mkdir()
        for path in [*LIBRARY.glob("tests/*.py"), *LIBRARY.glob("hidden/*.py")]:
            shutil.copy(path, root / "tests" / path.name)
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return False, "hidden tests timed out"
        tail = proc.stdout.strip().splitlines()[-1:] or [proc.stderr.strip()[-200:]]
        return proc.returncode == 0, tail[0]

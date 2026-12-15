"""Policies decide the next reply. One wraps a model; the other is a keyless script for tests and CI."""

from __future__ import annotations

import difflib
from dataclasses import dataclass

from .agent import render_call
from .handoff import estimate_tokens
from .llm import ChatClient, Completion


@dataclass
class LLMPolicy:
    client: ChatClient

    def complete(self, messages: list[dict], *, turn: int, seed: int | None) -> Completion:
        return self.client.complete(messages, seed=seed)


class ScriptedPolicy:
    """Replays a fixed list of tool calls, written in the reply format a model would use.

    Token counts are estimates from text length, so budgets and the crash study's re-spent tokens
    can be exercised without a model. Turns past the end of the script repeat its last call.
    """

    def __init__(self, steps: list[tuple[str, dict]]):
        self.steps = steps

    def complete(self, messages: list[dict], *, turn: int, seed: int | None) -> Completion:
        tool, args = self.steps[min(turn, len(self.steps) - 1)]
        text = render_call(tool, args, f"Step {turn + 1}: {tool}.")
        return Completion(text, estimate_tokens(messages), max(1, len(text) // 3))


def edits_between(path: str, before: str, after: str) -> list[tuple[str, dict]]:
    """replace_in_file calls that turn `before` into `after`, each anchored on whole, unique lines."""
    a, b = before.splitlines(keepends=True), after.splitlines(keepends=True)
    calls = []
    for op, i1, i2, j1, j2 in reversed(difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()):
        if op == "equal":
            continue
        while i1 > 0 and (i1 == i2 or before.count("".join(a[i1:i2])) != 1):
            i1, j1 = i1 - 1, j1 - 1
        calls.append(("replace_in_file", {"path": path, "old": "".join(a[i1:i2]), "new": "".join(b[j1:j2])}))
    return calls


def solve_steps(task, *, changelog: bool = False, cleanup: bool = False) -> list[tuple[str, dict]]:
    """A competent engineer's sequence for a benchmark task: look, test, fix each file, test, finish."""
    from .bench.tasks import LIBRARY, SCRATCH

    files = task.files()
    steps: list[tuple[str, dict]] = [("run_tests", {}), ("list_files", {})]
    for path in sorted({bug.file for bug in task.bug_objs}):
        steps.append(("read_file", {"path": path}))
        steps += edits_between(path, files[path], (LIBRARY / path).read_text())
        if changelog:
            steps.append(("append_file", {"path": "CHANGELOG.md", "text": f"- Fixed a bug in {path}\n"}))
    steps.append(("run_tests", {}))
    if cleanup:
        steps.append(("delete_file", {"path": SCRATCH}))
    steps.append(("finish", {"summary": f"Fixed {len(task.bugs)} bugs."}))
    return steps

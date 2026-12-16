"""The agent's tools over one workspace directory.

Writes come in two forms. `plan_write` + `apply_plan` is the idempotent form the operation log
uses: the plan carries the file's hash before and after, and applying it to a file that is already
in its after state does nothing. `apply_direct` is what a typical tool does (append appends,
replace replaces) and is what runs when the operation log is switched off.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .effects import EffectFailed


class ToolError(EffectFailed):
    pass


@dataclass(frozen=True)
class ToolSpec:
    name: str
    args: tuple[str, ...]
    doc: str
    writes: bool = False
    destructive: bool = False


SPECS = {
    spec.name: spec
    for spec in [
        ToolSpec("list_files", (), "list the files in the repository"),
        ToolSpec("read_file", ("path",), "show a file with line numbers"),
        ToolSpec("run_tests", (), "run pytest on tests/ and show the failures"),
        ToolSpec("replace_in_file", ("path", "old", "new"), "replace one exact occurrence of the text `old` with `new`", writes=True),
        ToolSpec("write_file", ("path", "content"), "replace the whole content of a file", writes=True),
        ToolSpec("append_file", ("path", "text"), "add text to the end of a file", writes=True),
        ToolSpec("delete_file", ("path",), "delete a file (needs approval)", writes=True, destructive=True),
        ToolSpec("finish", ("summary",), "stop; call this once the tests pass"),
    ]
}


@dataclass
class TestRun:
    ok: bool
    summary: str
    failing: list[str]


def replace_ignoring_indent(text: str, old: str, new: str) -> str | None:
    """Replace the one block of whole lines that matches `old` up to indentation, re-indenting `new` to fit.

    Small models often get the indentation of a method body wrong when they copy it; the match is
    still unambiguous if exactly one block of lines has the same stripped content.
    """
    old_lines = [line for line in old.splitlines() if line.strip()]
    if not old_lines:
        return None
    lines = text.splitlines(keepends=True)
    key = [line.strip() for line in old_lines]
    starts = [i for i in range(len(lines)) if [x.strip() for x in lines[i : i + len(key)]] == key]
    if len(starts) != 1:
        return None
    start = starts[0]
    indent = len(lines[start]) - len(lines[start].lstrip())
    shift = indent - (len(old_lines[0]) - len(old_lines[0].lstrip()))

    def fit(line: str) -> str:
        if not line.strip():
            return line
        lead = len(line) - len(line.lstrip())
        return " " * max(0, lead + shift) + line.lstrip()

    end = start + len(key)
    new_lines = new.splitlines()
    # Keep the matched block's own line ending: a block at the end of a file without a final newline stays without one.
    body = "\n".join(fit(line) for line in new_lines) + ("\n" if new_lines and lines[end - 1].endswith("\n") else "")
    return "".join(lines[:start]) + body + "".join(lines[end:])


def _sha(text: str | None) -> str | None:
    return None if text is None else hashlib.sha256(text.encode()).hexdigest()


_TIMING = re.compile(r" in \d+(?:\.\d+)?s\b")
_ADDRESS = re.compile(r"\b0x[0-9a-fA-F]+\b")


def normalize_test_output(text: str) -> str:
    """Drop pytest's run times ("in 0.43s") and mask object addresses (0x106c5d4f0), which change from run to run."""
    return _ADDRESS.sub("0x?", _TIMING.sub("", text))


class Workspace:
    """`normalize_output` (on by default) strips run-to-run noise from test output before the agent sees it.

    The committed study ran before this option existed: its observations carry pytest timings and
    object addresses (docs/study.md, "Noise").
    """

    def __init__(
        self, root: str | Path, test_timeout: float = 120, applied_log: str | Path | None = None, normalize_output: bool = True
    ):
        self.root = Path(root).resolve()
        self.test_timeout = test_timeout
        self.applied_log = Path(applied_log) if applied_log else None
        self.normalize_output = normalize_output

    def resolve(self, path: str) -> Path:
        full = (self.root / path).resolve()
        if full != self.root and self.root not in full.parents:
            raise ToolError(f"{path}: outside the repository")
        return full

    def _read(self, path: str) -> str | None:
        full = self.resolve(path)
        return full.read_text() if full.is_file() else None

    # read-only tools --------------------------------------------------------------------------
    def list_files(self) -> str:
        files = sorted(
            str(p.relative_to(self.root))
            for p in self.root.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and not p.name.startswith(".")
        )
        return "\n".join(files)

    def read_file(self, path: str) -> str:
        text = self._read(path)
        if text is None:
            raise ToolError(f"{path}: no such file")
        return "\n".join(f"{i:4d}  {line}" for i, line in enumerate(text.splitlines(), 1)) or "(empty file)"

    def run_tests(self, limit: int = 2500) -> TestRun:
        cmd = [sys.executable, "-m", "pytest", "-q", "-rf", "--tb=short", "-p", "no:cacheprovider", "tests"]
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        try:
            proc = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, timeout=self.test_timeout, env=env)
        except subprocess.TimeoutExpired:
            return TestRun(False, f"pytest timed out after {self.test_timeout:.0f}s", ["timeout"])
        out = (proc.stdout + proc.stderr).strip()
        if self.normalize_output:
            out = normalize_test_output(out)
        failing = [line.split(" ")[1] for line in out.splitlines() if line.startswith(("FAILED ", "ERROR ")) and " " in line]
        if proc.returncode == 0:
            return TestRun(True, out.splitlines()[-1] if out else "all tests passed", [])
        if len(out) > limit:
            out = out[: limit - 1000] + "\n...\n" + out[-900:]
        return TestRun(False, out, failing)

    # writes -----------------------------------------------------------------------------------
    def _new_content(self, tool: str, args: dict, current: str | None) -> str | None:
        path = args["path"]
        if tool == "write_file":
            return args["content"]
        if tool == "append_file":
            return (current or "") + args["text"]
        if current is None:
            raise ToolError(f"{path}: no such file")
        if tool == "delete_file":
            return None
        if tool == "replace_in_file":
            count = current.count(args["old"])
            if count == 1:
                return current.replace(args["old"], args["new"], 1)
            if count > 1:
                raise ToolError(f"{path}: the text to replace occurs {count} times; include more lines to make it unique")
            loose = replace_ignoring_indent(current, args["old"], args["new"])
            if loose is None:
                raise ToolError(f"{path}: the text to replace was not found; copy it exactly from read_file, without line numbers")
            return loose
        raise ToolError(f"{tool} is not a write tool")

    def plan_write(self, tool: str, args: dict) -> dict:
        current = self._read(args["path"])
        content = self._new_content(tool, args, current)
        return {"tool": tool, "path": args["path"], "pre": _sha(current), "post": _sha(content), "content": content}

    def apply_plan(self, plan: dict, key: str) -> str:
        """Compare-and-swap: idempotent, and refuses to clobber a file someone else changed.

        Idempotency comes from the hashes, not from `key`, which is only recorded in the write log.
        """
        now = _sha(self._read(plan["path"]))
        if now == plan["post"]:  # applied before a crash: report it as a fresh apply would, so the agent sees the same thing
            return self._describe(plan["tool"], plan["path"])
        if now != plan["pre"]:
            raise ToolError(f"{plan['path']}: changed since this edit was planned; read it again")
        self._write(plan["path"], plan["content"], key, plan["tool"])
        return self._describe(plan["tool"], plan["path"])

    def apply_direct(self, tool: str, args: dict, key: str) -> str:
        path = args["path"]
        if tool == "append_file":
            full = self.resolve(path)
            full.parent.mkdir(parents=True, exist_ok=True)
            with open(full, "a") as fh:
                fh.write(args["text"])
                fh.flush()
                os.fsync(fh.fileno())
            self._record(key, tool, path)
        else:
            self._write(path, self._new_content(tool, args, self._read(path)), key, tool)
        return self._describe(tool, path)

    def _write(self, path: str, content: str | None, key: str, tool: str = "") -> None:
        full = self.resolve(path)
        if content is None:
            full.unlink(missing_ok=True)
        else:
            full.parent.mkdir(parents=True, exist_ok=True)
            tmp = full.with_name(f".{full.name}.tmp")
            with open(tmp, "w") as fh:
                fh.write(content)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, full)
        self._record(key, tool, path)

    def _record(self, key: str, tool: str, path: str) -> None:
        """Log each physical write outside the workspace, so tests can count duplicated effects."""
        if self.applied_log:
            with open(self.applied_log, "a") as fh:
                fh.write(json.dumps({"key": key, "tool": tool, "path": path}) + "\n")

    @staticmethod
    def _describe(tool: str, path: str) -> str:
        return {"delete_file": f"deleted {path}", "append_file": f"appended to {path}"}.get(tool, f"wrote {path}")

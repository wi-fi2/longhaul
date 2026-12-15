"""Verification gates: check a step against an external signal before the run moves on.

A gate returns a verdict and the evidence for it; the harness decides what a failed gate does
(the agent loop rejects a `finish` whose tests fail and reverts an edit that breaks the syntax).
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class GateResult:
    gate: str
    ok: bool
    detail: str


def exit_code(cmd: list[str], cwd: str | Path, timeout: float = 120, name: str = "exit_code") -> GateResult:
    """Passes when the command exits 0. The detail is the end of its output."""
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return GateResult(name, False, f"timed out after {timeout:.0f}s")
    out = (proc.stdout + proc.stderr).strip()
    return GateResult(name, proc.returncode == 0, out)


def python_syntax(source: str, filename: str = "<file>") -> GateResult:
    try:
        compile(source, filename, "exec")
    except SyntaxError as exc:
        return GateResult("python_syntax", False, f"{filename} line {exc.lineno}: {exc.msg}")
    return GateResult("python_syntax", True, "")


def schema(args: dict, required: dict[str, type]) -> GateResult:
    """Every required key is present with the right type, and nothing else is."""
    problems = [f"missing '{k}'" for k in required if k not in args]
    problems += [f"'{k}' must be {t.__name__}" for k, t in required.items() if k in args and not isinstance(args[k], t)]
    problems += [f"unexpected argument '{k}'" for k in args if k not in required]
    return GateResult("schema", not problems, "; ".join(problems))

"""Crash injection for the recovery tests and the crash benchmark.

A plan names a point and a step: the process dies the first time execution reaches that point at
or after that step. `kill` mode sends SIGKILL to the process (a real `kill -9`); `raise` mode throws
SimulatedCrash, a BaseException no node catches, for fast in-process tests. The environment
variable LONGHAUL_CRASH="point@step" arms a kill in a fresh process.
"""

from __future__ import annotations

import os
import signal

POINTS = ("after_llm", "after_intent", "after_effect", "after_receipt", "after_checkpoint")
ENV = "LONGHAUL_CRASH"

_plan: tuple[str, int, str] | None = None
_seen: dict[str, list[int]] | None = None


class SimulatedCrash(BaseException):
    pass


def arm(point: str, step: int, mode: str = "kill") -> None:
    global _plan
    if point not in POINTS:
        raise ValueError(f"unknown crash point {point!r}; expected one of {POINTS}")
    _plan = (point, step, mode)


def disarm() -> None:
    global _plan
    _plan = None


def arm_from_env() -> None:
    spec = os.environ.get(ENV)
    if spec:
        point, step = spec.split("@")
        arm(point, int(step), "kill")


def record(into: dict[str, list[int]] | None) -> None:
    """Collect the steps at which each point is reached (None stops collecting)."""
    global _seen
    _seen = into


def crashpoint(point: str, step: int) -> None:
    if _seen is not None and step not in _seen.setdefault(point, []):
        _seen[point].append(step)
    if _plan is None or point != _plan[0] or step < _plan[1]:
        return
    mode = _plan[2]
    disarm()
    if mode == "kill":
        os.kill(os.getpid(), signal.SIGKILL)
    raise SimulatedCrash(f"{point}@{step}")

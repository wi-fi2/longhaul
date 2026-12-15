"""Budgets on tokens, wall-clock seconds and agent turns.

Usage lives in the run's state, which is checkpointed every step, so a resumed run continues from
what it had already spent rather than starting a fresh allowance. Seconds count time spent inside
nodes, so time a run sat paused for approval or dead after a crash is not charged.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Budget:
    max_tokens: int | None = None
    max_seconds: float | None = None
    max_turns: int | None = None

    def exhausted(self, tokens: int, seconds: float, turns: int) -> str | None:
        """The name of the first limit reached, or None."""
        if self.max_tokens is not None and tokens >= self.max_tokens:
            return f"tokens ({tokens} of {self.max_tokens})"
        if self.max_seconds is not None and seconds >= self.max_seconds:
            return f"seconds ({seconds:.0f} of {self.max_seconds:.0f})"
        if self.max_turns is not None and turns >= self.max_turns:
            return f"turns ({turns} of {self.max_turns})"
        return None

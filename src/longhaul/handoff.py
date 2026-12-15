"""Context resets with a structured handoff note.

When the conversation passes a token threshold, it is dropped and the agent continues from the
system prompt plus a note built from the run's durable state: the goal, what has been done, which
tests failed on the last run, and the agent's own last stated plan. The note is assembled by code,
not summarised by the model, so it costs no tokens and cannot drift from what actually happened.
"""

from __future__ import annotations

from dataclasses import dataclass

CHARS_PER_TOKEN = 3.0  # code tokenises at roughly 3 characters a token for the Qwen tokenizer


def estimate_tokens(messages: list[dict]) -> int:
    return int(sum(len(m["content"]) for m in messages) / CHARS_PER_TOKEN) + 4 * len(messages)


@dataclass
class HandoffNote:
    goal: str
    done: list[str]
    failing_tests: list[str]
    next_step: str
    resets: int

    def render(self) -> str:
        done = "\n".join(f"- {item}" for item in self.done[-15:]) or "- nothing yet"
        failing = "\n".join(f"- {t}" for t in self.failing_tests[:15]) or "- unknown: tests have not been run since the last change"
        return (f"{self.goal}\n\n"
                f"## Handoff note (context reset {self.resets})\n"
                "Your earlier conversation was cleared to free up context. This note is what you know.\n\n"
                f"Done so far:\n{done}\n\n"
                f"Failing tests at the last run:\n{failing}\n\n"
                f"Your plan before the reset: {self.next_step or '(none stated)'}\n\n"
                "Files may have changed since you last read them: read a file again before editing it.")


def should_reset(messages: list[dict], limit_tokens: int) -> bool:
    return estimate_tokens(messages) > limit_tokens

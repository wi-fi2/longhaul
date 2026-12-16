"""Classify how each study episode ended, from the transcripts the bench saves (runs/ is not committed).

    python experiments/failure_modes.py runs/study results/study.jsonl > results/failure_modes.json

A failed episode is put in the first matching bucket:
  finished_wrong  the agent called finish and it was accepted, but the hidden tests fail
  loop            the last 4 replies were the same tool call with the same arguments
  no_edit         the agent never changed a file (from applied.jsonl, which every write appends to)
  out_of_turns    anything else that ran out of turns (edits made, tests still failing)

The loop rule reads the transcript, and after a handoff reset the transcript holds only the
messages since the last reset, so loops that ended before a reset are not seen.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from longhaul.agent import parse_action


def classify(record: dict, transcript: dict, edits: int) -> str:
    if record["passed"]:
        return "passed"
    if record["status"] == "finished":
        return "finished_wrong"
    calls = [parse_action(m["content"]) for m in transcript["messages"] if m["role"] == "assistant"]
    keys = [json.dumps([c.get("tool"), c.get("args")], sort_keys=True) for c in calls]
    if len(keys) >= 4 and len(set(keys[-4:])) == 1:
        return "loop"
    if edits == 0:
        return "no_edit"
    return "out_of_turns"


def main(runs: Path, results: Path) -> None:
    table: dict[str, Counter] = defaultdict(Counter)
    for line in results.read_text().splitlines():
        r = json.loads(line)
        if "error" in r:
            continue
        run_dir = runs / r["task"] / r["config"] / f"trial{r['trial']}"
        transcript = json.loads((run_dir / "transcript.json").read_text())
        applied = run_dir / "applied.jsonl"
        edits = len(applied.read_text().splitlines()) if applied.exists() else 0
        table[r["config"]][classify(r, transcript, edits)] += 1
    print(json.dumps({c: dict(sorted(v.items())) for c, v in table.items()}, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))

"""The crash-study numbers the README and docs quote, from the committed results files.

    python experiments/analyze_crash.py results/crash_scripted_random.jsonl results/crash_scripted_exhaustive.jsonl \
        results/crash_llm.jsonl > results/crash_analysis.json

For each file and mode: episodes, how many crashed, completed and passed, episodes with a write
applied twice, broken down by crash point (out of the episodes killed at that point) and by the file
the duplicated write touched, whether those episodes still passed, and tokens re-spent.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path


def summarize(records: list[dict]) -> dict:
    out = {}
    for oplog in (True, False):
        rs = [r for r in records if r["oplog"] == oplog]
        if not rs:
            continue
        dup = [r for r in rs if r["duplicated_writes"] > 0]
        by_point = {
            p: f"{sum(r['duplicated_writes'] > 0 for r in rs if r['point'] == p)} of {n}"
            for p, n in sorted(Counter(r["point"] for r in rs).items())
        }
        respent = Counter()
        for r in rs:
            respent[r["point"]] += r["tokens_respent"]
        out["oplog" if oplog else "naive"] = {
            "episodes": len(rs),
            "crashed": sum(r["crashed"] for r in rs),
            "completed": sum(r["completed"] for r in rs),
            "passed": sum(r["passed"] for r in rs),
            "episodes_with_duplicate_write": len(dup),
            "episodes_with_duplicate_changelog_line": sum(r["changelog_duplicates"] > 0 for r in rs),
            "duplicates_by_point": by_point,
            "duplicated_files": dict(Counter(p for r in dup for p in r.get("duplicated_paths", []))),
            "duplicate_episodes_still_passed": sum(r["passed"] for r in dup),
            "tokens_respent": sum(r["tokens_respent"] for r in rs),
            "tokens_respent_mean": round(sum(r["tokens_respent"] for r in rs) / len(rs)),
            "tokens_respent_by_point": {p: v for p, v in sorted(respent.items()) if v},
            "distinct_positions": len({(r["task"], r["point"], r["step"]) for r in rs}),
        }
    return out


def main(paths: list[str]) -> None:
    result = {}
    for path in paths:
        records = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
        result[Path(path).name] = summarize(records)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])

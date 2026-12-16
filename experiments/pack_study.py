"""Pack what the study left in runs/study (not committed) into one small committed file.

    python experiments/pack_study.py runs/study results/study.jsonl results/study_runs.jsonl.gz

One JSON line per episode, gzipped:
  transcript  the agent state the bench saved at the end (transcript.json); after a handoff reset its
              messages start at the last reset
  replies     every model reply of the episode in order, or null where it was not kept: from the
              transcript in `bare` and `gates` (no resets), from the operation log in `full` (it
              memoises every reply); `handoff` ran in memory, so its replies before the last reset are gone
  tools       the tool each act step ran, in order, from the trace (null for a reply without a valid call)
  writes      the physical write log (applied.jsonl): one entry per write that reached the disk

Absolute paths are rewritten (<repo>/ for this repository, <home>/ for the rest of a home directory)
so the file carries none; the rewrite keeps the configuration name in run paths, so it does not make
two configurations look more alike than they were.
"""

from __future__ import annotations

import gzip
import json
import re
import sqlite3
import sys
from pathlib import Path

_REPO = re.compile(r"/(?:Users|home)/[^/\s\"']+/longhaul/")
_HOME = re.compile(r"/(?:Users|home)/[^/\s\"']+/")


def sanitize(value):
    if isinstance(value, str):
        return _HOME.sub("<home>/", _REPO.sub("<repo>/", value))
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, dict):
        return {k: sanitize(v) for k, v in value.items()}
    return value


def _replies_from_oplog(db: Path) -> list[str]:
    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT op_id, result FROM ops WHERE kind = 'llm'").fetchall()
    conn.close()
    rows.sort(key=lambda r: int(r[0][1:].split(":")[0]))  # op ids are s<step>:llm
    return [json.loads(result)["text"] for _, result in rows]


def _tools_from_trace(trace: Path) -> list[str | None]:
    spans = [json.loads(line) for line in trace.read_text().splitlines() if line.strip()]
    spans = sorted((s for s in spans if s["name"] == "execute_tool"), key=lambda s: int(s["startTimeUnixNano"]))
    out = []
    for s in spans:
        attrs = {a["key"]: a["value"] for a in s["attributes"]}
        out.append(attrs.get("gen_ai.tool.name", {}).get("stringValue"))
    return out


def pack(runs: Path, results: Path, out: Path) -> int:
    lines = []
    for line in results.read_text().splitlines():
        r = json.loads(line)
        if "error" in r:
            continue
        run_dir = runs / r["task"] / r["config"] / f"trial{r['trial']}"
        transcript = json.loads((run_dir / "transcript.json").read_text())
        if r["config"] in ("bare", "gates"):
            replies = [m["content"] for m in transcript["messages"] if m["role"] == "assistant"]
        elif (run_dir / "longhaul.db").exists():
            replies = _replies_from_oplog(run_dir / "longhaul.db")
        else:
            replies = None
        if replies is not None and len(replies) != r["turns"]:
            raise SystemExit(f"{run_dir}: {len(replies)} replies for {r['turns']} turns")
        applied = run_dir / "applied.jsonl"
        writes = [json.loads(x) for x in applied.read_text().splitlines()] if applied.exists() else []
        episode = {
            "task": r["task"],
            "config": r["config"],
            "trial": r["trial"],
            "transcript": transcript,
            "replies": replies,
            "tools": _tools_from_trace(run_dir / "trace.jsonl"),
            "writes": writes,
        }
        lines.append(json.dumps(sanitize(episode), sort_keys=True))
    data = ("\n".join(lines) + "\n").encode()
    if _HOME.search(data.decode()):
        raise SystemExit("an absolute path survived the rewrite")
    with open(out, "wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", mtime=0, filename="") as gz:
        gz.write(data)
    return len(lines)


if __name__ == "__main__":
    n = pack(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
    print(f"packed {n} episodes into {sys.argv[3]}")

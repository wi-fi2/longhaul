"""Every derived number in the README's study section, from committed files only.

    python experiments/analyze_study.py results/study.jsonl results/study_runs.jsonl.gz > results/study_analysis.json

Reads the episode records and the packed transcripts (experiments/pack_study.py made them from
runs/study, which is not committed) and computes:

divergence  `bare` and `gates` share the prompt, the tools and the seed of every call, so a pair
            (task, trial) can only drift apart through a gate firing or through noise. For each of
            the 36 pairs: are the transcripts identical; is the first difference a tool observation or
            a model reply; are the model's replies identical throughout; and where the replies do
            differ, what the prompt before the first differing reply looked like (byte-identical,
            identical once pytest timings and object addresses are masked, or changed by a gate).
same_condition
            outcome changes between configurations that behaved identically: `full` vs `handoff`
            (no budget reached, no delete asked for, so nothing the model saw could differ) and
            `bare` vs `gates` in the pairs where no gate fired.
failure_modes
            each failed episode in the first matching bucket:
              finished_wrong  finish was accepted but the hidden tests fail
              loop            the last 4 replies were the same tool call with the same arguments
              no_edit         no write reached the disk (from the write log, which covers the whole episode)
              out_of_turns    anything else that ran out of turns (edits made, tests still failing)
            Loops are read from the episode's full reply history where it was kept (`bare`, `gates`,
            and `full` through its operation log). `handoff` ran in memory, so its replies before the
            last reset are gone: if the last 4 replies are after the last reset the check is exact;
            if not, the trace's tool names decide when they differ, and otherwise the episode is
            counted as `loop_unknown` and listed.
"""

from __future__ import annotations

import gzip
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from longhaul.agent import parse_action
from longhaul.bench.stats import bootstrap_ci

_TIME = re.compile(r"in \d+\.\d+s")
_ADDR = re.compile(r"0x[0-9a-f]+")


def mask(text: str) -> str:
    return _ADDR.sub("0x?", _TIME.sub("in ?s", text))


def load(results: Path, packed: Path) -> tuple[dict, dict]:
    recs = {(r["task"], r["config"], r["trial"]): r for r in map(json.loads, results.read_text().splitlines()) if "error" not in r}
    with gzip.open(packed, "rt") as fh:
        eps = {(e["task"], e["config"], e["trial"]): e for e in map(json.loads, fh)}
    return recs, eps


def _first_diff(a: list[dict], b: list[dict], f=lambda s: s) -> int | None:
    return next((i for i in range(min(len(a), len(b))) if f(a[i]["content"]) != f(b[i]["content"])), None)


def divergence(recs: dict, eps: dict, a_cfg: str = "bare", b_cfg: str = "gates") -> dict:
    out = {
        "pairs": 0,
        "transcripts_identical": 0,
        "first_diff_at_observation": 0,
        "first_diff_at_reply": 0,
        "masked_transcripts_identical": 0,
        "masked_first_diff_at_observation": 0,
        "masked_first_diff_at_reply": 0,
        "replies_identical": 0,
        "replies_differ": 0,
        "replies_differ_after_gate": 0,
        "replies_differ_prompt_byte_identical": 0,
        "replies_differ_prompt_identical_masked": 0,
        "outcome_changes": 0,
        "outcome_changes_replies_identical": 0,
        "divergent_pairs": [],
    }
    for (task, cfg, trial), ea in sorted(eps.items()):
        if cfg != a_cfg or (task, b_cfg, trial) not in eps:
            continue
        eb = eps[(task, b_cfg, trial)]
        ma, mb = ea["transcript"]["messages"], eb["transcript"]["messages"]
        out["pairs"] += 1
        for prefix, f in (("", lambda s: s), ("masked_", mask)):
            i = _first_diff(ma, mb, f)
            if i is None and len(ma) == len(mb):
                out[prefix + "transcripts_identical"] += 1
            else:
                at = i if i is not None else min(len(ma), len(mb))
                role = (ma if i is not None or len(ma) > len(mb) else mb)[at]["role"]
                out[prefix + ("first_diff_at_reply" if role == "assistant" else "first_diff_at_observation")] += 1
        changed = recs[(task, a_cfg, trial)]["passed"] != recs[(task, b_cfg, trial)]["passed"]
        out["outcome_changes"] += changed
        ra, rb = ea["replies"], eb["replies"]
        if ra == rb:
            out["replies_identical"] += 1
            out["outcome_changes_replies_identical"] += changed
            continue
        out["replies_differ"] += 1
        j = next((j for j in range(min(len(ra), len(rb))) if ra[j] != rb[j]), min(len(ra), len(rb)))
        at = [i for i, m in enumerate(ma) if m["role"] == "assistant"][j]
        before_a, before_b = ma[:at], mb[:at]
        if before_a == before_b:
            kind = "prompt_byte_identical"
        elif [mask(m["content"]) for m in before_a] == [mask(m["content"]) for m in before_b]:
            kind = "prompt_identical_masked"
        else:
            kind = "after_gate"
            rejected = ("Observation:\nEdit rejected", "Observation:\nfinish was rejected")
            assert any(m["content"].startswith(rejected) for m in before_b), task
        out["replies_differ_" + kind] += 1
        out["divergent_pairs"].append(
            {"task": task, "trial": trial, "first_differing_reply": j, "prompt_before_it": kind, "outcome_changed": changed}
        )
    return out


def same_condition(recs: dict) -> dict:
    tasks_trials = sorted({(t, k) for t, _, k in recs})
    fh = [(t, k) for t, k in tasks_trials if (t, "full", k) in recs and (t, "handoff", k) in recs]
    fh_changed = [(t, k) for t, k in fh if recs[(t, "full", k)]["passed"] != recs[(t, "handoff", k)]["passed"]]
    no_gate = [(t, k) for t, k in tasks_trials if recs.get((t, "gates", k), {}).get("gate_rejections") == 0 and (t, "bare", k) in recs]
    bg_changed = [(t, k) for t, k in no_gate if recs[(t, "bare", k)]["passed"] != recs[(t, "gates", k)]["passed"]]
    budget_max = max(r["input_tokens"] + r["output_tokens"] for r in recs.values() if r["config"] == "full")
    return {
        "full_vs_handoff": {
            "pairs": len(fh),
            "outcome_changes": len(fh_changed),
            "towards_full": sum(recs[(t, "full", k)]["passed"] for t, k in fh_changed),
            "deletes_requested": sum(recs[(t, "full", k)]["interrupts"] for t, k in fh),
            "max_tokens_in_an_episode": budget_max,
        },
        "bare_vs_gates_no_gate_fired": {"pairs": len(no_gate), "outcome_changes": len(bg_changed)},
        "total": {"pairs": len(fh) + len(no_gate), "outcome_changes": len(fh_changed) + len(bg_changed)},
    }


def paired_costs(recs: dict) -> list[dict]:
    """Mean per-task difference in tokens and turns an episode, with a bootstrap 95% interval over tasks."""
    out = []
    for c, base in (("gates", "bare"), ("handoff", "gates"), ("full", "handoff"), ("full", "bare")):
        row = {"config": c, "baseline": base}
        for name, f in (("tokens", lambda r: r["input_tokens"] + r["output_tokens"]), ("turns", lambda r: r["turns"])):
            per: dict[str, dict[str, list]] = {c: defaultdict(list), base: defaultdict(list)}
            for (task, cfg, _), r in recs.items():
                if cfg in per:
                    per[cfg][task].append(f(r))
            diffs = [mean(per[c][t]) - mean(per[base][t]) for t in sorted(per[c]) if t in per[base]]
            row[name] = [round(x, 2) for x in bootstrap_ci(diffs)]
        out.append(row)
    return out


def episode_time(results: Path) -> dict:
    """Summed episode wall time (not elapsed time: the machine was shared and the run restarted twice).

    The first 12 lines of the results file were kept from before the last restart (docs/study.md).
    """
    lines = [json.loads(x) for x in results.read_text().splitlines()]
    same: dict[tuple, list[float]] = defaultdict(list)  # episodes of one task and trial that ran the same number of turns
    for r in lines:
        same[(r["task"], r["trial"], r["turns"])].append(r["wall_seconds"])
    return {
        "max_wall_ratio_same_task_trial_turns": round(max(max(v) / min(v) for v in same.values() if len(v) > 1), 2),
        "summed_episode_hours": round(sum(r["wall_seconds"] for r in lines) / 3600, 2),
        "summed_episode_hours_after_last_restart": round(sum(r["wall_seconds"] for r in lines[12:]) / 3600, 2),
        "episodes_after_last_restart": len(lines[12:]),
        "tokens_total": sum(r["input_tokens"] + r["output_tokens"] for r in lines),
    }


def _call_key(reply: str) -> str:
    action = parse_action(reply)
    return json.dumps([action.get("tool"), action.get("args")], sort_keys=True)


def loop_verdict(episode: dict) -> bool | None:
    """True/False if the last 4 replies are/are not one repeated call; None if the data cannot say."""
    if episode["replies"] is not None:
        keys = [_call_key(r) for r in episode["replies"]]
        return len(keys) >= 4 and len(set(keys[-4:])) == 1
    since_reset = [_call_key(m["content"]) for m in episode["transcript"]["messages"] if m["role"] == "assistant"]
    if len(since_reset) >= 4:
        return len(set(since_reset[-4:])) == 1
    tools = episode["tools"]
    if len(tools) < 4 or len(set(tools[-4:])) > 1:
        return False
    if since_reset and len(set(since_reset)) > 1:
        return False
    return None


def classify(record: dict, episode: dict) -> str:
    if record["passed"]:
        return "passed"
    if record["status"] == "finished":
        return "finished_wrong"
    loop = loop_verdict(episode)
    if loop:
        return "loop"
    if loop is None:
        return "loop_unknown"
    if not episode["writes"]:
        return "no_edit"
    return "out_of_turns"


def failure_modes(recs: dict, eps: dict) -> dict:
    table: dict[str, Counter] = defaultdict(Counter)
    unknown = []
    for key, r in sorted(recs.items()):
        bucket = classify(r, eps[key])
        table[r["config"]][bucket] += 1
        if bucket == "loop_unknown":
            unknown.append({"task": key[0], "config": key[1], "trial": key[2]})
    turn_limit = sum(1 for r in recs.values() if r["status"] == "turn_limit")
    return {
        "by_config": {c: dict(sorted(table[c].items())) for c in ("bare", "gates", "handoff", "full") if c in table},
        "loop_unknown": unknown,
        "stopped_at_turn_limit": turn_limit,
        "episodes": len(recs),
    }


def main(results: Path, packed: Path) -> None:
    recs, eps = load(results, packed)
    out = {
        "divergence_bare_vs_gates": divergence(recs, eps),
        "same_condition": same_condition(recs),
        "failure_modes": failure_modes(recs, eps),
        "paired_costs": paired_costs(recs),
        "time": episode_time(results),
    }
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))

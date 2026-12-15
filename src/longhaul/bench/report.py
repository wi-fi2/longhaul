"""Turn episode records into the study's numbers: pass^k, pass@1, cost, and paired comparisons."""

from __future__ import annotations

from collections import defaultdict
from statistics import mean

from .stats import bootstrap_ci, mcnemar_exact, pass_hat_k, wilson_interval

LADDER = ["bare", "gates", "handoff", "full"]


def summarize(records: list[dict], k: int | None = None, configs: list[str] | None = None) -> dict:
    ok = [r for r in records if "error" not in r]
    configs = configs or [c for c in LADDER if any(r["config"] == c for r in ok)] + \
        sorted({r["config"] for r in ok} - set(LADDER))
    trials: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for r in ok:
        trials[r["config"]][r["task"]].append(r)
    if k is None:
        k = min((len(v) for c in configs for v in trials[c].values()), default=0)
    # Paired: only tasks that have at least k trials in every configuration.
    tasks = sorted(t for t in set.intersection(*(set(trials[c]) for c in configs)) if all(len(trials[c][t]) >= k for c in configs)) \
        if configs and k else []
    out = {"k": k, "tasks": len(tasks), "episodes": sum(len(trials[c][t][:k]) for c in configs for t in tasks),
           "errors": len(records) - len(ok), "configs": {}, "paired": []}
    per_task: dict[str, dict[str, tuple[float, float]]] = {}
    for c in configs:
        eps = [e for t in tasks for e in trials[c][t][:k]]
        p1 = {t: pass_hat_k(k, sum(e["passed"] for e in trials[c][t][:k]), 1) for t in tasks}
        pk = {t: pass_hat_k(k, sum(e["passed"] for e in trials[c][t][:k]), k) for t in tasks}
        per_task[c] = {t: (p1[t], pk[t]) for t in tasks}
        all_pass = int(sum(pk.values()))
        finished = [e for e in eps if e["status"] == "finished"]
        out["configs"][c] = {
            "pass@1": bootstrap_ci(list(p1.values())),
            "pass^k": (all_pass / len(tasks) if tasks else 0.0, *wilson_interval(all_pass, len(tasks))),
            "pass^j": [mean(pass_hat_k(k, sum(e["passed"] for e in trials[c][t][:k]), j) for t in tasks) if tasks else 0.0
                       for j in range(1, k + 1)],
            "episodes": len(eps),
            "finished": len(finished),
            "finished_but_failed": sum(1 for e in finished if not e["passed"]),
            "tokens_mean": mean(e["input_tokens"] + e["output_tokens"] for e in eps) if eps else 0,
            "turns_mean": mean(e["turns"] for e in eps) if eps else 0,
            "wall_seconds_mean": mean(e["wall_seconds"] for e in eps) if eps else 0,
            "resets_mean": mean(e["resets"] for e in eps) if eps else 0,
            "gate_rejections_mean": mean(e["gate_rejections"] for e in eps) if eps else 0,
            "stop": dict(sorted(_count(e["status"] for e in eps).items())),
        }
    pairs = [(c, configs[0]) for c in configs[1:]] + [(b, a) for a, b in zip(configs[1:], configs[2:])]
    for c, base in pairs:
        d1 = [per_task[c][t][0] - per_task[base][t][0] for t in tasks]
        dk = [per_task[c][t][1] - per_task[base][t][1] for t in tasks]
        better = sum(1 for x in dk if x > 0)
        worse = sum(1 for x in dk if x < 0)
        out["paired"].append({"config": c, "baseline": base, "d_pass@1": bootstrap_ci(d1), "d_pass^k": bootstrap_ci(dk),
                              "tasks_better": better, "tasks_worse": worse, "mcnemar_p": mcnemar_exact(worse, better)})
    return out


def _count(items) -> dict:
    counts: dict = defaultdict(int)
    for item in items:
        counts[item] += 1
    return dict(counts)


def _ci(triple: tuple[float, float, float], pct: bool = True) -> str:
    m, lo, hi = triple
    return f"{m:.2f} [{lo:.2f}, {hi:.2f}]" if not pct else f"{m * 100:.1f}% [{lo * 100:.1f}, {hi * 100:.1f}]"


def render(summary: dict) -> str:
    k = summary["k"]
    lines = [f"{summary['tasks']} tasks x k={k} trials, {summary['episodes']} episodes ({summary['errors']} errored and excluded)", "",
             f"| config | pass^{k} [95% CI] | pass@1 [95% CI] | finished | finished but failed | tokens/episode | turns | resets | "
             "gate rejections | wall s |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for c, s in summary["configs"].items():
        lines.append(f"| {c} | {_ci(s['pass^k'])} | {_ci(s['pass@1'])} | {s['finished']}/{s['episodes']} | "
                     f"{s['finished_but_failed']} | "
                     f"{s['tokens_mean']:,.0f} | {s['turns_mean']:.1f} | {s['resets_mean']:.2f} | {s['gate_rejections_mean']:.2f} | "
                     f"{s['wall_seconds_mean']:.0f} |")
    lines += ["", f"Paired differences across tasks (bootstrap 95% CI; exact McNemar on the pass^{k} flips):", "",
              f"| comparison | Δ pass^{k} | Δ pass@1 | tasks better / worse | McNemar p |", "|---|---|---|---|---|"]
    for p in summary["paired"]:
        lines.append(f"| {p['config']} vs {p['baseline']} | {_ci(p['d_pass^k'])} | {_ci(p['d_pass@1'])} | "
                     f"{p['tasks_better']} / {p['tasks_worse']} | {p['mcnemar_p']:.3f} |")
    lines += ["", f"pass^j for j = 1..{k}:", ""]
    for c, s in summary["configs"].items():
        lines.append(f"- {c}: " + ", ".join(f"{v:.3f}" for v in s["pass^j"]))
    return "\n".join(lines)

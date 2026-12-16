"""Turn episode records into the study's numbers: pass^k, pass@1, cost, and paired comparisons."""

from __future__ import annotations

from collections import defaultdict
from statistics import mean

from .stats import bootstrap_ci, min_tasks_for_significance, pass_hat_k, sign_test, wilson_interval

LADDER = ["bare", "gates", "handoff", "full"]


def summarize(records: list[dict], k: int | None = None, configs: list[str] | None = None) -> dict:
    """pass^k, pass@1 and cost per configuration, and paired comparisons across tasks.

    Every trial of a task is used: with n >= k trials, pass^k is tau-bench's unbiased estimate
    C(c, k) / C(n, k) from c passes, not the all-pass rate of the first k. k defaults to the smallest
    trial count. Only tasks with at least k trials in every configuration are compared.
    """
    ok = [r for r in records if "error" not in r]
    configs = configs or [c for c in LADDER if any(r["config"] == c for r in ok)] + sorted({r["config"] for r in ok} - set(LADDER))
    trials: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for r in ok:
        trials[r["config"]][r["task"]].append(r)
    if k is None:
        k = min((len(v) for c in configs for v in trials[c].values()), default=0)
    tasks = (
        sorted(t for t in set.intersection(*(set(trials[c]) for c in configs)) if all(len(trials[c][t]) >= k for c in configs))
        if configs and k
        else []
    )
    out = {
        "k": k,
        "tasks": len(tasks),
        "episodes": sum(len(trials[c][t]) for c in configs for t in tasks),
        "errors": len(records) - len(ok),
        "configs": {},
        "paired": [],
    }
    per_task: dict[str, dict[str, tuple[float, float]]] = {}
    for c in configs:
        eps = [e for t in tasks for e in trials[c][t]]
        counts = {t: (len(trials[c][t]), sum(e["passed"] for e in trials[c][t])) for t in tasks}
        p1 = {t: pass_hat_k(n, passes, 1) for t, (n, passes) in counts.items()}
        pk = {t: pass_hat_k(n, passes, k) for t, (n, passes) in counts.items()}
        per_task[c] = {t: (p1[t], pk[t]) for t in tasks}
        if all(v in (0.0, 1.0) for v in pk.values()):  # n == k: the all-pass rate, a binomial count over tasks
            all_pass = int(sum(pk.values()))
            pass_k = (all_pass / len(tasks) if tasks else 0.0, *wilson_interval(all_pass, len(tasks)))
        else:
            pass_k = bootstrap_ci(list(pk.values()))
        finished = [e for e in eps if e["status"] == "finished"]
        out["configs"][c] = {
            "pass@1": bootstrap_ci(list(p1.values())),
            "pass^k": pass_k,
            "pass^j": [mean(pass_hat_k(n, passes, j) for n, passes in counts.values()) if tasks else 0.0 for j in range(1, k + 1)],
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
        # pass^k is mostly 0 or 1 per task, so a bootstrap interval on it collapses to a point when no
        # task flips; it is reported as the mean difference with an exact sign test on the tasks that
        # moved (McNemar's test when every task is 0 or 1).
        up1, down1 = sum(1 for x in d1 if x > 0), sum(1 for x in d1 if x < 0)
        upk, downk = sum(1 for x in dk if x > 0), sum(1 for x in dk if x < 0)
        out["paired"].append(
            {
                "config": c,
                "baseline": base,
                "d_pass@1": bootstrap_ci(d1),
                "d_pass@1_tasks_up": up1,
                "d_pass@1_tasks_down": down1,
                "d_pass@1_sign_p": sign_test(down1, up1),
                "d_pass^k": mean(dk) if dk else 0.0,
                "tasks_better": upk,
                "tasks_worse": downk,
                "mcnemar_p": sign_test(downk, upk),
            }
        )
    out["min_detectable_tasks"] = min_tasks_for_significance(len(tasks))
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
    lines = [
        f"{summary['tasks']} tasks x k={k} trials, {summary['episodes']} episodes ({summary['errors']} errored and excluded)",
        "",
        f"| config | pass^{k} [95% CI] | pass@1 [95% CI] | finished | finished but failed | tokens/episode | turns | resets | "
        "gate rejections | wall s |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c, s in summary["configs"].items():
        lines.append(
            f"| {c} | {_ci(s['pass^k'])} | {_ci(s['pass@1'])} | {s['finished']}/{s['episodes']} | "
            f"{s['finished_but_failed']} | "
            f"{s['tokens_mean']:,.0f} | {s['turns_mean']:.1f} | {s['resets_mean']:.2f} | {s['gate_rejections_mean']:.2f} | "
            f"{s['wall_seconds_mean']:.0f} |"
        )
    lines += [
        "",
        f"Paired differences across tasks: pass@1 with a bootstrap 95% CI and an exact sign test on the tasks whose "
        f"pass rate moved; pass^{k} as the mean difference with an exact sign test (McNemar) on the tasks that flipped:",
        "",
        f"| comparison | Δ pass@1 | pass@1 tasks up / down | sign test p | Δ pass^{k} | pass^{k} tasks up / down | McNemar p |",
        "|---|---|---|---|---|---|---|",
    ]
    for p in summary["paired"]:
        lines.append(
            f"| {p['config']} vs {p['baseline']} | {_ci(p['d_pass@1'])} | "
            f"{p['d_pass@1_tasks_up']} / {p['d_pass@1_tasks_down']} | {p['d_pass@1_sign_p']:.3f} | "
            f"{p['d_pass^k'] * 100:+.1f} | {p['tasks_better']} / {p['tasks_worse']} | {p['mcnemar_p']:.3f} |"
        )
    m = summary.get("min_detectable_tasks")
    if m:
        lines += [
            "",
            f"With {summary['tasks']} tasks a sign test reaches p < 0.05 only if at least {m} tasks move, all in the same direction.",
        ]
    lines += ["", f"pass^j for j = 1..{k}:", ""]
    for c, s in summary["configs"].items():
        lines.append(f"- {c}: " + ", ".join(f"{v:.3f}" for v in s["pass^j"]))
    return "\n".join(lines)

"""longhaul command line: tasks, run, resume, bench, crash, report, trace."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections import Counter
from pathlib import Path

from . import crash, manifest


def _llm(args: argparse.Namespace) -> dict:
    if args.agent != "llm":
        return {}
    llm = {"base_url": args.base_url, "model": args.model, "temperature": args.temperature}
    if args.api_key_env:
        llm["api_key_env"] = args.api_key_env
    return llm


def _agent_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--agent", choices=["scripted", "llm"], default="scripted", help="scripted needs no model or key")
    p.add_argument("--model", default="longhaul-qwen2.5-coder-7b")
    p.add_argument("--base-url", default="http://localhost:11434/v1", help="any OpenAI-compatible endpoint")
    p.add_argument("--api-key-env", default=None, help="name of the environment variable holding the key")
    p.add_argument("--temperature", type=float, default=0.7)
    p.add_argument("--model-digest", help="stop at launch unless the Ollama model's manifest or weights digest starts with this")


def _report_result(result, run_dir: Path) -> int:
    s = result.state
    print(
        f"run {result.run_id}: {result.status} (agent: {s.status}{', ' + s.stop_reason if s.stop_reason else ''}) "
        f"after {s.turns} turns, {s.input_tokens + s.output_tokens:,} tokens, {s.resets} context resets, "
        f"{s.gate_rejections} gate rejections"
    )
    if result.status == "interrupted":
        print(f"waiting for approval: {json.dumps(result.interrupt)}")
        print(f"  longhaul resume --dir {run_dir} --approve    (or --reject)")
        return 3
    from .bench.tasks import score

    passed, detail = score(run_dir / "workspace")
    print(f"hidden tests: {'pass' if passed else 'FAIL'} ({detail})")
    return 0 if passed else 1


def _drive(session_or_dir, result, run_dir: Path, auto: bool):
    from .bench.runner import approve_outside_code
    from .runs import resume

    while auto and result.status == "interrupted":
        answer = approve_outside_code(result.interrupt)
        print(f"auto-{'approved' if answer['approve'] else 'declined'}: {json.dumps(result.interrupt)}")
        result = session_or_dir.resume(result.run_id, answer) if session_or_dir else resume(run_dir, result.run_id, answer)
    return result


def cmd_tasks(args: argparse.Namespace) -> int:
    from .bench.tasks import task_from_id

    if args.show:
        task = task_from_id(args.show)
        print(f"{task.id}: {', '.join(task.bugs)}\n\n{task.issue()}")
        return 0
    for i in range(args.n):
        task = task_from_id(f"{args.seed}-{i:03d}" + (f"-b{args.bugs.replace('-', '')}" if args.bugs != "2-4" else ""))
        noun = "bug" if len(task.bugs) == 1 else "bugs"
        print(f"{task.id}  {len(task.bugs)} {noun}  {', '.join(task.bugs)}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from .runs import RunSpec, Session

    if args.spec:
        spec = RunSpec(**json.loads(Path(args.spec).read_text()))
    else:
        spec = RunSpec(
            task=args.task,
            config=args.config,
            agent=args.agent,
            seed=args.seed,
            llm=_llm(args),
            features={"oplog": False} if args.no_oplog else {},
            script={"changelog": args.changelog, "cleanup": args.cleanup},
        )
    run_dir = Path(args.dir)
    session = Session.create(spec, run_dir)
    result = _drive(session, session.start(args.run_id), run_dir, args.auto_approve)
    return _report_result(result, run_dir)


def cmd_resume(args: argparse.Namespace) -> int:
    from .runs import resume

    run_dir = Path(args.dir)
    if args.approve or args.reject:
        result = resume(run_dir, args.run_id, {"approve": bool(args.approve)})
    else:
        result = resume(run_dir, args.run_id)
    return _report_result(_drive(None, result, run_dir, args.auto_approve), run_dir)


def _task_ids(args: argparse.Namespace) -> list[str]:
    if args.task_ids:
        return args.task_ids.split(",")
    suffix = f"-b{args.bugs.replace('-', '')}" if args.bugs != "2-4" else ""
    return [f"{args.seed}-{i:03d}{suffix}" for i in range(args.start, args.start + args.tasks)]


def cmd_bench(args: argparse.Namespace) -> int:
    from .bench.report import render, summarize
    from .bench.runner import read_results, run_bench
    from .runs import RunSpec

    out = Path(args.out)
    base = RunSpec(task="", agent=args.agent, llm=_llm(args), seed=args.trial_seed)
    tasks = _task_ids(args)
    manifest.launch(
        "bench",
        dataclasses.asdict(base),
        {"tasks": tasks, "configs": args.configs.split(","), "k": args.k, "trial_seed": args.trial_seed, "workers": args.workers},
        out,
        args.model_digest,
    )
    run_bench(
        tasks, args.configs.split(","), args.k, base, out, Path(args.runs_dir), workers=args.workers, keep_runs=not args.discard_runs
    )
    print(render(summarize(read_results(out), k=args.k, configs=args.configs.split(","))))
    return 0


def cmd_crash(args: argparse.Namespace) -> int:
    from .bench.crash import crash_episode, plan_crashes, reference_steps
    from .bench.runner import read_results
    from .runs import RunSpec

    out, root = Path(args.out), Path(args.runs_dir)
    # Episodes already in the results file are skipped, keyed by their replicate index as well as the
    # crash position: two random draws can land on the same (point, step), and both are kept.
    done = {(r["task"], r["oplog"], r.get("replicate"), r["point"], r["step"]) for r in read_results(out)}
    # The scripted agent's plan grows with the bug count, so it gets room past the study's turn cap.
    settings = {"max_turns": 40} if args.agent == "scripted" else {}
    tasks = _task_ids(args)
    manifest.launch(
        "crash",
        dataclasses.asdict(RunSpec(task="", agent=args.agent, llm=_llm(args), settings=settings)),
        {"tasks": tasks, "crashes": args.crashes, "exhaustive": args.exhaustive, "modes": args.modes, "seed": args.seed},
        out,
        args.model_digest,
    )
    for task in tasks:
        base = RunSpec(task=task, config="full", agent=args.agent, llm=_llm(args), script={"changelog": True}, settings=settings)
        seen = reference_steps(base, root / task / "reference")
        plan = (
            [(p, s) for p, steps in sorted(seen.items()) for s in sorted(steps)]
            if args.exhaustive
            else plan_crashes(seen, args.crashes, seed=f"{args.seed}:{task}")
        )
        for n, (point, step) in enumerate(plan):
            for mode in args.modes.split(","):
                spec = dataclasses.replace(base, features={"oplog": mode == "oplog"})
                if (task, mode == "oplog", n, point, step) in done:
                    continue
                record = {**crash_episode(spec, root / task / f"{mode}-{n}", point, step), "replicate": n}
                with open(out, "a") as fh:
                    fh.write(json.dumps(record) + "\n")
                print(
                    f"{task} {mode:5s} {point}@{step}: crashed={record['crashed']} completed={record['completed']} "
                    f"dup_writes={record['duplicated_writes']} changelog_dups={record['changelog_duplicates']} "
                    f"respent={record['tokens_respent']}"
                )
    return cmd_crash_report(read_results(out))


def cmd_crash_report(records: list[dict]) -> int:
    for oplog in (True, False):
        rs = [r for r in records if r["oplog"] == oplog and r["crashed"]]
        if not rs:
            continue
        print(f"\n{'with the operation log' if oplog else 'naive resume (no operation log)'}: {len(rs)} crashed episodes")
        print(f"  completed after resume: {sum(r['completed'] for r in rs)}/{len(rs)}")
        print(
            f"  episodes with a duplicated write: {sum(r['duplicated_writes'] > 0 for r in rs)}; "
            f"with a duplicated changelog line: {sum(r['changelog_duplicates'] > 0 for r in rs)}"
        )
        dup_paths = Counter(p for r in rs for p in r.get("duplicated_paths", []))
        if dup_paths:
            print(
                f"  files written twice: {dict(dup_paths)}; episodes with one that still passed: "
                f"{sum(r['passed'] for r in rs if r['duplicated_writes'])}"
            )
        print(
            f"  tokens re-spent: total {sum(r['tokens_respent'] for r in rs):,}, "
            f"mean {sum(r['tokens_respent'] for r in rs) / len(rs):,.0f} per episode"
        )
        print(f"  crash points: {dict(Counter(r['point'] for r in rs))}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from .bench.report import render, summarize
    from .bench.runner import read_results

    records = [r for path in args.results for r in read_results(Path(path))]
    if records and "oplog" in records[0]:
        return cmd_crash_report(records)
    summary = summarize(records, k=args.k, configs=args.configs.split(",") if args.configs else None)
    if args.json:
        Path(args.json).write_text(json.dumps(summary, indent=2) + "\n")
    print(render(summary))
    return 0


def cmd_trace(args: argparse.Namespace) -> int:
    from .trace import attr, read_spans, to_otlp

    spans = read_spans(Path(args.dir) / "trace.jsonl")
    if args.otlp:
        print(json.dumps(to_otlp(spans)))
        return 0
    for s in spans:
        ms = (int(s["endTimeUnixNano"]) - int(s["startTimeUnixNano"])) / 1e6
        extra = attr(s, "gen_ai.tool.name") or attr(s, "longhaul.node") or ""
        tokens = attr(s, "gen_ai.usage.input_tokens")
        usage = f"  {tokens} in / {attr(s, 'gen_ai.usage.output_tokens')} out" if tokens else ""
        print(f"{s['name']:14s} {extra!s:16s} {ms:9.1f} ms{usage}")
    return 0


def main(argv: list[str] | None = None) -> int:
    crash.arm_from_env()
    parser = argparse.ArgumentParser(prog="longhaul", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("tasks", help="list benchmark tasks or show one")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--n", type=int, default=10)
    p.add_argument("--bugs", default="2-4", help="bug count range, e.g. 1-3")
    p.add_argument("--show", help="a task id, e.g. 0-003")
    p.set_defaults(fn=cmd_tasks)

    p = sub.add_parser("run", help="run the agent on one task")
    p.add_argument("--task", default="0-000")
    p.add_argument("--dir", required=True, help="run directory (workspace, database, trace)")
    p.add_argument("--config", default="full", choices=["bare", "gates", "handoff", "full"])
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--run-id")
    p.add_argument("--spec", help="a RunSpec as JSON (overrides the other options)")
    p.add_argument("--changelog", action="store_true", help="scripted agent: log each fix in CHANGELOG.md")
    p.add_argument("--cleanup", action="store_true", help="scripted agent: delete notes/scratch.txt (needs approval)")
    p.add_argument("--no-oplog", action="store_true", help="durable checkpoints without the operation log")
    p.add_argument("--auto-approve", action="store_true", help="approve deletes outside shop/ and tests/ without asking")
    _agent_args(p)
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("resume", help="resume a run from its last checkpoint")
    p.add_argument("--dir", required=True)
    p.add_argument("--run-id")
    p.add_argument("--approve", action="store_true")
    p.add_argument("--reject", action="store_true")
    p.add_argument("--auto-approve", action="store_true")
    p.set_defaults(fn=cmd_resume)

    for name, fn in (("bench", cmd_bench), ("crash", cmd_crash)):
        p = sub.add_parser(name, help="run the configuration study" if name == "bench" else "run the crash study")
        p.add_argument("--seed", type=int, default=0, help="task seed")
        p.add_argument("--tasks", type=int, default=10)
        p.add_argument("--start", type=int, default=0)
        p.add_argument("--task-ids", help="comma-separated ids instead of --seed/--tasks")
        p.add_argument("--bugs", default="2-4")
        p.add_argument("--out", required=True, help="results JSONL (appended; finished episodes are skipped)")
        p.add_argument("--runs-dir", default="runs")
        _agent_args(p)
        if name == "bench":
            p.add_argument("--configs", default="bare,gates,handoff,full")
            p.add_argument("--k", type=int, default=3)
            p.add_argument("--trial-seed", type=int, default=0)
            p.add_argument("--workers", type=int, default=1)
            p.add_argument("--discard-runs", action="store_true")
        else:
            p.add_argument("--crashes", type=int, default=3, help="crashes per task (each a separate episode)")
            p.add_argument("--modes", default="oplog,naive")
            p.add_argument("--exhaustive", action="store_true", help="every crash point at every step it is reached")
        p.set_defaults(fn=fn)

    p = sub.add_parser("report", help="summarise results JSONL files")
    p.add_argument("results", nargs="+")
    p.add_argument("--k", type=int)
    p.add_argument("--configs")
    p.add_argument("--json", help="also write the summary as JSON")
    p.set_defaults(fn=cmd_report)

    p = sub.add_parser("trace", help="show a run's spans, or export them as OTLP/JSON")
    p.add_argument("--dir", required=True)
    p.add_argument("--otlp", action="store_true")
    p.set_defaults(fn=cmd_trace)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())

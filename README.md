# longhaul

Live site: [wi-fi2.github.io/longhaul](https://wi-fi2.github.io/longhaul/)

**A small, durable harness for long-running coding agents, and a controlled study of how much the
harness matters.** The model is held fixed; only the harness changes.

The harness is a typed state graph with a SQLite checkpoint after every step, verification gates,
context resets with a structured handoff note, budgets that survive a restart, human-approval
interrupts, OpenTelemetry-shaped traces, and an operation log that keeps a crash from repeating a
side effect. Every one of those can be switched off, because the point of the repo is to measure
them.

**What the study found** (Qwen2.5-Coder-7B on a laptop, 12 tasks x 3 trials x 4 harness
configurations, 144 episodes, details in [docs/study.md](docs/study.md)):

- **pass^3 did not move.** Every configuration, from a bare ReAct loop to the full harness, passed
  all three trials on 1 of 12 tasks (8.3%, 95% CI 1.5-35.4).
- **pass@1 rose from 25.0% to 33.3%, which cannot be told from noise.** That is +8.3 points
  (paired CI 0.0 to +16.7): 3 tasks went up and none went down, and an exact sign test gives
  p = 0.25. With 12 tasks, a sign test needs at least 6 tasks to move, all the same way, before
  p < 0.05. An A/A comparison shows how large the noise is. `handoff` and `full` are behaviourally
  identical configurations here (no budget was reached, no delete was asked for, nothing crashed),
  and 2 of their 36 paired episodes still changed outcome.
- **The full harness used 4,264 fewer tokens an episode (-14.8%), and the interval excludes zero**
  (-6,756 to -2,323). Part of the drop is the handoff doing its job: resetting to a short note
  replaces a long history. Part is drift. The A/A step from `handoff` to `full` accounts for -1,916
  of the -4,264, and its own interval includes zero (-5,188 to +468).
- **No write was applied twice with the operation log.** This held across 367 `SIGKILL`-and-resume
  runs of a scripted agent with a single writer. The kills were at 5 named crash points: random
  positions on 30 tasks, plus every point at every step of 3 tasks. With the same checkpoints and no
  operation log, 36 of the same 367 crashes applied a write twice. 33 of those were an injected,
  non-idempotent `CHANGELOG.md` append that the scorer ignores. The other 3 inserted a code line a
  second time, and their tests still passed. The guarantee comes from compare-and-swap file writes
  plus the intent/receipt log. The idempotency key is recorded but not checked.

```mermaid
flowchart LR
    subgraph graph["state graph (graph.py)"]
        T[think<br/>model call] --> A[act<br/>tool call]
        A -->|context over limit| H[handoff<br/>reset + note]
        H --> T
        A --> T
        A -->|finish passed the gate| E([end])
    end
    T -. memo .-> L[(operation log)]
    A -. intent / receipt .-> L
    A -->|destructive tool| I{{interrupt:<br/>wait for a human}}
    A --> G[gates<br/>syntax, pytest]
    graph -->|every step| C[(SQLite checkpoints)]
    graph --> S[[trace.jsonl<br/>OTLP spans]]
    B[budget<br/>tokens, seconds] -.-> T
```

## Try it in a minute

The repo ships a scripted agent that needs no model and no key, so everything below runs offline.

```bash
pip install -e ".[dev]"

longhaul tasks --n 3                                  # seeded repo-repair tasks: 2-4 bugs in different files
longhaul run --task 0-004 --dir /tmp/lh --cleanup     # the scripted agent fixes the bugs, then asks to delete a file
# run 3f53b79f9e83: interrupted ... waiting for approval: {"tool": "delete_file", "args": {"path": "notes/scratch.txt"}, ...}
longhaul resume --dir /tmp/lh --approve               # a fresh process picks the run up from its checkpoint
# hidden tests: pass (55 passed)
longhaul trace --dir /tmp/lh | tail -3                # the run's spans

longhaul crash --tasks 3 --crashes 4 --out /tmp/crash.jsonl --runs-dir /tmp/crash
# kills runs with SIGKILL at random points, resumes them, and counts duplicated writes
```

With a model (any OpenAI-compatible endpoint; the study used Ollama):

> **Warning:** the agent's `run_tests` tool and the scorer run pytest on code the model wrote. That
> code runs on your machine with your Python interpreter and no sandbox. Run model experiments in a
> throwaway VM or container.

```bash
longhaul run --task 0-004 --dir /tmp/lh2 --agent llm --model longhaul-qwen2.5-coder-7b
longhaul bench --agent llm --tasks 20 --k 3 --configs bare,gates,handoff,full --out results.jsonl
longhaul report results.jsonl
```

## What is in it

| Module | What it does | Lines |
|---|---|---|
| `graph.py` | typed dataclass state, nodes, conditional edges, step and cycle limits, interrupts | 200 |
| `checkpoint.py` | SQLite (WAL, `synchronous=FULL`): one row per step, run status, the operation log | 182 |
| `effects.py` | the operation log: intent before a side effect, receipt after, replay on resume | 122 |
| `gates.py` | verdicts from external signals: exit code, Python syntax, argument schema | 44 |
| `handoff.py` | context reset at a token threshold, continued from a structured note | 43 |
| `budget.py` | token, wall-clock and turn budgets kept in the checkpointed state | 27 |
| `trace.py` | OpenTelemetry-shaped spans to JSONL, exportable as an OTLP request | 127 |
| `agent.py` | the coding agent as a graph, every feature behind a switch | 329 |
| `tools.py` | workspace tools; writes as compare-and-swap plans | 236 |
| `manifest.py` | a launch record: settings, server version, model digests, checked against `--model-digest` | 123 |
| `bench/` | task generator, episode runner, crash study, pass^k statistics | 763, plus the 577-line task package |

The package has no runtime dependencies (pytest is needed to run the agent's tests and score
tasks). The model client speaks the OpenAI chat API through `urllib`.

## The parts that matter

### Checkpoints and interrupts, with LangGraph's semantics

The graph checkpoints the whole state after every node, with the name of the next node, in one
SQLite transaction. A run killed at any instruction resumes from the last committed step. A node
can call `ctx.interrupt(payload)`: the run is saved as interrupted, and `resume(run_id, answer)`
runs that node again from its start, where `interrupt()` now returns the answer. That is exactly
how LangGraph's `interrupt()` and `Command(resume=...)` behave, on purpose, so what is measured here
carries over to a harness built on LangGraph. The answer is stored before the node re-runs, so a
crash while acting on an approval does not ask the human twice.

**Why not LangGraph?** Because this is a measuring instrument. Every knob has to be switchable,
including the ones a framework treats as given (checkpointing itself, how a side effect is
recorded, what happens at the context limit), and the whole thing has to be small enough to read
in an afternoon and to kill at every line in a test.

### Side effects across a crash

The dangerous moment is after a tool's effect is committed and before the checkpoint that records
it. A naive resume runs the step again, and the effect happens twice. The operation log closes
that window:

1. Before a tool with side effects runs, its **intent** is committed: an operation id (the graph
   step plus the tool, so a resumed run asks for the same id), the arguments, and the **plan** the
   tool will carry out.
2. The tool applies the plan, and is given an idempotency key derived from the operation id.
3. Its **receipt** is committed.

On resume, a receipt means the effect happened: the recorded result is returned and the tool is
not called. An intent without a receipt means the effect may or may not have happened, so the tool
is called again **with the same plan and the same key**.

**The contract a tool must meet:** applying the same plan twice with the same key has the effect of
applying it once. The file tools meet it by compare-and-swap. A plan holds the file's hash before
and after the edit, plus the new content. Applying it to a file already in its "after" state does
nothing, and applying it to a file in neither state refuses. The file tools receive the key but do
not check it; the key only goes into the write log. Compare-and-swap alone makes a retried plan a
no-op, so the crash results below rest on compare-and-swap plus the log, not on the key. An HTTP
tool would meet the contract by sending the key as an `Idempotency-Key` header to a server that
honours it. None ships here. A tool that cannot meet the
contract should not be retried automatically; mark it destructive so a human decides.

Model calls go through the same log without the intent step: the reply is stored, and a resumed
run reuses it instead of paying for it again.

### Gates

A gate checks a step against something outside the model. The agent uses two: an edit that would
leave a Python file with a syntax error is refused before it touches the disk (the file is
unchanged and the agent is told why), and `finish` is refused while the visible tests fail, with
the failures shown. Gates are deliberately cheap and external: they never ask a model.

### Handoff

When the conversation passes the context limit, it is dropped and the agent continues from the
system prompt plus a note: the goal, what has been done (each edit as a one-line diff), the tests
that failed at the last run, and the agent's own last stated plan. The note is assembled by code
from the run's state, so it costs no tokens and cannot drift from what happened. Without handoff,
the agent works within the same limit by dropping its oldest turns.

### Budgets, interrupts, traces

Token and wall-clock usage live in the checkpointed state, so a resumed run continues from what it
had spent; seconds count time inside nodes, so a run paused for approval is not charged. Deleting
a file pauses the run for a human (`longhaul resume --approve` or `--reject`). Spans follow the
OTLP/JSON field layout and the `gen_ai.*` semantic conventions, one per line, flushed as each span
ends; `longhaul trace --otlp` wraps them in an export request a collector accepts. A model call's
span is closed the moment the reply arrives, so the tokens of a call lost to a crash still reach
the trace, which is how the crash study counts tokens spent twice.

## The benchmark

`bench/library/` is a small, correct Python package (`shop`: money, pricing, carts, inventory,
durations, text and CSV export; seven modules that import each other) with visible tests and a
separate set of hidden tests. `bench/bugs.py` lists 29 bugs, each an exact snippet swapped for a
broken one (an off-by-one, a reversed sort, tax before the coupon, a lost `strip`, a missing
zero-pad...) with the symptom a user would report. A task is a pure function of `(seed, index)`: it
draws 2-4 bugs (or a range given in the id, such as `9-004-b12` for 1-2) from different files.

The agent sees the broken package, the visible tests and an issue listing the symptoms. A task is
solved when the pristine visible tests and the hidden tests all pass against the agent's `shop/` in
a fresh directory. No Docker: tasks run in temporary directories with the interpreter running
longhaul. The test suite checks that every bug is caught by a visible test and by the scorer, and
that the pristine package passes everything.

Bugs are spread across files on purpose: a wrong rounding helper in `money.py` makes cart tests
fail, so the agent has to trace a symptom to another file.

## Results

### Does the harness matter? (the study)

One pinned open-weight model (Qwen2.5-Coder-7B-Instruct, Q4_K_M, Ollama on an M1 with 16 GB, $0),
12 generated tasks with one or two bugs each, 3 trials per task and configuration, 16 turns,
a 4,000-token context limit. Each configuration adds to the one before.

| config | pass^3 [95% CI] | pass@1 [95% CI] | tokens/episode | turns |
|---|---|---|---|---|
| `bare`: ReAct loop, oldest turns dropped at the limit | 8.3% [1.5, 35.4] | 25.0% [8.3, 44.4] | 28,756 | 14.3 |
| `gates`: + syntax gate on edits, test gate on `finish` | 8.3% [1.5, 35.4] | 27.8% [11.1, 44.4] | 27,966 | 14.0 |
| `handoff`: + reset to a structured note at the limit | 8.3% [1.5, 35.4] | 27.8% [11.1, 47.2] | 26,408 | 14.5 |
| `full`: + budgets, delete approval, operation log, SQLite checkpoints | 8.3% [1.5, 35.4] | 33.3% [13.9, 52.8] | 24,492 | 13.5 |

Paired by task, `full` vs `bare`:
- pass^3: +0.0. No task changed between "all three pass" and not (exact McNemar p = 1).
- pass@1: +8.3 points [0.0, +16.7]. 3 tasks up, 0 down (exact sign test p = 0.25).
- tokens: -4,264 an episode [-6,756, -2,323].

With 12 tasks, a sign test reaches p < 0.05 only if at least 6 tasks move, all in the same direction.

**This is a null result, and the noise is the finding.** Between `handoff` and `full`, nothing the
model saw could differ: no budget was reached, no delete was asked for, and the durable path returns
the same observations. That makes it an A/A comparison of two behaviourally identical
configurations. Even so, 2 of 36 paired episodes changed outcome, and tokens fell by 1,916 an
episode [-5,188, +468]. Between `bare` and `gates`, a gate fired in only 3 of 36 episodes, and all
three outcome changes were in pairs where none fired.

`bare` and `gates` share every prompt and every seed, so their 36 pairs show where the drift comes
from:
- In 24 pairs, the model's replies were byte-identical from the first turn to the last. Pytest's
  run times in the observations differed, but that did not change what the model said.
- In the other 12, the replies diverged. 1 diverged after a gate rejected an edit. The other 11
  diverged at a turn whose prompt matched up to pytest timings and object addresses, and in 3 of
  those the prompt was byte-identical. So the server's seeded sampling was not reproducible.

All three bare/gates outcome changes were among those 11. A harness comparison on 12 tasks needs a
deterministic server, or many more trials, before it can see effects of a few episodes.
`experiments/analyze_study.py` recomputes these counts from the committed transcripts
(`results/study_runs.jsonl.gz`).

Most failures were running out of turns: 109 of 144 episodes stopped at 16 turns. Four tasks were
never solved. Per-task grids, failure modes and the full method are in
[docs/study.md](docs/study.md); raw records are in `results/study.jsonl`.

### Crash recovery (the secondary result)

Runs killed with `SIGKILL`, resumed from disk until they finish. The scripted agent logs each fix in
CHANGELOG.md, a non-idempotent append, so a repeated write is visible. **oplog** is checkpoints plus
the operation log; **naive** is the same checkpoints with writes applied directly.

| study | mode | completed | runs with a write applied twice | tokens re-spent |
|---|---|---|---|---|
| random: 30 tasks x 4 crashes | oplog | 120/120 | 0 | 69,752 |
| | naive | 120/120 | 14 (11 changelog, 3 code) | 99,646 |
| exhaustive: 3 tasks, every point x step | oplog | 247/247 | 0 | 108,086 |
| | naive | 247/247 | 22 (all changelog) | 216,172 |

What this covers: one process writing to its own workspace, killed at five named points around
each step (after a model reply, after a write's intent, after the write, after its receipt, after
the checkpoint). A test in the suite also kills the process at random moments on a timer, at no
named point. Concurrent writers and crashes inside SQLite or the filesystem are not tested.

With the operation log, the only re-spent tokens are model calls whose reply arrived but whose
receipt was not yet committed. Scripted-agent token counts are estimates (characters / 3). Naive
runs still "complete" because the scorer checks `shop/` and not the changelog. The 3 code
duplicates were one crash position (right after the write at step 10) hit on two tasks, one of
them twice. Each re-ran an edit that inserts `total = self.total()` in `Cart.checkout`, leaving the
line there twice, and the hidden tests still passed.

With the study's model (3 tasks x 2 random crashes, 12 episodes): oplog 6/6 completed with 0 tokens
re-spent; naive 5/6, 2,520 tokens re-spent. In the naive failure, the resumed step re-ran an edit
that had already been applied, the model was told the text was not found, and it spent its remaining
turns retrying a fix that was already in place. Too few runs for a rate; see
[docs/study.md](docs/study.md#crash-study).

## Limits

- 12 tasks and 3 trials: a pass^3 interval is about 35 points wide, and a sign test needs 6 of 12
  tasks to move the same way before p < 0.05. The plan asked for 20-40 tasks; this is what completed
  on a shared laptop GPU (11.4 hours of summed episode time for 144 episodes).
- One 7B model near its floor on these tasks (pass@1 25-33%). The gates fired in 3-5 episodes a
  configuration, the budgets and the delete approval never, so `full` measures what the durable
  machinery costs when idle, not what it buys.
- Tool observations and the server were not deterministic. Pytest output is now normalised by
  default (timings stripped, addresses masked), but the committed study predates that. The study
  also predates the launch manifest: `experiments/Modelfile` names a tag and records the digests it
  resolved to, but the digest was not checked at launch.
- Another project shared the GPU (and for a while the Ollama server); the run was restarted twice,
  and wall times are not comparable.
- Synthetic one-snippet bugs in a 577-line package. No sandbox: model-written code runs on the host.
  The scorer ignores the changelog.
- The 4,000-token context limit is set below the model's 8k window so that resets happen at all.

More in [docs/study.md](docs/study.md#limits).

## Related work

- **[LangGraph](https://github.com/langchain-ai/langgraph)** is the reference for the graph,
  checkpoint and interrupt semantics here: checkpoints per super-step, `interrupt()` re-running the
  node on resume, pending writes kept when a step fails. Its durable-execution guidance is to wrap
  side effects in tasks so a resume does not repeat them; the operation log is that idea with an
  explicit idempotency contract and a test that kills the process at every point to check it.
- **[OpenHands](https://github.com/All-Hands-AI/OpenHands)** runs coding agents over an event
  stream with pluggable context condensers. longhaul has exactly one context strategy, on purpose.
- **SWE-agent** (Yang et al., 2024, "Agent-Computer Interfaces Enable Automated Software
  Engineering") showed that the tool interface moves results as much as the model does; its editor
  refuses edits that fail a linter, which is this repo's syntax gate.
- **tau-bench** (Yao et al., 2024) introduced pass^k: the chance that k independent trials of the
  same task all succeed, the reliability number an operator cares about. `bench/stats.py` uses its
  unbiased estimator.
- Anthropic's engineering posts on building agents and on harnesses for long-running agents
  (progress notes carried across context windows, verification before declaring done) describe
  the practices that the gates and handoff configurations test in isolation.
- Durable-execution engines (Temporal and others) and payment APIs with idempotency keys are where
  the intent/receipt/idempotency-key pattern comes from.

## Development

```bash
pip install -e ".[dev]"
pytest -q && ruff check . && ruff format --check .

# every number in the study and crash sections, recomputed from committed files
python experiments/analyze_study.py results/study.jsonl results/study_runs.jsonl.gz | diff - results/study_analysis.json
python experiments/analyze_crash.py results/crash_scripted_random.jsonl results/crash_scripted_exhaustive.jsonl \
  results/crash_llm.jsonl | diff - results/crash_analysis.json
```

The suite includes the crash sweep: a reference run records every step at which each crash point
is reached, then the run is killed at each of them in turn, resumed in a fresh session from disk,
and compared with the reference (same files, no write applied twice, same turn count). Two of the
crashes are a real `kill -9` of a subprocess, and another test sends `kill -9` after random delays,
at no named crash point, then restarts or resumes the run the way a supervisor would.

MIT licence.

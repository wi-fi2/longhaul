# The study: how much does the harness matter?

## Question

Holding the model, the prompt, the tools, the turn limit and the context window fixed, how much do
the harness features move the chance that a coding agent fixes a task reliably, measured as pass^k?

## Method

**Model.** Qwen2.5-Coder-7B-Instruct, Q4_K_M, served by Ollama 0.5.7 on an Apple M1 with 16 GB, one
request at a time, 8k context (`experiments/Modelfile` pins the weights by digest). Temperature 0.7,
top-p 0.8, at most 512 output tokens a reply. The sampling seed of each call is
`trial * 1000 + turn`, meant to make a trial reproducible and the k trials of a task differ.
The four configurations use the same seeds, so within a trial they would share a trajectory until a
feature first changes what the model sees, if the tools and the server were deterministic. They
were not, which turned out to matter more than anything else in the study (see "Noise").
Compute cost: $0.

**Tasks.** 12 tasks from the bundled generator, seed 1, indexes 0-11, one or two bugs each
(`longhaul tasks --seed 1 --n 12 --bugs 1-2` lists them). A task is solved when the pristine visible
tests and the hidden tests pass against the agent's `shop/` package.

**Configurations.** Each adds to the one before:

| config | adds |
|---|---|
| `bare` | a ReAct loop: one tool call per reply, every observation appended; past the context limit the oldest turns are dropped (down to half the limit, so the server's prompt cache keeps working) |
| `gates` | the syntax gate on edits and the test gate on `finish` |
| `handoff` | at the context limit, a reset to a structured note instead of dropping turns |
| `full` | token and wall-clock budgets (100k tokens, 30 min), approval for deletes, the operation log, SQLite checkpoints on disk |

Shared by all four: the system prompt, the eight tools (including the edit tool's
indentation-tolerant matching), argument validation, a 16-turn limit, a 4,000-token context limit
(estimated at 3 characters a token), observations cut at 2,500 characters. In `full` the bench
stands in for the human: it approves deletes outside `shop/` and `tests/` and declines the rest.

**Trials.** k = 3 per task and configuration. The run started trial-major (trial 0 of every task
first); after 12 episodes, when another job on the machine slowed model calls to minutes each, it
was restarted task-major (all trials and configurations of a task before the next) so that a run
cut short would still hold complete three-trial sets. Finished episodes were kept, the in-flight
one was discarded and rerun. The slowdown turned out to be another project's job sending a different
model (a 3B model, three requests at a time) to the same Ollama server, which was set to keep one model
loaded, so the server reloaded weights every couple of minutes and calls took 100-250 s. The bench was
then stopped again (still at 12 finished episodes; the in-flight episode was again discarded) and
restarted against a second Ollama server on another port that serves only this model, with the same
settings. Both servers share the one GPU, so calls in the rest of the run took about 20-30 s each and
wall times are not comparable across the run. Within a trial the four configurations run back to back, so machine
load drifts over all of them alike.

**Metrics.** pass^3: the share of tasks whose three trials all pass (tau-bench's estimator; with
n = k it is the all-pass rate), with a Wilson 95% interval over tasks. pass@1: the mean per-task
pass rate, with a bootstrap 95% interval over tasks. Comparisons are paired by task: the mean
per-task difference with a bootstrap interval (4,000 resamples, seed 0), and an exact McNemar test
on the tasks that flip between all-pass and not. Tokens are the server's prompt and completion
counts summed over the episode.

**Pilots.** Pilot runs used seed 9 and are not part of the results. They found (1) the 3B
variant of the model solved none of four one-or-two-bug tasks under `gates`, so it was dropped for
the floor effect; (2) the 7B variant failed on exact-indentation edits, which led to the
indentation-tolerant edit tool before the study started; (3) with two requests in parallel, calls took 10-90 s with
latencies that looked like the prompt cache was not being reused, so the study runs one request at
a time. The study uses one or two bugs a
task because at about 6 minutes an episode it had to fit in a day on shared hardware, and the one
7B pilot with three bugs (before the edit-tool change) failed after 30 turns. Harder tasks were not
piloted again after the change, so where this model's ceiling lies on 2-4 bugs is not known.

## Results

All 144 episodes ran to the end (12 tasks x 3 trials x 4 configurations; none errored). They used
3,874,421 tokens and 11.4 hours of model time. Raw records: `results/study.jsonl`; the summary
below is `longhaul report results/study.jsonl` (also `results/study_summary.json`).

| config | pass^3 [95% CI] | pass@1 [95% CI] | finished | finished but failed | tokens/episode | turns | resets | gate rejections |
|---|---|---|---|---|---|---|---|---|
| bare | 8.3% [1.5, 35.4] | 25.0% [8.3, 44.4] | 7/36 | 0 | 28,756 | 14.3 | 1.00 | 0.00 |
| gates | 8.3% [1.5, 35.4] | 27.8% [11.1, 44.4] | 8/36 | 0 | 27,966 | 14.0 | 1.03 | 0.36 |
| handoff | 8.3% [1.5, 35.4] | 27.8% [11.1, 47.2] | 8/36 | 0 | 26,408 | 14.5 | 1.11 | 0.42 |
| full | 8.3% [1.5, 35.4] | 33.3% [13.9, 52.8] | 12/36 | 1 | 24,492 | 13.5 | 0.83 | 0.64 |

pass^3 uses a Wilson interval over the 12 tasks, pass@1 a bootstrap interval over tasks. "Resets" in
`bare` and `gates` count truncations of the oldest turns; in `handoff` and `full` they count resets
to a handoff note.

Paired by task (mean per-task difference, bootstrap 95% CI):

| comparison | Δ pass^3 | Δ pass@1 | Δ tokens/episode | Δ turns |
|---|---|---|---|---|
| gates vs bare | 0.0 [0.0, 0.0] | +2.8 [0.0, +8.3] | -790 [-2,041, +58] | -0.31 [-0.92, 0.00] |
| handoff vs gates | 0.0 [0.0, 0.0] | 0.0 [-11.1, +11.1] | -1,558 [-2,948, +82] | +0.56 [-0.06, +1.44] |
| full vs handoff | 0.0 [0.0, 0.0] | +5.6 [0.0, +16.7] | -1,916 [-5,188, +468] | -1.00 [-2.44, 0.00] |
| full vs bare | 0.0 [0.0, 0.0] | +8.3 [0.0, +16.7] | -4,264 [-6,756, -2,323] | -0.75 [-1.81, 0.00] |

(pass rates in percentage points; no task changed between "all three trials pass" and not, so every
exact McNemar test has p = 1.)

### pass^3: a null

Every configuration scored pass^3 = 1/12. Task 1-001 passed all three trials in all four
configurations; no other task passed three times in any. The harness features made no difference
that this study can see on the metric it was built around.

Per task, P is a passing trial:

| task | bare | gates | handoff | full |
|---|---|---|---|---|
| 1-000 | `...` | `...` | `...` | `...` |
| 1-001 | `PPP` | `PPP` | `PPP` | `PPP` |
| 1-002 | `P..` | `P..` | `P.P` | `P.P` |
| 1-003 | `...` | `...` | `...` | `...` |
| 1-004 | `.P.` | `.P.` | `.P.` | `.P.` |
| 1-005 | `...` | `...` | `P..` | `P..` |
| 1-006 | `P.P` | `P.P` | `P.P` | `P.P` |
| 1-007 | `...` | `...` | `...` | `...` |
| 1-008 | `...` | `P..` | `...` | `...` |
| 1-009 | `.P.` | `P..` | `.P.` | `.P.` |
| 1-010 | `...` | `...` | `...` | `...` |
| 1-011 | `P..` | `P..` | `...` | `PP.` |

Four tasks (1-000, 1-003, 1-007, 1-010) were never solved in any of their 12 episodes.

### pass@1 and tokens: inside the noise

pass@1 rises from 25.0% (9 of 36 episodes) in `bare` to 33.3% (12 of 36) in `full`, +8.3 points
[0.0, +16.7], and `full` used 4,264 fewer tokens an episode [-6,756, -2,323]. Read alone, that looks
like a small gain. Two comparisons inside the study say it is not one.

### Noise

Two of the four steps changed nothing the model saw in most or all episodes, so they measure how
far two runs of the same condition drift apart:

- **full vs handoff.** No episode reached a budget (the largest used 33,875 of 100,000 tokens and
  well under 30 minutes) and the model never asked to delete a file, so there was no interrupt. The
  operation log and the durable checkpoints return the same observations as the in-memory path. In
  this study `full` showed the model exactly what `handoff` did. Yet 2 of 36 paired episodes changed
  outcome (both towards `full`), and `full` used 1,916 fewer tokens an episode [-5,188, +468].
- **gates vs bare.** A gate fired in only 3 of 36 `gates` episodes (13 rejections, 11 of them in one
  episode). All three outcome changes between `bare` and `gates` (two fails turned to passes, one
  pass to a fail) happened in episodes where no gate ever fired.

So same-condition pairs changed outcome in 5 of 69 cases where nothing differed, and the whole
bare-to-full gain is 3 episodes net. The data cannot tell the harness from the noise.

Where the noise comes from, measured on the 36 bare/gates pairs (same prompt, same seed per turn):
only 4 pairs produced identical transcripts. In 29 the first difference was a tool observation:
pytest's output carries its run time ("in 0.43s") and object addresses in assertion messages
(`<shop.cart.Cart object at 0x106c5d4f0>`), so the next prompt differs and sampling follows another
path. With timings and addresses masked, 11 pairs still first differed at a model reply to an
identical prompt with the same seed, so the server's sampling was not reproducible either (Ollama
0.5.7 / llama.cpp, prompt-cache reuse on). Both are fixable: strip timings and addresses from
observations, and run with a deterministic server or many more trials. Neither was fixed for this
run, so the results stand as measured.

### How episodes ended

`experiments/failure_modes.py` puts each failed episode in the first matching bucket
(`results/failure_modes.json`):

| config | passed | finished wrong | ended in a loop | never changed a file | out of turns, edits made |
|---|---|---|---|---|---|
| bare | 9 | 0 | 9 | 6 | 12 |
| gates | 10 | 0 | 8 | 6 | 12 |
| handoff | 10 | 0 | 2 | 7 | 17 |
| full | 12 | 1 | 3 | 6 | 14 |

The common failure is running out of turns: 109 of the 144 episodes stopped at the 16-turn limit. A loop
(the last four replies the same call with the same arguments, typically re-reading one file) ended
9 `bare` and 8 `gates` episodes against 2 and 3 with a handoff. That fits the idea that a reset
breaks a repetition, but the loop rule reads the transcript, which after a reset holds only the
turns since, so it under-counts loops in the handoff configurations; it is not evidence. The one
"finished wrong" in `full` (1-009, trial 2) passed the visible tests, so the test gate accepted it,
and failed a hidden test.

## Crash study

`longhaul crash` runs a task once to record the step at which each crash point is reached, then
runs it again with the process killed (`SIGKILL`) at a chosen point and step, resumes it from disk
until it finishes, and checks the result. Two modes: **oplog** (durable checkpoints plus the
operation log) and **naive** (durable checkpoints, writes applied directly). The crash points:
after a model reply (`after_llm`), after a write's intent is recorded, after the write itself, after
its receipt, after the checkpoint.

These runs use the keyless scripted agent with a changelog (each fix appends a line to
CHANGELOG.md, a non-idempotent write), so they are exact and repeatable; its token counts are
estimates (characters / 3), not model counts.

**Random crashes.** 30 tasks (seed 0, 2-4 bugs), 4 random crashes a task, each a separate episode,
in both modes: 240 episodes, all of which crashed (`results/crash_scripted_random.jsonl`).

| mode | completed and passed | episodes with a write applied twice | with a duplicate changelog line | tokens re-spent (mean a crash) |
|---|---|---|---|---|
| oplog | 120/120 | 0 | 0 | 64,709 (539) |
| naive | 120/120 | 14 | 13 | 100,772 (840) |

In naive mode, 11 of the 19 crashes right after a write and 3 of the 20 after its receipt repeated
the write on resume. One was a code insertion (task 0-025, the `if pos != len(text): raise` guard in
`durations.py`) inserted twice; the hidden tests still passed. With the operation log every re-spent
token came from crashes between a model reply and its receipt, the one window where the reply is
lost. Completion is the same in both modes because the scorer checks `shop/` and not the changelog.

**Every point at every step.** 3 tasks, the process killed once at each (point, step) pair the
reference run reached: 247 crash positions a mode, 494 episodes
(`results/crash_scripted_exhaustive.jsonl`).

| mode | completed and passed | episodes with a write applied twice | tokens re-spent |
|---|---|---|---|
| oplog | 247/247 | 0 | 108,254 (all at the 45 `after_llm` positions) |
| naive | 247/247 | 22 (11 of 22 `after_effect`, 11 of 67 `after_receipt`) | 216,508 |

All 22 naive duplicates were changelog appends. Naive mode re-spends twice the tokens because a
crash after a model call's receipt, before the checkpoint, also repeats the call.

**With the model.** The same procedure with the study's model on three study tasks it had solved
(1-001, 1-002, 1-006), two random crashes a task, both modes: 12 episodes, all of which crashed
(`results/crash_llm.jsonl`). Token counts here are the server's.

| mode | completed and passed | episodes with a write applied twice | tokens re-spent |
|---|---|---|---|
| oplog | 6/6 | 0 | 0 |
| naive | 5/6 | 0 | 2,520 (two crashes after a model call's receipt) |

The naive failure shows the cost that duplicate counts miss. Task 1-001 was killed right after its
one `replace_in_file` had been applied. The naive resume ran the step again; the text to replace was
no longer there, so the model was told `Error: ... the text to replace was not found`. It spent the
remaining turns re-reading the file and retrying an edit that had already been made, and stopped at
the turn limit without calling `finish` (the code was correct; the hidden tests passed). With the
operation log, the same crash at the same step replayed the receipt, the model saw
`wrote shop/inventory.py`, and the run finished in 5 turns like the reference. Six episodes a mode
are an illustration, not a rate.

## Limits

- **Small.** 12 tasks and 3 trials. A pass^3 interval over 12 tasks is about 35 points wide; an
  effect smaller than a few tasks cannot show. The plan called for 20-40 tasks; at 41 s to 20 minutes
  an episode on a shared laptop GPU, the 132 episodes after the last restart took 10.2 hours of wall
  time.
- **Floor.** This model solved little at 16 turns: pass@1 25-33%, four tasks never solved, 109 of 144
  episodes stopped at the turn limit. Features that act at the end of an episode (the finish gate,
  budgets) rarely got the chance to fire. A stronger model or easier tasks would test them better.
- **Most features never fired.** The syntax and test gates fired in 3-5 episodes a configuration, the
  budgets and the delete approval never. For `full` the study measures what the durable machinery
  costs when idle (nothing visible), not what it buys.
- **Nondeterminism.** Tool observations carried run times and object addresses, and the server's
  seeded sampling was not reproducible, so paired trials drifted apart. That noise is as large as the
  differences measured (see "Noise"). The next run should normalise observations first.
- **One model.** One 7B open-weight model at one quantisation, one server, one prompt. The 3B
  variant was at the floor in the pilot. Free hosted tiers were not used for the study: their rate
  limits would not carry 144 episodes of up to 16 calls each.
- **Shared, contended hardware.** Another project's jobs shared the GPU, and for part of the run the
  Ollama server too. The run was restarted twice (12 episodes kept each time, in-flight episodes
  discarded and rerun), and wall times differ by up to 3.9x between episodes of the same task, trial and length, so they are not
  reported as a result.
- **Tuned on pilots.** The edit tool's indentation-tolerant matching, the 16-turn cap and the
  shorter replies were chosen on pilot runs (seed 9) before the study, not on study tasks.
- **Synthetic tasks.** Each bug is a single swapped snippet in a 577-line package, scored by hidden
  pytest checks. No sandbox: tasks run in temporary directories with the host interpreter. The
  scorer does not look at the changelog or other files outside `shop/`.
- **Scripted crash study.** Its token counts are estimates (characters / 3), and it exercises the
  harness with a deterministic agent; the real-model crash runs are few.
- **Context limit.** The 4,000-token context limit is set well below the model's 8k window so that
  resets happen within 16 turns; with a real window the handoff would fire later, if at all.

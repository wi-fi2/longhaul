# The study: how much does the harness matter?

## Question

Holding the model, the prompt, the tools, the turn limit and the context window fixed, how much do
the harness features move the chance that a coding agent fixes a task reliably, measured as pass^k?

## Method

**Model.** Qwen2.5-Coder-7B-Instruct, Q4_K_M, served by Ollama 0.5.7 on an Apple M1 with 16 GB, one
request at a time, 8k context (`experiments/Modelfile`). The Modelfile names a library tag, which
does not pin the weights by itself; it records the digests the tag resolved to on the study machine,
but the study did not check a digest at launch. Runs since then write a launch manifest and can stop
on a digest mismatch (`--model-digest`). Temperature 0.7,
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
on the tasks that flip between all-pass and not. For pass@1 there is also an exact sign test on the
tasks whose pass rate moved. pass^3 is 0 or 1 per task, so a bootstrap interval on its paired
difference collapses to a point when no task flips. It is reported as a mean difference and a
McNemar test, with no interval. Tokens are the server's prompt and completion counts summed over the
episode.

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
3,874,421 tokens and 11.4 hours of summed episode time. Episodes ran one at a time, but this is
not elapsed time: the run was stopped and restarted twice. Raw records are in `results/study.jsonl`.
The summary below is `longhaul report results/study.jsonl` (also `results/study_summary.json`).
Every derived number in this document comes from
`python experiments/analyze_study.py results/study.jsonl results/study_runs.jsonl.gz` (output in
`results/study_analysis.json`). `results/study_runs.jsonl.gz` holds the transcripts, reply
histories, tool sequences and write logs of all 144 episodes.

| config | pass^3 [95% CI] | pass@1 [95% CI] | finished | finished but failed | tokens/episode | turns | resets | gate rejections |
|---|---|---|---|---|---|---|---|---|
| bare | 8.3% [1.5, 35.4] | 25.0% [8.3, 44.4] | 7/36 | 0 | 28,756 | 14.3 | 1.00 | 0.00 |
| gates | 8.3% [1.5, 35.4] | 27.8% [11.1, 44.4] | 8/36 | 0 | 27,966 | 14.0 | 1.03 | 0.36 |
| handoff | 8.3% [1.5, 35.4] | 27.8% [11.1, 47.2] | 8/36 | 0 | 26,408 | 14.5 | 1.11 | 0.42 |
| full | 8.3% [1.5, 35.4] | 33.3% [13.9, 52.8] | 12/36 | 1 | 24,492 | 13.5 | 0.83 | 0.64 |

pass^3 uses a Wilson interval over the 12 tasks, pass@1 a bootstrap interval over tasks. "Resets" in
`bare` and `gates` count truncations of the oldest turns; in `handoff` and `full` they count resets
to a handoff note.

Paired by task: the mean per-task difference with a bootstrap 95% CI, and for pass@1 the tasks whose
pass rate went up / down with an exact sign test:

| comparison | Δ pass^3 | Δ pass@1 | pass@1 tasks up / down (p) | Δ tokens/episode | Δ turns |
|---|---|---|---|---|---|
| gates vs bare | 0.0 | +2.8 [0.0, +8.3] | 1 / 0 (1.00) | -790 [-2,041, +58] | -0.31 [-0.92, 0.00] |
| handoff vs gates | 0.0 | 0.0 [-11.1, +11.1] | 2 / 2 (1.00) | -1,558 [-2,948, +82] | +0.56 [-0.06, +1.44] |
| full vs handoff | 0.0 | +5.6 [0.0, +16.7] | 1 / 0 (1.00) | -1,916 [-5,188, +468] | -1.00 [-2.44, 0.00] |
| full vs bare | 0.0 | +8.3 [0.0, +16.7] | 3 / 0 (0.25) | -4,264 [-6,756, -2,323] | -0.75 [-1.81, 0.00] |

Pass rates are in percentage points. No task changed between "all three trials pass" and not, so
every pass^3 difference is 0 and every exact McNemar test has p = 1.

**What this study could detect.** With 12 tasks, a two-sided exact sign test reaches p < 0.05 only
if at least 6 tasks move, all in the same direction (5 of 5 gives p = 0.0625). For pass^3 that
means 6 tasks flipping to all-pass, a 50-point change. The pass@1 change seen here, 3 tasks up and
none down, is half that size.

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

pass@1 rises from 25.0% (9 of 36 episodes) in `bare` to 33.3% (12 of 36) in `full`: +8.3 points
[0.0, +16.7], with 3 tasks up and none down (sign test p = 0.25). Read alone, that looks like a small
gain. Two comparisons inside the study say it cannot be told from noise.

Tokens are different: `full` used 4,264 fewer tokens an episode, and the interval [-6,756, -2,323]
excludes zero. The steps add up as follows:
- `bare` to `gates`: -790.
- `gates` to `handoff`: -1,558 [-2,948, +82]. This is the handoff working as designed: a reset to a
  short note replaces a long history.
- `handoff` to `full`: -1,916 [-5,188, +468]. This step is A/A drift (below).

The drop is real, but almost half of it comes from the step that changed nothing the model could
see.

### Noise

Two of the four steps changed nothing the model saw in most or all episodes. They measure how far
two runs of the same condition drift apart.

- **full vs handoff: an A/A comparison.** No episode reached a budget: the largest used 33,875 of
  100,000 tokens, in well under 30 minutes. The model never asked to delete a file, so there was no
  interrupt, and nothing crashed. The operation log and the durable checkpoints return the same
  observations as the in-memory path. In this study the two are behaviourally identical
  configurations. Yet 2 of 36 paired episodes changed outcome (both towards `full`), and `full`
  used 1,916 fewer tokens an episode [-5,188, +468].
- **gates vs bare.** A gate fired in only 3 of 36 `gates` episodes (13 rejections, 11 of them in one
  episode). In the other 33 pairs the two configurations behaved identically. All three outcome
  changes between `bare` and `gates` (two fails turned to passes, one pass to a fail) happened in
  those 33 pairs.

So behaviourally identical pairs changed outcome in 5 of 69 cases, and the whole bare-to-full gain
is 3 episodes net. The data cannot tell the harness from the noise.

Where the drift comes from, measured on the 36 bare/gates pairs. They share the prompt, and the seed
of every call is `trial * 1000 + turn`:

| | pairs |
|---|---|
| model replies byte-identical from the first turn to the last | 24 |
| replies diverge after a gate rejected an edit | 1 |
| replies diverge at a turn whose prompt was byte-identical | 3 |
| replies diverge at a turn whose prompt differed only in pytest timings or object addresses | 8 |

Pytest's output carries its run time ("in 0.43s") and object addresses in assertion messages
(`<shop.cart.Cart object at 0x106c5d4f0>`). Only 4 pairs have byte-identical transcripts; in 29 the
first difference is a tool observation. Most of that is harmless. In 24 pairs the model gave the same
replies anyway, and none of those 24 changed outcome.

The replies diverged in 11 pairs where no gate was involved. In 3 of them the prompt was
byte-identical, so the server's seeded sampling was not reproducible (Ollama 0.5.7 / llama.cpp,
prompt-cache reuse on). In the other 8 the prompt differed only in timings and addresses, and the
data cannot say whether those digits or the server caused the divergence. All three bare/gates
outcome changes were among these 11 pairs, and one of them had a byte-identical prompt.

Both causes are fixable. Pytest output is now normalised by default (`Workspace.run_tests` strips
timings and masks addresses), but the committed study ran before that change. Server
nondeterminism needs a deterministic backend or many more trials. Neither fix was in place for this
run, so the results stand as measured.

### How episodes ended

`experiments/analyze_study.py` puts each failed episode in the first matching bucket
(`results/study_analysis.json`, `failure_modes`). Edits are counted from the write log, which
covers the whole episode. Loops are read from the full reply history. That history is complete for
`bare` and `gates`, whose transcripts are never reset, and for `full`, whose operation log memoises
every reply. `handoff` ran in memory, so its replies before the last reset are gone.

| config | passed | finished wrong | ended in a loop | never changed a file | out of turns, edits made |
|---|---|---|---|---|---|
| bare | 9 | 0 | 9 | 6 | 12 |
| gates | 10 | 0 | 8 | 6 | 12 |
| handoff | 10 | 0 | 2 (+1 unknown) | 6 | 17 |
| full | 12 | 1 | 6 | 5 | 12 |

The common failure is running out of turns: 109 of the 144 episodes stopped at the 16-turn limit.
A loop means the last four replies were the same call with the same arguments, typically re-reading
one file. One `handoff` episode (1-000, trial 2) cannot be classified: its last four tool calls were
the same tool, but a reset dropped the arguments of the earlier ones.

An earlier version of this table read loops from the saved transcripts. Those transcripts are
truncated at a handoff reset, so the table showed 3 loops in `full`; the complete histories show 6.
With both handoff configurations at 2-6 loops against 8-9 without, a reset may break some
repetitions, but `full` and `handoff` differ by more than that with identical behaviour, so this is
not evidence either way. The one "finished wrong" in `full` (1-009, trial 2) passed the visible tests,
so the test gate accepted it, and failed a hidden test.

## Crash study

`longhaul crash` runs a task once to record the step at which each crash point is reached, then
runs it again with the process killed (`SIGKILL`) at a chosen point and step, resumes it from disk
until it finishes, and checks the result. Two modes: **oplog** (durable checkpoints plus the
operation log) and **naive** (durable checkpoints, writes applied directly). The crash points:
after a model reply (`after_llm`), after a write's intent is recorded, after the write itself, after
its receipt, after the checkpoint.

These runs use the keyless scripted agent with a changelog: each fix appends a line to
CHANGELOG.md, a non-idempotent write. That makes them exact and repeatable. Its token counts are
estimates (characters / 3), not model counts. The numbers below come from
`experiments/analyze_crash.py` (`results/crash_analysis.json`). Both scripted studies were rerun
after the random draws were keyed by replicate and pytest output was normalised.

**Scope.** One process writes to its own workspace, and it is killed only at the five named points.
The test suite adds kills at random moments on a timer, but those are not part of these counts.
With the operation log, the zero comes from two things together: compare-and-swap writes (a plan
applied to a file already in its "after" state does nothing) and the intent/receipt log (a
receipt means the step is not run again). The idempotency key is handed to the file tools and
written to the write log, but nothing checks it.

**Random crashes.** 30 tasks (seed 0, 2-4 bugs) and 4 random crashes a task, each a separate
episode, in both modes. Each crash draws a point uniformly, then a step at which the reference run
reached it, from a generator keyed by (seed, task, replicate). That gives 240 episodes, all of
which crashed (`results/crash_scripted_random.jsonl`). The 120 draws a mode cover 117 distinct
positions, because replicates can repeat a position and each repeat is run.

| mode | completed and passed | episodes with a write applied twice | with a duplicate changelog line | tokens re-spent (mean a crash) |
|---|---|---|---|---|
| oplog | 120/120 | 0 | 0 | 69,752 (581) |
| naive | 120/120 | 14 | 11 | 99,646 (830) |

In naive mode, 11 of the 17 crashes right after a write and 3 of the 21 after its receipt repeated
the write on resume. 11 of the 14 duplicated the changelog append. The other 3 were one position,
right after the write at step 10, drawn for task 0-007 and twice for 0-028. It re-ran an edit that
inserts `total = self.total()` in `Cart.checkout`, so the line appears twice. That is redundant but
harmless, and the hidden tests still passed. With the operation log, every re-spent token came from
crashes between a model reply and its receipt, the one window where the reply is lost. Completion
is the same in both modes because the scorer checks `shop/` and not the changelog.

**Every point at every step.** 3 tasks, the process killed once at each (point, step) pair the
reference run reached: 247 crash positions a mode, 494 episodes
(`results/crash_scripted_exhaustive.jsonl`).

| mode | completed and passed | episodes with a write applied twice | tokens re-spent |
|---|---|---|---|
| oplog | 247/247 | 0 | 108,086 (all at the 45 `after_llm` positions) |
| naive | 247/247 | 22 (11 of 22 `after_effect`, 11 of 67 `after_receipt`) | 216,172 |

All 22 naive duplicates were changelog appends. Across both scripted studies, 36 naive crashes
applied a write twice: 33 changelog appends, which the scorer ignores, and 3 repeats of one code
insertion, which still passed the tests. Naive mode re-spends twice the tokens because a
crash after a model call's receipt, before the checkpoint, also repeats the call.

**With the model.** The same procedure ran with the study's model on three study tasks it had
solved (1-001, 1-002, 1-006), with two random crashes a task, in both modes: 12 episodes, all of
which crashed (`results/crash_llm.jsonl`). Token counts here are the server's. These runs predate
the changes above (replicate-keyed draws, normalised output) and were not rerun.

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
  effect smaller than a few tasks cannot show, and a sign test needs at least 6 of 12 tasks to move
  the same way before p < 0.05. The plan called for 20-40 tasks. At 41 s to 18 minutes an episode on
  a shared laptop GPU, the 132 episodes after the last restart took 10.2 hours of summed episode time.
- **Floor.** This model solved little at 16 turns: pass@1 25-33%, four tasks never solved, 109 of 144
  episodes stopped at the turn limit. Features that act at the end of an episode (the finish gate,
  budgets) rarely got the chance to fire. A stronger model or easier tasks would test them better.
- **Most features never fired.** The syntax and test gates fired in 3-5 episodes a configuration, the
  budgets and the delete approval never. For `full` the study measures what the durable machinery
  costs when idle (nothing visible), not what it buys.
- **Nondeterminism.** Tool observations carried run times and object addresses, and the server's
  seeded sampling was not reproducible, so paired trials drifted apart. That noise is as large as the
  differences measured (see "Noise"). Observation normalisation is now on by default, but the
  committed study predates it.
- **No launch manifest.** The study recorded the model name and settings in each episode record, but
  not the server version or the model digest at launch. These are reconstructed in
  `experiments/run_study.sh` and `experiments/Modelfile`. Runs since write
  `<results>.manifest.jsonl`.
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
  harness with a deterministic agent; the real-model crash runs are few. Kills land only at five
  named points in a single writer, and the idempotency key is not checked (see "Scope").
- **Context limit.** The 4,000-token context limit is set well below the model's 8k window so that
  resets happen within 16 turns; with a real window the handoff would fire later, if at all.

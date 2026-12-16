#!/usr/bin/env bash
# The commands that produced results/. Ollama 0.5.7 on an Apple M1 (16 GB), one request at a time:
#   OLLAMA_HOST=127.0.0.1:11435 OLLAMA_NUM_PARALLEL=1 OLLAMA_FLASH_ATTENTION=1 OLLAMA_MAX_LOADED_MODELS=1 ollama serve
#   ollama create longhaul-qwen2.5-coder-7b -f experiments/Modelfile
# (port 11435: a server for this model alone; another job shared the default one, see docs/study.md)
# The study predates two things a rerun gets by default: pytest output normalised before the model sees
# it, and a launch manifest (<results>.manifest.jsonl). Add --model-digest 60e05f210007 to the llm commands
# below to stop a launch whose model was built from other weights (see experiments/Modelfile).
set -euo pipefail
cd "$(dirname "$0")/.."

# Main study: 12 tasks (seed 1, one or two bugs each) x 3 trials x 4 configurations, one pinned model.
longhaul bench --agent llm --model longhaul-qwen2.5-coder-7b --base-url http://127.0.0.1:11435/v1 --seed 1 --tasks 12 --bugs 1-2 --k 3 \
  --configs bare,gates,handoff,full --out results/study.jsonl --runs-dir runs/study
longhaul report results/study.jsonl --json results/study_summary.json

# Crash study with the keyless scripted agent: random kills, then every point at every step.
longhaul crash --agent scripted --seed 0 --tasks 30 --crashes 4 --out results/crash_scripted_random.jsonl --runs-dir runs/crash_random
longhaul crash --agent scripted --seed 0 --tasks 3 --exhaustive --out results/crash_scripted_exhaustive.jsonl --runs-dir runs/crash_exhaustive
# (the two scripted crash studies above were rerun after the crash-draw and output-normalisation changes)

# Crash study with the model: three study tasks it solved, two random kills each, both modes.
longhaul crash --agent llm --model longhaul-qwen2.5-coder-7b --base-url http://127.0.0.1:11435/v1 \
  --task-ids 1-001-b12,1-006-b12,1-002-b12 --crashes 2 --modes oplog,naive --out results/crash_llm.jsonl --runs-dir runs/crash_llm

# Pack the transcripts, reply histories, tool sequences and write logs from runs/study (not committed)
# into results/study_runs.jsonl.gz, then derive every number the README quotes from committed files.
python experiments/pack_study.py runs/study results/study.jsonl results/study_runs.jsonl.gz
python experiments/analyze_study.py results/study.jsonl results/study_runs.jsonl.gz > results/study_analysis.json

# The crash numbers the README quotes, from the three crash results files.
python experiments/analyze_crash.py results/crash_scripted_random.jsonl results/crash_scripted_exhaustive.jsonl \
  results/crash_llm.jsonl > results/crash_analysis.json

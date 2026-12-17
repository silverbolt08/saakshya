# ADR 0004: Record once, replay everywhere

Status: accepted (spec §11; built in Phase 2)

## Context

A full live extraction of the Tonbo RHP with the local `qwen2.5:7b` model takes about 28
minutes on the development laptop (RTX 4070, 8 GB). Judges, CI and the Docker demo have no GPU
and no API key. A demo that depends on live model latency or the internet is an anti-goal in
the spec. Yet the LLM path must still be exercised for real, not mocked.

## Decision

- `backend/saakshya/llm/replay.py::ReplayProvider` wraps any real provider. The key is the
  SHA-256 of the canonical JSON of `{provider, model, system, prompt, schema}`.
- `--record` calls the real model and writes `<replay_dir>/<provider>/<key>.json` atomically
  (temp file + `os.replace`). The API key is never stored.
- `--provider replay` serves the recording and **never** calls the model. A missing or
  unreadable recording raises `ReplayMiss`, which the pipeline treats like a model failure:
  the field stays missing, or the narrative section falls back to "AI narrative unavailable –
  reviewer to draft". It never errors the run.
- Calls marked sensitive (any non-public document, ADR 0003) are recorded under
  `data/replay_private/`, which is gitignored. Only public-document recordings are committed
  (`data/replay/ollama/`, 185 files).
- Docker, CI and the eval determinism check use provider `replay` only.

## Consequences

- A judge gets the real recorded model answers in seconds: Tonbo replay extraction gives the
  same 117/148 (UNVERIFIED gold) on Windows and inside the Linux container.
- The scorecard's "Demo reliability" row runs extract, analyse and render twice on a scratch
  copy and compares content fingerprints: identical on both cases.
- Any change to a prompt, the catalog aliases behind a prompt, or the critic's retry prompts
  changes the key, so the replay misses until someone re-records (Tonbo narrative ~25 min,
  Govindah extraction ~12–49 min on Ollama). This is by design: a stale answer is never served
  for a new question.
- A reviewer correction that changes the facts behind a narrative prompt makes that section
  miss on regenerate and fall back; the new version is still written (HTTP 201, never 500).
- The "Productivity" score measures a replay run, so it overstates the speed of a live run; the
  scorecard says so in its detail.

## Alternatives rejected

- **Mock LLM in tests and demo**: proves nothing about real model output.
- **Live model in the demo**: latency and availability risk; needs a key or a GPU.
- **Keying on the prompt only**: a model or schema change would serve a stale answer.

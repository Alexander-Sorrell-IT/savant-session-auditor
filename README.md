# Agent Session Auditor

A long-horizon audit harness for coding-agent sessions, built for
[The Contextmaxxing Competition](https://subq.ai/contextmax).

## What it does

Point it at a year of raw coding-agent session logs — Claude Code, Codex, every
session, tool call, correction and dead end — and it reads **all of them in a
single SubQ Savant request**. One request, no chunking, no retrieval, no embeddings.
What comes back is a cross-session engineering audit:

- **Recurring failure modes** — the mistakes that repeat across sessions, which by
  construction no single session reveals.
- **Correction archaeology** — where the human overrode the model, and why.
- **Dead-end sessions** — long sessions that produced nothing.
- **Token sinks** — the tool calls that ate the budget.
- **Tool-mix drift** — how the working relationship changed over months.
- **A personal playbook** for the next quarter.

Findings are then adjudicated by SubQ Snap (yes/no with a probability) before they
reach the report.

## How it uses Savant

Savant (`subq-savant-1.4`, pinned — see `build_corpus.py` for why) reads the entire
corpus in one request of ~2.5M tokens. The audit is **joint-distribution work**: the
signals only exist in the relationship between distant sessions, so no top-k
retrieval pass can surface them. The repo ships the head-to-head ablation that proves
it — same corpus, same task, retrieval baseline vs. whole-context — with numbers in
`results/`.

## Honest limits

- Token counts are a disclosed chars/4 estimate until verified against SubQ's
  `usage.prompt_tokens` on the first live run (the pipeline records the authoritative
  number back into `corpus/manifest.json`).
- The corpus is the operator's own session logs. It is never pushed; only code and
  `results/` are public.
- Individual tool results are truncated at 2,000 characters, counted per session in
  the manifest.

## Status

Under construction for the December 15 deadline. `build_corpus.py` is done and
deterministic; the audit harness and ablation land before the weekend.
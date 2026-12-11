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
corpus in one request of **2,561,048 tokens** (SubQ `usage.prompt_tokens`). The audit is **joint-distribution work**: the
signals only exist in the relationship between distant sessions, so no top-k
retrieval pass can surface them. The repo ships the head-to-head ablation that proves
it — same corpus, same task, retrieval baseline vs. whole-context — with numbers in
`results/`.

## Honest limits

- Token counts use per-source chars/token ratios calibrated against SubQ's own
  tokenizer on 2026-12-10 (claude-code 2.02, codex 2.90). The generic chars/4
  heuristic undercounts JSON-dense session logs by up to 2x — it silently put the
  first corpus build over Savant's 4M window. The authoritative count comes from
  `usage.prompt_tokens` on the live run and is recorded in `corpus/manifest.json`.
- The corpus is the operator's own session logs. It is never pushed; only code and
  `results/` are public.
- Individual tool results are truncated at 2,000 characters, counted per session in
  the manifest.
- Corpus: 85 sessions / **2,561,048 tokens** (SubQ's own `usage.prompt_tokens`;
  recency-stratified with per-source token-share bounds), sized with headroom
  under the 4M ceiling and the 5M-tokens/min input limit. The earlier ~3.0M
  figure was a calibrated estimate; the live count is authoritative.

## Results (live, Thu Dec 10)

| | Arm A — whole context | Arm C — retrieval baseline |
|---|---|---|
| Context sent (SubQ `usage.prompt_tokens`) | **2,561,048** | 68,046 |
| Findings | 6 (all six shapes) | 9 |
| Snap-accepted | 3 / 6 | 5 / 9 |
| Mean cross-session probability at the gate | **0.876** | 0.570 |

The arms fail in opposite directions, which is the result: retrieval findings die
on the *cross-session* gate (chunk-anchored evidence cannot establish a joint
pattern); whole-context findings die on *support* (claims that outrun their
quotes). Neither arm is trusted without the gate. The run also produced a false
positive — a corpus-duplication claim — that Snap rejected on probability and a
deterministic fingerprint check falsified; both checks are in
`results/verification_notes.md`.

Reproduce: `build_corpus.py` → `run_audit.py` → `run_baseline.py` →
`verify_findings.py` → `score_ablation.py` → `report.py` (and `render_demo.py`
for the video).

## Demo video

`results/demo.mp4` (52s) is a **rendered replay, not a screen recording**: every
line on screen is the live run's own output, drawn from `corpus/manifest.json`,
`results/audit_findings.json`, `results/snap_verdicts.json` and
`results/ablation.md`. The first caption says so on screen. An authentic
screen-recorded version can be produced in one command on a machine with screen
recording permission:

```
cd entry && osascript -e 'tell application "Terminal" to activate' \
  -e 'tell application "Terminal" to do script "./demo.sh"' && \
  screencapture -V 50 -l "$(osascript -e 'tell application "Terminal" to id of window 1')" demo.mov
```

## Status

Under construction for the December 15 deadline. The pipeline, live results,
adjudication, ablation, report and demo video are complete; pending operator
decisions (ground-truth approval, one evidence quote) before the repo goes
public.
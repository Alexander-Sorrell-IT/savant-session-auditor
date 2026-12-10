# Verification notes — the gate earned its keep

## The false positive that validates the architecture

Arm A finding **F2** claimed: *"The corpus contains the same long Project Seal
conversation many times over. The identical opening user message appears in 14
session records, so the corpus's apparent work volume is inflated by replays."*

Three independent checks say F2 is wrong:

1. **Snap adjudication**: `supported = 0.623`, below the pre-registered 0.70
   threshold → rejected. (`cross_session = 1.000`, so the shape fit; the claim
   itself did not survive the evidence.)
2. **Deterministic conversation fingerprints**: hashing the header-stripped,
   whitespace-normalized first 1,200 chars of all 85 corpus records yields
   **85 distinct fingerprints, zero replays**.
3. **True first-message dedup**: stripping Codex environment scaffolding, only
   2 duplicate opening messages exist (a 5x subagent task prompt and a 2x
   system-reminder) — neither is a replayed conversation.

What F2 misread is real but different: ~10 sessions re-enter with the *same
opening prompt* after a restart, and subagents share an identical task prompt.
The pattern is "re-entry," not "replay."

**Why this matters for the entry**: the auditor produced a confident,
well-cited, plausible finding that was false — the exact failure mode a
single-pass LLM audit is prone to. The Snap gate caught it on probability, and
a 10-line deterministic check caught it on evidence. Neither the proposal nor
the gate is trusted alone. That is the whole design, demonstrated on the first
run rather than asserted in a README.

## Numbers so far (Thu Dec 10, 2026)

| Quantity | Arm A (whole context) | Arm C (retrieval baseline) |
|---|---|---|
| Context actually sent | 2,561,048 tokens | 68,046 tokens |
| Completion tokens | 13,693 (11,289 reasoning) | 13,255 (9,286 reasoning) |
| Findings produced | 6 | 9 |
| Snap-accepted | 3 / 6 (F4, F5, F6) | see `baseline_snap_verdicts.json` |
| Distinct shapes | 6 / 6 | 6 / 6 |

Shape coverage does not separate the arms — both cover all six. The separation
lives in finding quality (cross-session counting vs. chunk-anchored claims),
Snap acceptance rate, and ground-truth recall once `ground_truth.json` is
pre-registered.

## Known artifacts in the raw output

- `corpus_months` came back as
  `["2026-07-12", "2026-12-07", "2026-07-12 to 2026-12-07"]` — the model
  appended a prose range to an array field. Schema should be tightened to a
  single shape; the report renders the manifest-derived range instead.
- Evidence anchors occasionally quote the *user's* raw log text verbatim,
  including profanity. This is the operator's own session data; inclusion in
  the public report is an explicit decision point, not an oversight.
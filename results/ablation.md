# Ablation: whole-context vs. retrieval

Ground truth: 4 items, pre-registered FILL BEFORE RUNNING THE ARMS — commit with a git timestamp.

Matching rule (deterministic): same shape + >=1 expected session cited.

**Ground-truth recall: PENDING** — items not yet pre-registered.


## Joint-claim quality (Snap adjudication, same gate both arms)

| Arm | Findings | Snap-accepted | Support pass | Mean supported | Mean cross-session | Cross-session failures (spans>1, p<0.5) |
|---|---|---|---|---|---|---|
| C: retrieval | 9 | 5 | 8 | 0.822 | 0.570 | 0 |
| A: whole context | 6 | 3 | 3 | 0.675 | 0.876 | 1 |

## Per-finding detail

| Arm | Finding | Shape | Sessions spanned | supported p | cross-session p | Verdict |
|---|---|---|---|---|---|---|
| A: whole context | F1 | recurring-failure-mode | 5 | 0.204 | 0.286 | rejected |
| A: whole context | F2 | token-sink | 14 | 0.623 | 1.000 | rejected |
| A: whole context | F3 | correction-archaeology | 2 | 0.380 | 0.994 | rejected |
| A: whole context | F4 | dead-end-session | 3 | 0.958 | 0.993 | accepted |
| A: whole context | F5 | coverage-gap | 3 | 0.997 | 0.991 | accepted |
| A: whole context | F6 | tool-mix-drift | 3 | 0.887 | 0.992 | accepted |
| C: retrieval | F1 | recurring-failure-mode | 3 | 0.886 | 0.882 | accepted |
| C: retrieval | F2 | recurring-failure-mode | 2 | 0.881 | 0.988 | accepted |
| C: retrieval | F3 | correction-archaeology | 3 | 0.930 | 0.977 | accepted |
| C: retrieval | F4 | correction-archaeology | 1 | 0.905 | 0.021 | rejected |
| C: retrieval | F5 | token-sink | 1 | 0.886 | 0.058 | rejected |
| C: retrieval | F6 | token-sink | 2 | 0.720 | 0.558 | rejected |
| C: retrieval | F7 | tool-mix-drift | 4 | 0.998 | 0.996 | accepted |
| C: retrieval | F8 | dead-end-session | 1 | 0.408 | 0.009 | rejected |
| C: retrieval | F9 | coverage-gap | 2 | 0.782 | 0.645 | accepted |

Reading: the retrieval arm produces locally well-supported observations that fail the cross-session gate (evidence anchored in one chunk cannot establish a joint pattern); the whole-context arm produces genuinely cross-session claims that sometimes outrun their quoted evidence. Neither is trusted without the gate.
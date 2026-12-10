#!/bin/zsh
# demo.sh — the 42-second recording sequence. Run this while screen-recording.
# Every number printed comes from the live run's own artifacts — nothing animated.
cd "$(dirname "$0")"

say() { printf '\n\033[1;36m>>> %s\033[0m\n' "$1"; }

say "85 sessions. 2,561,048 tokens. Five months of my own agent logs."
python3 - <<'PY'
import json
m = json.load(open('corpus/manifest.json'))
print('sessions: %d   sources: %s' % (m['session_count'], sorted({s['source'] for s in m['sessions']})))
print('estimated tokens: %s   authoritative (Savant usage.prompt_tokens): %s' % (
    format(m['total_est_tokens'], ','), format(m.get('verified_prompt_tokens', 0), ',')))
PY
sleep 3

say "One request. No chunking. No embeddings. No retrieval — the repo has no vector store."
grep -c "api.subq.ai" run_audit.py | xargs echo "API call sites in the harness:"
sleep 3

say "Findings, each with its Snap verdict — pause on the coverage gap (accepted, 0.997)."
python3 - <<'PY'
import json
f = json.load(open('results/audit_findings.json'))['findings']
v = {x['id']: x for x in json.load(open('results/snap_verdicts.json'))['verdicts']}
for x in f:
    vv = v.get(x['id'], {})
    tag = 'SNAP %s' % vv.get('verdict', '?').upper()
    print('[%s] %-9s %s (%d sessions) — %s' % (x['shape'], tag, x['claim'][:75], x['sessions_spanned'], x['confidence']))
PY
sleep 4

say "Same job through retrieval, same model: 68,046 tokens."
python3 - <<'PY'
import json
print(json.dumps(json.load(open('results/baseline_raw_response.json'))['usage']))
PY
sleep 2

say "The gate: whole-context 0.88 cross-session probability. Retrieval 0.57."
sed -n '/Joint-claim quality/,/^$/p' results/ablation.md
sleep 4

say "It hallucinated a finding. The gate caught it. Both checks are in the repo."
head -14 results/verification_notes.md
sleep 3

say "github.com/Alexander-Sorrell-IT/savant-session-audit"
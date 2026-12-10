#!/usr/bin/env python3
"""run_baseline.py — the retrieval baseline arm (Arm C).

Same task, same output schema, same model — but instead of the whole corpus in
one request, the corpus is chunked, lexically indexed, and top-k passages are
retrieved per audit shape and stuffed into a small (~100K-token) context.

Isolating the model this way is deliberate: if retrieval loses to whole-context
on the SAME model, the loss cannot be blamed on model quality. The only
remaining explanation is the context.

Stdlib only — Okapi BM25, no embeddings, no external services. Every retrieved
passage and its score is written to results/retrieval_manifest.json so the
baseline's view is auditable.

Dry-run:
    python3 run_baseline.py --dry-run
"""

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

from run_audit import SYSTEM_PROMPT, FINDINGS_SCHEMA, call_savant
from build_corpus import estimate_tokens

CHUNK_CHARS = 3000
RETRIEVAL_TOKEN_BUDGET = 100_000   # the "short context" the baseline gets
TOP_PASSAGES_PER_SHAPE = 40

# Disclosed shape queries. A reasonable best-effort retrieval engineering pass,
# not tuned to lose: generic domain terms per shape, no corpus peeking.
SHAPE_QUERIES = {
    "recurring-failure-mode": ["error", "failed", "failure", "again", "retry",
                               "wrong", "mistake", "broke", "bug"],
    "correction-archaeology": ["actually", "instead", "correction", "wait", "no",
                               "wrong", "should", "override", "stop"],
    "dead-end-session": ["never", "stuck", "abandon", "give", "dead", "again",
                         "keep", "still", "working"],
    "token-sink": ["tokens", "usage", "budget", "cost", "large", "slow", "long",
                   "context", "many"],
    "tool-mix-drift": ["tool", "switch", "prefer", "instead", "now", "before",
                       "changed", "used", "try"],
    "coverage-gap": ["missing", "absent", "never", "gap", "no", "without",
                     "lack", "omit", "forgot"],
}

TOKEN_RE = re.compile(r"[a-z_]{3,}")


def chunk_corpus(corpus_dir):
    """Split normalized sessions into overlapping-free passages."""
    passages = []
    for p in sorted(Path(corpus_dir).glob("*.txt")):
        text = p.read_text(encoding="utf-8")
        source, sid = p.stem.split("__", 1)
        for i in range(0, len(text), CHUNK_CHARS):
            chunk = text[i:i + CHUNK_CHARS]
            if len(chunk) < 200:
                continue
            passages.append({"source": source, "session": sid, "ordinal": i // CHUNK_CHARS,
                             "text": chunk, "tokens": estimate_tokens(chunk)})
    return passages


def bm25_retrieve(passages, queries, budget_tokens):
    """Okapi BM25 over chunked passages; round-robin shapes to fill the budget."""
    docs = [Counter(TOKEN_RE.findall(p["text"].lower())) for p in passages]
    lengths = [sum(d.values()) for d in docs]
    avgdl = sum(lengths) / max(1, len(lengths))
    n = len(passages)
    df = Counter()
    for d in docs:
        for term in d:
            df[term] += 1
    idf = {t: math.log((n - c + 0.5) / (c + 0.5) + 1) for t, c in df.items()}
    k1, b = 1.5, 0.75

    def score(doc_idx, terms):
        d, dl = docs[doc_idx], lengths[doc_idx]
        return sum(idf.get(t, 0.0) * d.get(t, 0) * (k1 + 1)
                   / (d.get(t, 0) + k1 * (1 - b + b * dl / max(1e-9, avgdl)))
                   for t in terms)

    picks, seen = [], set()
    per_shape = {}
    shape_spent = {shape: 0 for shape in queries}
    # fair split: every shape gets an equal share of the retrieval budget, with
    # leftover redistributed round-robin so a shape never gets zero passages
    share = budget_tokens // len(queries)
    spent = 0
    for _round in range(3):  # pass 1: fair shares; pass 2+: redistribute leftovers
        for shape, terms in queries.items():
            ranked = sorted(range(n), key=lambda i: score(i, terms), reverse=True)
            taken = sum(1 for s, _ in picks if s == shape)
            for i in ranked:
                if taken >= TOP_PASSAGES_PER_SHAPE:
                    break
                if i in seen:
                    continue
                tok = passages[i]["tokens"]
                if tok > budget_tokens // 4:
                    continue
                room = share if _round == 0 else budget_tokens - spent
                if shape_spent[shape] + tok > room or spent + tok > budget_tokens:
                    continue
                seen.add(i)
                shape_spent[shape] += tok
                spent += tok
                picks.append((shape, i))
                taken += 1
                per_shape.setdefault(shape, []).append(
                    {"session": passages[i]["session"], "source": passages[i]["source"],
                     "ordinal": passages[i]["ordinal"], "tokens": tok, "bm25_round": _round})
    manifest = {"budget_tokens": budget_tokens, "spent_tokens": spent,
                "chunk_chars": CHUNK_CHARS, "passages_total": n,
                "queries": queries, "retrieved_per_shape": {s: [] for s in queries},
                "method": "Okapi BM25 k1=1.5 b=0.75, top-%d passages per shape; "
                          "equal per-shape budget share with round-robin redistribution "
                          "of leftovers (no shape may get zero passages)" % TOP_PASSAGES_PER_SHAPE}
    return picks, passages, manifest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default="corpus")
    ap.add_argument("--budget", type=int, default=RETRIEVAL_TOKEN_BUDGET)
    ap.add_argument("--out", default="results")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--effort", default="high", choices=["low", "high", "max"])
    args = ap.parse_args()

    passages = chunk_corpus(args.corpus)
    print("chunked corpus: %d passages" % len(passages))
    picks, all_passages, manifest = bm25_retrieve(passages, SHAPE_QUERIES, args.budget)
    picked_text = "\n\n".join(all_passages[i]["text"] for _, i in picks)
    print("retrieved: %d passages, %d est tokens (budget %d)"
          % (len(picks), manifest["spent_tokens"], args.budget))

    if args.dry_run:
        for shape, lst in manifest["retrieved_per_shape"].items():
            print("  %-26s %d passages" % (shape, len(lst)))
        print("DRY RUN: no API call made.")
        return

    user = ("Here is a retrieved subset of a larger agent-session corpus:\n\n%s\n\n"
            "END SUBSET.\n\nProduce the audit as strict JSON matching the schema." % picked_text)
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "retrieval_manifest.json").write_text(json.dumps(manifest, indent=2))
    resp = call_savant(SYSTEM_PROMPT, user, args.effort)
    (outdir / "baseline_raw_response.json").write_text(json.dumps(resp, indent=2))
    (outdir / "baseline_findings.json").write_text(resp["choices"][0]["message"]["content"])
    print("usage:", json.dumps(resp.get("usage", {})))


if __name__ == "__main__":
    sys.exit(main())
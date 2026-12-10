#!/usr/bin/env python3
"""run_audit.py — the audit harness.

Reads the whole session corpus in ONE SubQ Savant request and produces a
cross-session engineering audit as strict JSON. Findings are later adjudicated
by SubQ Snap before they reach the report.

Dry-runnable without an API key:
    python3 run_audit.py --dry-run          # builds the prompt, prints sizes, no call

Live:
    SUBQ_API_KEY=... python3 run_audit.py --effort high --out results/
"""

import argparse
import json
import os
import sys
import urllib.request
import urllib.error
from pathlib import Path


def load_dotenv(path=".env"):
    """Local-only credential loader. .env is gitignored and never committed;
    existing environment variables always win."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


load_dotenv()

BASE_URL = "https://api.subq.ai/v1"
MODEL = "subq-savant-1.4"  # pinned on purpose: see README + build_corpus.py policy

SYSTEM_PROMPT = """You are auditing a coding agent operator's own session logs.

You are reading the ENTIRE corpus of raw agent sessions in one request. Your job is
to find the signals that only exist across sessions — never in any single one.

Rules:
- Every finding must cite the sessions it comes from, by session id, with an
  anchor quote from each. If you cannot cite evidence, it is not a finding.
- Look for these shapes specifically:
  1. RECURRING FAILURE MODE: the same class of mistake or tool failure happening
     repeatedly, where each single instance looks unremarkable.
  2. CORRECTION ARCHAEOLOGY: places where the human overrode, redirected or repeated
     themselves to the model — especially corrections that arrived right after a
     tool-call failure.
  3. DEAD-END SESSION: long sessions with little or no useful output.
  4. TOKEN SINK: tool calls or patterns that consumed disproportionate budget.
  5. TOOL-MIX DRIFT: how the mix of tools and working style changed over months.
  6. COVERAGE GAP: something the corpus NEVER does, that you would expect a heavy
     agent user to do.
- Report the JOINT pattern, not the instance: "this happened N times across M
  sessions spanning K months" beats quoting one example.
- Do not summarize sessions individually. Aggregate across the whole corpus.
- The playbook must be concrete and actionable.

Return strict JSON only, matching the schema provided."""

FINDINGS_SCHEMA = {
    "type": "object",
    "properties": {
        "corpus_months": {"type": "array", "items": {"type": "string"}},
        "session_count_estimate": {"type": "integer"},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "shape": {"type": "string", "enum": [
                        "recurring-failure-mode", "correction-archaeology",
                        "dead-end-session", "token-sink", "tool-mix-drift",
                        "coverage-gap"]},
                    "claim": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "object",
                        "properties": {
                            "session": {"type": "string"},
                            "anchor": {"type": "string"}},
                        "required": ["session", "anchor"]}},
                    "sessions_spanned": {"type": "integer"},
                    "months_spanned": {"type": "array", "items": {"type": "string"}},
                    "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
                    "playbook_action": {"type": "string"},
                },
                "required": ["id", "shape", "claim", "evidence", "sessions_spanned",
                             "months_spanned", "confidence", "playbook_action"],
            },
        },
        "playbook": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["corpus_months", "session_count_estimate", "findings", "playbook"],
}


def load_corpus(corpus_dir, max_est_tokens=None):
    """Load corpus text in chronological order (manifest mtime)."""
    corpus_dir = Path(corpus_dir)
    if not (corpus_dir / "manifest.json").exists():
        raise SystemExit("FATAL: %s/manifest.json not found — run "
                         "python3 build_corpus.py --out corpus first. The corpus is "
                         "machine-local and deliberately not in the repo." % corpus_dir)
    manifest = json.loads((corpus_dir / "manifest.json").read_text())
    sessions = sorted(manifest["sessions"], key=lambda s: s["mtime"])
    texts, total_est, kept = [], 0, 0
    for s in sessions:
        if max_est_tokens is not None and total_est >= max_est_tokens:
            break
        p = corpus_dir / ("%s__%s.txt" % (s["source"], s["session"]))
        if p.exists():
            texts.append(p.read_text(encoding="utf-8"))
            total_est += s["est_tokens"]
            kept += 1
    return "\n\n".join(texts), total_est, kept


def build_prompt(corpus_text, total_est, session_count):
    user = ("Here is the corpus: %d sessions, approximately %d tokens, chronological.\n\n"
            "CORPUS:\n%s\n\nEND CORPUS.\n\n"
            "Produce the audit as strict JSON matching the schema."
            % (session_count, total_est, corpus_text))
    return SYSTEM_PROMPT, user


def call_savant(system, user, effort, timeout=3600):
    key = os.environ.get("SUBQ_API_KEY")
    if not key:
        raise SystemExit("FATAL: SUBQ_API_KEY not set. Create one at "
                         "https://console.subq.ai/api-keys")
    body = {
        "model": MODEL,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "reasoning_effort": effort,
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "session_audit", "schema": FINDINGS_SCHEMA, "strict": True}},
    }
    req = urllib.request.Request(
        BASE_URL + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer %s" % key,
                 "Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        detail = e.read().decode()[:2000]
        raise SystemExit("FATAL: Savant returned %s: %s" % (e.code, detail))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default="corpus")
    ap.add_argument("--out", default="results")
    ap.add_argument("--effort", default="high", choices=["low", "high", "max"])
    ap.add_argument("--max-est-tokens", type=int, default=None,
                    help="truncate corpus to this estimated token count (probe runs)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    corpus_text, total_est, session_count = load_corpus(args.corpus, args.max_est_tokens)
    system, user = build_prompt(corpus_text, total_est, session_count)

    print("corpus: %d sessions, ~%d estimated tokens" % (session_count, total_est))
    print("prompt chars: %d (system %d + user %d)" % (len(system) + len(user),
                                                       len(system), len(user)))

    if args.dry_run:
        print("DRY RUN: no API call made.")
        print("schema properties:", list(FINDINGS_SCHEMA["properties"].keys()))
        print("first 200 chars of corpus:\n%s" % corpus_text[:200])
        return

    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    print("calling Savant (%s, effort=%s) — this is one request over the whole corpus..."
          % (MODEL, args.effort))
    resp = call_savant(system, user, args.effort)
    (outdir / "audit_raw_response.json").write_text(json.dumps(resp, indent=2))
    usage = resp.get("usage", {})
    print("usage:", json.dumps(usage))
    content = resp["choices"][0]["message"]["content"]
    (outdir / "audit_findings.json").write_text(content)
    try:
        findings = json.loads(content)
        print("findings: %d across shapes %s"
              % (len(findings.get("findings", [])),
                 sorted({f["shape"] for f in findings.get("findings", [])})))
    except json.JSONDecodeError:
        print("WARNING: model output was not valid JSON — raw saved for inspection")
    # record the authoritative token count back against the estimate
    mpath = Path(args.corpus) / "manifest.json"
    if mpath.exists():
        m = json.loads(mpath.read_text())
        m["verified_prompt_tokens"] = usage.get("prompt_tokens")
        m["verified_completion_tokens"] = usage.get("completion_tokens")
        mpath.write_text(json.dumps(m, indent=2))
        print("authoritative prompt_tokens recorded in manifest: %s" % usage.get("prompt_tokens"))


if __name__ == "__main__":
    sys.exit(main())
#!/usr/bin/env python3
"""verify_findings.py — Snap adjudication layer.

Savant proposes; Snap adjudicates. Every finding from the audit is sent to the
Decisions API as two named noul (yes/no + probability) questions:

  supported    — does the cited evidence actually demonstrate the claim?
  cross_session— do the cited sessions really span multiple sessions?

Code owns the verdict: thresholds are fixed constants below (pre-registered in
results/thresholds.json), not tuned per finding.

Dry-runnable without an API key:
    python3 verify_findings.py --dry-run
"""

import argparse
import json
import os
import sys
import urllib.request
import urllib.error
from pathlib import Path


def load_dotenv(path=".env"):
    """Local-only credential loader. .env is gitignored and never committed."""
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

SNAP_URL = "https://api.subq.ai/v1/systemone"
SNAP_MODEL = "subq-snap-1.3"

# Pre-registered thresholds. Changing these invalidates the run; record any
# change in results/thresholds.json with a timestamp.
SUPPORTED_THRESHOLD = 0.70
CROSS_SESSION_THRESHOLD = 0.60
EVIDENCE_CHAR_CAP = 6000  # Snap's state stays small: claim + trimmed evidence


def build_state(finding):
    parts = []
    for e in finding.get("evidence", [])[:12]:
        if isinstance(e, dict):
            parts.append("session %s: %s" % (e.get("session", "?"), e.get("anchor", "")))
        else:
            parts.append(str(e))
    evidence = "\n".join(parts)[:EVIDENCE_CHAR_CAP]
    return ("CLAIM: %s\n\nEVIDENCE (excerpts from agent sessions):\n%s"
            % (finding["claim"], evidence))


def ask_snap(state, timeout=300):
    key = os.environ.get("SUBQ_API_KEY")
    if not key:
        raise SystemExit("FATAL: SUBQ_API_KEY not set.")
    body = {
        "model": SNAP_MODEL,
        "state": state,
        "questions": {
            "supported": {
                "type": "noul",
                "instructions": "Does the EVIDENCE directly demonstrate the CLAIM?",
                "criteria": {
                    "true": "the evidence directly demonstrates the claim",
                    "false": "the evidence is absent, unrelated, or contradicts the claim",
                },
            },
            "cross_session": {
                "type": "noul",
                "instructions": "Do the cited excerpts come from multiple distinct "
                                "sessions, with the pattern present in each of them?",
                "criteria": {
                    "true": "the pattern is present across multiple distinct sessions",
                    "false": "the pattern appears in only one session, or the citations "
                             "do not show it",
                },
            },
        },
    }
    req = urllib.request.Request(
        SNAP_URL, data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer %s" % key, "Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        detail = e.read().decode()[:1000]
        raise SystemExit("FATAL: Snap returned %s: %s" % (e.code, detail))


def verdict(supported, cross_session):
    if supported >= SUPPORTED_THRESHOLD and cross_session >= CROSS_SESSION_THRESHOLD:
        return "accepted"
    return "rejected"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--findings", default="results/audit_findings.json")
    ap.add_argument("--out", default="results/snap_verdicts.json")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    fpath = Path(args.findings)
    if not fpath.exists():
        raise SystemExit("FATAL: %s not found — this script runs AFTER a live audit "
                         "(python3 run_audit.py) not in dry-run." % fpath)
    raw = json.loads(fpath.read_text())
    findings = raw["findings"] if isinstance(raw, dict) else raw
    print("findings to adjudicate: %d" % len(findings))

    if args.dry_run:
        for f in findings[:3]:
            print("  %s [%s] supported? cross_session? -> %s"
                  % (f["id"], f["shape"], f["claim"][:70]))
        print("DRY RUN: no API calls made.")
        print("thresholds: supported>=%.2f cross_session>=%.2f"
              % (SUPPORTED_THRESHOLD, CROSS_SESSION_THRESHOLD))
        return

    out = {"thresholds": {"supported": SUPPORTED_THRESHOLD,
                          "cross_session": CROSS_SESSION_THRESHOLD},
           "model": SNAP_MODEL, "verdicts": []}
    for f in findings:
        resp = ask_snap(build_state(f))
        answers = resp.get("answers", {})
        sup = answers.get("supported", {}).get("noul", 0.0)
        cross = answers.get("cross_session", {}).get("noul", 0.0)
        out["verdicts"].append({"id": f["id"], "shape": f["shape"],
                                "claim": f["claim"], "supported_p": sup,
                                "cross_session_p": cross, "verdict": verdict(sup, cross)})
        print("  %-28s supported=%.3f cross_session=%.3f -> %s"
              % (f["id"], sup, cross, verdict(sup, cross)))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2))
    acc = sum(1 for v in out["verdicts"] if v["verdict"] == "accepted")
    print("accepted: %d / %d" % (acc, len(out["verdicts"])))


if __name__ == "__main__":
    sys.exit(main())
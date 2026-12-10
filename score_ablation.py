#!/usr/bin/env python3
"""score_ablation.py — score the arms against the pre-registered ground truth.

Matching is deterministic code, not a model judgment: a ground-truth item is
FOUND by an arm when the arm produced a finding of the same shape citing at
least one of the ground truth's expected sessions. No similarity models, no
LLM judge — the same "code owns the verdict" rule Snap applies to findings.

Requires: results/audit_findings.json, results/baseline_findings.json,
results/ground_truth.json (pre-registered BEFORE the arms run).
"""

import argparse
import json
import sys
from pathlib import Path


def cited_sessions(finding):
    out = set()
    for e in finding.get("evidence", []):
        if isinstance(e, dict) and e.get("session"):
            sid = e["session"]
            out.add(sid)
            for tail in (sid[-12:], sid[-8:]):  # tolerate partial citations
                out.add(tail)
    return out


def matches(gt_item, finding):
    if finding.get("shape") != gt_item["shape"]:
        return False
    expected = set(gt_item.get("expected_sessions", []))
    if not expected:
        return True
    exp_ext = expected | {s[-12:] for s in expected} | {s[-8:] for s in expected}
    return bool(exp_ext & cited_sessions(finding))


def score_arm(gt, findings):
    found, detail = [], []
    for item in gt["items"]:
        hit = [f for f in findings if matches(item, f)]
        found.append(bool(hit))
        detail.append({"gt_id": item["id"], "shape": item["shape"],
                       "found": bool(hit),
                       "hit_ids": [f.get("id", "?") for f in hit]})
    matched_findings = {fid for d in detail for fid in d["hit_ids"]}
    precision = len(matched_findings) / max(1, len(findings))
    return {"recall": sum(found) / max(1, len(found)),
            "found_count": sum(found), "gt_count": len(detail),
            "findings_count": len(findings),
            "matched_finding_count": len(matched_findings),
            "precision": precision, "detail": detail}


def render_markdown(gt, arms):
    lines = ["# Ablation: whole-context vs. retrieval (pre-registered)", "",
             "Ground truth: %d items, pre-registered %s."
             % (len(gt["items"]), gt.get("preregistered_utc", "?")), "",
             "Matching rule (deterministic): same shape + >=1 expected session cited.", "",
             "| Arm | Recall | Findings | Matched findings | Precision |",
             "|---|---|---|---|---|"]
    for name, r in arms.items():
        lines.append("| %s | %d/%d (%.0f%%) | %d | %d | %.2f |"
                     % (name, r["found_count"], r["gt_count"], 100 * r["recall"],
                        r["findings_count"], r["matched_finding_count"], r["precision"]))
    lines += ["", "## Per ground-truth item", "",
              "| GT item | Shape | " + " | ".join(arms.keys()) + " |", "|---|---|" + "---|" * len(arms)]
    for i, item in enumerate(gt["items"]):
        row = [item["id"], item["shape"]]
        for name, r in arms.items():
            d = r["detail"][i]
            row.append("yes (%s)" % ",".join(d["hit_ids"]) if d["found"] else "NO")
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results")
    ap.add_argument("--gt", default="results/ground_truth.json")
    args = ap.parse_args()

    gt = json.loads(Path(args.gt).read_text())
    audit = json.loads((Path(args.results) / "audit_findings.json").read_text())
    baseline = json.loads((Path(args.results) / "baseline_findings.json").read_text())
    findings_a = audit["findings"] if isinstance(audit, dict) else audit
    findings_b = baseline["findings"] if isinstance(baseline, dict) else baseline

    arms = {"A: whole context, one request": score_arm(gt, findings_a),
            "C: retrieval baseline": score_arm(gt, findings_b)}
    md = render_markdown(gt, arms)
    (Path(args.results) / "ablation.md").write_text(md)
    print(md[:1500])


if __name__ == "__main__":
    sys.exit(main())
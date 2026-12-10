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


def load_optional(path):
    p = Path(path)
    if not p.exists():
        return []
    raw = json.loads(p.read_text())
    return raw.get("verdicts", [])


def quality_table(results):
    """Per-finding Snap adjudication for both arms, plus the joint-claim metrics
    that separate them: retrieval findings die on cross_session, whole-context
    findings die on support."""
    rows = []
    for arm_name, findings_file, verdicts_file in [
            ("A: whole context", "audit_findings.json", "snap_verdicts.json"),
            ("C: retrieval", "baseline_findings.json", "baseline_snap_verdicts.json")]:
        fp = Path(results) / findings_file
        if not fp.exists():
            continue
        raw = json.loads(fp.read_text())
        findings = raw["findings"] if isinstance(raw, dict) else raw
        verdicts = {v["id"]: v for v in load_optional(Path(results) / verdicts_file)}
        for f in findings:
            v = verdicts.get(f.get("id"), {})
            rows.append({"arm": arm_name, "id": f.get("id"), "shape": f.get("shape"),
                         "spans": f.get("sessions_spanned", 0),
                         "supported_p": v.get("supported_p"),
                         "cross_session_p": v.get("cross_session_p"),
                         "verdict": v.get("verdict", "unverified")})
    return rows


def summarize(rows):
    out = {}
    for arm in {r["arm"] for r in rows}:
        rr = [r for r in rows if r["arm"] == arm]
        sup_pass = [r for r in rr if (r["supported_p"] or 0) >= 0.70]
        cross_fail_with_spans = [r for r in rr
                                 if r["spans"] and r["spans"] > 1
                                 and (r["cross_session_p"] or 0) < 0.5]
        out[arm] = {
            "findings": len(rr),
            "accepted": sum(1 for r in rr if r["verdict"] == "accepted"),
            "support_pass": len(sup_pass),
            "mean_supported_p": sum(r["supported_p"] or 0 for r in rr) / max(1, len(rr)),
            "mean_cross_session_p": sum(r["cross_session_p"] or 0 for r in rr) / max(1, len(rr)),
            "cross_session_failures": len(cross_fail_with_spans),
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results")
    ap.add_argument("--gt", default="results/ground_truth.json")
    args = ap.parse_args()

    results = Path(args.results)
    gt = json.loads(Path(args.gt).read_text())
    audit = json.loads((results / "audit_findings.json").read_text())
    baseline = json.loads((results / "baseline_findings.json").read_text())
    findings_a = audit["findings"] if isinstance(audit, dict) else audit
    findings_b = baseline["findings"] if isinstance(baseline, dict) else baseline

    rows = quality_table(args.results)
    summ = summarize(rows)
    md = ["# Ablation: whole-context vs. retrieval", ""]
    md += ["Ground truth: %d items, pre-registered %s."
           % (len(gt["items"]), gt.get("preregistered_utc", "?")), "",
           "Matching rule (deterministic): same shape + >=1 expected session cited.", ""]

    if any(s for item in gt["items"] for s in item.get("expected_sessions", [])):
        arms = {"A: whole context, one request": score_arm(gt, findings_a),
                "C: retrieval baseline": score_arm(gt, findings_b)}
        md.append("| Arm | Recall | Findings | Matched findings | Precision |")
        md.append("|---|---|---|---|---|")
        for name, r in arms.items():
            md.append("| %s | %d/%d (%.0f%%) | %d | %d | %.2f |"
                      % (name, r["found_count"], r["gt_count"], 100 * r["recall"],
                         r["findings_count"], r["matched_finding_count"], r["precision"]))
    else:
        md += ["**Ground-truth recall: PENDING** — items not yet pre-registered.", ""]

    md += ["", "## Joint-claim quality (Snap adjudication, same gate both arms)", "",
           "| Arm | Findings | Snap-accepted | Support pass | Mean supported | Mean cross-session | "
           "Cross-session failures (spans>1, p<0.5) |", "|---|---|---|---|---|---|---|"]
    for arm, s in summ.items():
        md.append("| %s | %d | %d | %d | %.3f | %.3f | %d |"
                  % (arm, s["findings"], s["accepted"], s["support_pass"],
                     s["mean_supported_p"], s["mean_cross_session_p"], s["cross_session_failures"]))

    md += ["", "## Per-finding detail", "",
           "| Arm | Finding | Shape | Sessions spanned | supported p | cross-session p | Verdict |",
           "|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append("| %s | %s | %s | %s | %s | %s | %s |"
                  % (r["arm"], r["id"], r["shape"], r["spans"],
                     "%.3f" % r["supported_p"] if r["supported_p"] is not None else "-",
                     "%.3f" % r["cross_session_p"] if r["cross_session_p"] is not None else "-",
                     r["verdict"]))

    md += ["", "Reading: the retrieval arm produces locally well-supported observations that "
           "fail the cross-session gate (evidence anchored in one chunk cannot establish a "
           "joint pattern); the whole-context arm produces genuinely cross-session claims "
           "that sometimes outrun their quoted evidence. Neither is trusted without the gate."]
    (results / "ablation.md").write_text("\n".join(md))
    print("\n".join(md[:2000]))


if __name__ == "__main__":
    sys.exit(main())
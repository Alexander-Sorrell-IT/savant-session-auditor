#!/usr/bin/env python3
"""report.py — render the audit into a single self-contained HTML artifact.

Reads results/audit_findings.json (+ optional snap_verdicts.json and ablation.md)
and corpus manifest stats; writes results/report.html. Stdlib only. Accent color
is Subquadratic's own brand orange (#ea5324).

    python3 report.py
"""

import html
import json
import sys
from pathlib import Path

ACCENT = "#ea5324"
INK = "#111111"


def esc(s):
    return html.escape(str(s))


def chip(verdict):
    if verdict == "accepted":
        return '<span class="chip acc">SNAP ACCEPTED</span>'
    if verdict == "rejected":
        return '<span class="chip rej">SNAP REJECTED</span>'
    return ""


def load_json(path, default=None):
    p = Path(path)
    return json.loads(p.read_text()) if p.exists() else default


def render_finding(f, v):
    rows = []
    for e in f.get("evidence", [])[:8]:
        if isinstance(e, dict):
            rows.append('<div class="ev"><span class="sid">%s</span> %s</div>'
                        % (esc(e.get("session", "?")), esc(e.get("anchor", ""))))
        else:
            rows.append('<div class="ev">%s</div>' % esc(e))
    return """
    <div class="card">
      <div class="cardhead">
        <span class="shape">%s</span>%s
        <span class="conf">%s confidence</span>
      </div>
      <div class="claim">%s</div>
      <div class="meta">spans %s session(s) across %s month(s)</div>
      <div class="evs">%s</div>
      %s
    </div>""" % (esc(f.get("shape", "?")), chip(v),
                 esc(f.get("confidence", "?")), esc(f.get("claim", "")),
                 esc(f.get("sessions_spanned", "?")),
                 ",".join(f.get("months_spanned", [])) or "?",
                 "".join(rows),
                 ('<div class="pb">&#8594; %s</div>' % esc(f.get("playbook_action", "")))
                 if f.get("playbook_action") else "")


def main():
    results = Path("results")
    audit = load_json(results / "audit_findings.json")
    if audit is None:
        raise SystemExit("FATAL: results/audit_findings.json not found — run the audit first")
    findings = audit["findings"] if isinstance(audit, dict) else audit
    verdicts = {v["id"]: v for v in (load_json(results / "snap_verdicts.json") or {}).get("verdicts", [])}
    manifest = load_json("corpus/manifest.json") or {}
    ablation = (results / "ablation.md")
    ablation_md = ablation.read_text() if ablation.exists() else None

    shapes = {}
    for f in findings:
        shapes.setdefault(f.get("shape", "?"), []).append(f)

    cards = "".join(render_finding(f, verdicts.get(f.get("id"), {}).get("verdict"))
                    for f in findings)
    play = "".join("<li>%s</li>" % esc(p) for p in audit.get("playbook", []) if isinstance(p, str))
    accepted = sum(1 for v in verdicts.values() if v.get("verdict") == "accepted")
    verdict_line = ("Snap adjudication: %d accepted / %d findings"
                    % (accepted, len(verdicts))) if verdicts else "Snap adjudication: pending"

    ablation_html = ""
    if ablation_md:
        ablation_html = ('<h2>Ablation</h2><pre class="abl">%s</pre>' % esc(ablation_md))

    doc = """<!doctype html>
<html><head><meta charset="utf-8"><title>session audit</title>
<style>
  body { font-family: -apple-system, "SF Mono", Menlo, monospace; background:#fafafa;
         color:%(ink)s; max-width: 860px; margin: 40px auto; padding: 0 20px; line-height: 1.5; }
  h1 { font-size: 22px; border-bottom: 3px solid %(accent)s; padding-bottom: 8px; }
  h2 { font-size: 15px; text-transform: uppercase; letter-spacing: .08em; color:%(accent)s;
       margin-top: 36px; }
  .sub { color:#666; font-size: 13px; }
  .card { border: 1px solid #e2e2e2; border-left: 4px solid %(accent)s; background: #fff;
          padding: 14px 16px; margin: 14px 0; }
  .cardhead { display: flex; gap: 10px; align-items: baseline; font-size: 12px;
              text-transform: uppercase; letter-spacing: .06em; }
  .shape { color: %(accent)s; font-weight: 700; }
  .conf { color:#999; margin-left: auto; }
  .claim { font-size: 16px; margin: 8px 0 4px; font-weight: 600; }
  .meta { color:#777; font-size: 12px; margin-bottom: 8px; }
  .evs { font-size: 13px; }
  .ev { border-left: 2px solid #eee; padding: 2px 10px; margin: 4px 0; color:#333; }
  .sid { color:#999; font-size: 11px; }
  .pb { margin-top: 8px; font-size: 13px; color: %(accent)s; }
  .chip { font-size: 10px; padding: 2px 7px; border-radius: 9px; }
  .acc { background:#e8f4e8; color:#2c6b2c; }
  .rej { background:#fbe9e7; color:#a33; }
  .abl { background:#fff; border:1px solid #e2e2e2; padding:12px; font-size:12px;
         white-space: pre-wrap; }
  footer { margin-top: 48px; font-size: 11px; color:#999; border-top: 1px solid #e2e2e2;
           padding-top: 10px; }
</style></head><body>
<h1>Session audit &#8212; %(sessions)s sessions, ~%(toks)s tokens, one request</h1>
<div class="sub">%(verdict)s &nbsp;|&nbsp; %(months)s months of agent history &nbsp;|&nbsp;
tokens are SubQ usage.prompt_tokens from the live run where available</div>
%(cards)s
<h2>Playbook</h2>
<ul>%(play)s</ul>
%(ablation)s
<footer>Generated by report.py. Corpus is local-only and never published; this report is
the public artifact. Built for The Contextmaxxing Competition.</footer>
</body></html>""" % {
        "ink": INK, "accent": ACCENT, "sessions": len(findings) and len(findings) or 0,
        "toks": f"{manifest.get('verified_prompt_tokens') or manifest.get('total_est_tokens', 0):,}",
        "verdict": verdict_line,
        "months": ",".join(audit.get("corpus_months", [])) or "?",
        "cards": cards, "play": play or "<li>(pending)</li>", "ablation": ablation_html}

    out = results / "report.html"
    out.write_text(doc, encoding="utf-8")
    print("wrote %s (%d findings, %d bytes)" % (out, len(findings), len(doc)))


if __name__ == "__main__":
    sys.exit(main())
#!/usr/bin/env python3
"""pressure_test.py — re-derive every public claim from the artifacts.

Each test recomputes a claim from results/, corpus/manifest.json, or the raw API
responses. If a number in the post or README drifts from the artifacts, this fails.
Judges can run it (the parts that need the local corpus say so cleanly).

    python3 pressure_test.py
"""

import json
import subprocess
import sys
from pathlib import Path

PASS, FAIL = [], []


def check(name, condition, detail=""):
    (PASS if condition else FAIL).append(name)
    print("%s %-58s %s" % ("PASS" if condition else "FAIL", name, detail))


def main():
    # --- authoritative token counts come from SubQ, not estimates --------------
    audit = json.loads(Path("results/audit_raw_response.json").read_text())
    base = json.loads(Path("results/baseline_raw_response.json").read_text())
    check("audit prompt_tokens = 2,561,048 (the post's headline number)",
          audit["usage"]["prompt_tokens"] == 2561048,
          format(audit["usage"]["prompt_tokens"], ","))
    check("baseline prompt_tokens = 68,046 (the retrieval arm)",
          base["usage"]["prompt_tokens"] == 68046, format(base["usage"]["prompt_tokens"], ","))

    # --- findings and the gate ---------------------------------------------------
    findings = json.loads(Path("results/audit_findings.json").read_text())["findings"]
    verdicts = {v["id"]: v for v in json.loads(Path("results/snap_verdicts.json").read_text())["verdicts"]}
    check("6 findings, all six shapes",
          len(findings) == 6 and len({f["shape"] for f in findings}) == 6)
    accepted = [i for i, v in verdicts.items() if v["verdict"] == "accepted"]
    check("3 of 6 accepted by Snap (F4, F5, F6)", len(accepted) == 3, str(accepted))
    f2 = verdicts["F2"]
    check("F2 rejected on the pre-registered 0.70 support threshold",
          f2["verdict"] == "rejected" and f2["supported_p"] < 0.70,
          "supported=%.3f" % f2["supported_p"])
    import verify_findings
    check("the gate's thresholds are constants in code, not per-finding",
          verify_findings.SUPPORTED_THRESHOLD == 0.70 and
          verify_findings.CROSS_SESSION_THRESHOLD == 0.60)

    # --- the falsification claim --------------------------------------------------
    man = json.loads(Path("corpus/manifest.json").read_text())
    import re, hashlib
    fps = set()
    for s in man["sessions"]:
        p = Path("corpus") / ("%s__%s.txt" % (s["source"], s["session"]))
        if not p.exists():
            continue
        t = p.read_text()
        t = re.sub(r"--- \[(?:user|assistant)\][^\n]*---\n", "", t)
        fps.add(hashlib.sha1(" ".join(t.split()).lower()[:1200].encode()).hexdigest())
    check("corpus fingerprint check: 85 records, 85 distinct, zero replays",
          len(fps) == len(man["sessions"]) == 85, "%d distinct of %d" % (len(fps), len(man["sessions"])))

    # --- the ablation numbers -------------------------------------------------------
    abl = Path("results/ablation.md").read_text()
    a_row = [l for l in abl.splitlines() if l.startswith("| A: whole context")][0]
    c_row = [l for l in abl.splitlines() if l.startswith("| C: retrieval")][0]
    a_cross = float(a_row.split("|")[6])
    c_cross = float(c_row.split("|")[6])
    check("mean cross-session probability: whole context 0.876 vs retrieval 0.570",
          abs(a_cross - 0.876) < 0.005 and abs(c_cross - 0.570) < 0.005,
          "%.3f vs %.3f" % (a_cross, c_cross))

    # --- corpus policy --------------------------------------------------------------
    sources = {s["source"] for s in man["sessions"]}
    tok_by_source = {}
    for s in man["sessions"]:
        tok_by_source[s["source"]] = tok_by_source.get(s["source"], 0) + s["est_tokens"]
    total_tok = sum(tok_by_source.values())
    max_share = max(tok_by_source.values()) / total_tok
    check("corpus: 85 sessions from both log sources, no source over 75% of the TOKEN budget",
          len(sources) == 2 and max_share <= 0.75,
          "token shares: %s (max %.0f%%)" % ({k: "%.0f%%" % (100 * v / total_tok)
                                              for k, v in tok_by_source.items()}, 100 * max_share))
    check("corpus estimate is calibrated (not the discredited chars/4)",
          "calibrated" in man["token_count_method"])
    check("authoritative count recorded back into the manifest",
          man.get("verified_prompt_tokens") == 2561048)

    # --- the "32 sessions, four months" claim in the auditor post ----------------------
    browser_sessions, months = set(), set()
    for s in man["sessions"]:
        p = Path("corpus") / ("%s__%s.txt" % (s["source"], s["session"]))
        if not p.exists():
            continue
        t = p.read_text()
        m = re.search(r"ts=(\d{4}-\d{2})", t)
        if re.search(r"(?i)(cdp|playwright|chrome profile|browser extension|remote-debugging|profile 1|profile 2)", t):
            browser_sessions.add(s["session"])
            if m:
                months.add(m.group(1))
    check("the post's '32 sessions in four months' claim re-derives from the corpus",
          len(browser_sessions) == 32 and len(months) == 4,
          "%d sessions across %s" % (len(browser_sessions), sorted(months)))

    # --- reproducibility ----------------------------------------------------------------
    r = subprocess.run([sys.executable, "run_audit.py", "--dry-run", "--corpus", "/nonexistent"],
                       capture_output=True, text=True)
    check("dry-run fails cleanly when the machine-local corpus is absent",
          r.returncode != 0 and "manifest.json not found" in r.stdout + r.stderr)
    r2 = subprocess.run([sys.executable, "report.py"], capture_output=True, text=True)
    check("report.py regenerates from committed results", r2.returncode == 0)
    # NB: the pattern requires a real key shape, and the home path is built at
# runtime, so this file's own test patterns can't match themselves
    import os as _os
    leak_pat = r"sk-proj-[A-Za-z0-9]{20,}"
    home_pat = "/Users/" + _os.environ.get("USER", "")
    grep = subprocess.run(["git", "grep", "-lE", "%s|%s|SUBQ_API_KEY=[^f]" % (leak_pat, home_pat)],
                          capture_output=True, text=True).stdout.strip().splitlines()
    hits = [h for h in grep if "pressure_test.py" not in h]
    check("no key or home path tracked (the run_audit hit is the env-var name only)",
          hits in ([], ["run_audit.py"]),
          str(hits))
    tracked = subprocess.run(["git", "ls-files"], capture_output=True, text=True).stdout
    check("no .env, pycache, frames, or corpus tracked",
          not any(x in tracked for x in (".env\n", "__pycache__", "frames/", "corpus/")))

    print("\n%d passed, %d failed" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAILED:", ", ".join(FAIL))
        sys.exit(1)


if __name__ == "__main__":
    main()
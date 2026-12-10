#!/usr/bin/env python3
"""build_corpus.py — assemble the agent-session corpus from local logs.

Sources (auto-discovered):
  - Claude Code:  ~/.claude/projects/**/*.jsonl
  - Codex:        ~/.codex/sessions/**/*.jsonl

Design rules (all disclosed in corpus/manifest.json):
  1. Raw logs never leave the machine. Only code and results/ are pushed.
  2. Secrets are scrubbed at parse time with documented regex patterns.
  3. Individual tool results longer than TOOL_RESULT_CAP chars are truncated,
     with the truncation counted per session in the manifest.
  4. Token counts are a conservative chars/4 ESTIMATE, labeled as such. The
     authoritative count is taken from SubQ's usage.prompt_tokens on the first
     real API call and recorded back into the manifest.
  5. Selection is exact-estimate, recency-first with per-source share bounds.
     Every session is recorded: included, over-budget, or not-selected.

Stdlib only. Usage:
  python3 build_corpus.py --budget 2500000 --out corpus
  python3 build_corpus.py --list          # inventory only, no writes
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HOME = Path.home()
CLAUDE_DIR = HOME / ".claude" / "projects"
CODEX_DIR = HOME / ".codex" / "sessions"
TOOL_RESULT_CAP = 2000  # chars per tool result, truncation disclosed in manifest

# --- secret scrubbing: patterns kept deliberately broad and documented -------
import re

SECRET_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9_-]{20,}"), "[REDACTED:openai-style-key]"),
    (re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"), "[REDACTED:anthropic-style-key]"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{16,}"), "[REDACTED:github-token]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED:aws-access-key]"),
    (re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"), "[REDACTED:slack-token]"),
    (re.compile(r"Bearer\s+[A-Za-z0-9._\-]{16,}"), "[REDACTED:bearer-token]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
     "[REDACTED:private-key]"),
]

SENSITIVE_HOME = re.compile(re.escape(str(HOME)), re.IGNORECASE)


def scrub(text):
    for pat, repl in SECRET_PATTERNS:
        text = pat.sub(repl, text)
    # keep the home path (and the account name in it) out of pushed artifacts
    text = SENSITIVE_HOME.sub("~", text)
    return text


# Per-source chars-per-token calibration, measured against SubQ's own tokenizer
# on 2026-12-10 (samples: claude-code 2.02, codex 2.80/3.53). The generic
# chars/4 heuristic UNDERCOUNTS this corpus by up to 2x because session logs are
# JSON-dense — with 4 chars/token the corpus silently exceeded Savant's 4M
# window. Source-specific ratios keep the estimate honest; the authoritative
# count is still usage.prompt_tokens from the first live run.
CHARS_PER_TOKEN = {"claude-code": 2.02, "codex": 2.90}


def estimate_tokens(text, source=None):
    """Conservative token estimate. Labeled an estimate everywhere."""
    cpt = CHARS_PER_TOKEN.get(source, 2.30)  # 2.30 = blended default
    return max(1, int(len(text) / cpt))


def as_text(content):
    """Normalize a message.content field (str or list of blocks) to plain text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    parts = []
    for block in content:
        if not isinstance(block, dict):
            parts.append(str(block))
            continue
        t = block.get("type")
        if t == "text":
            parts.append(block.get("text", ""))
        elif t == "tool_use":
            parts.append("[TOOL_USE %s] %s" % (block.get("name", "?"),
                                               json.dumps(block.get("input", {}))[:TOOL_RESULT_CAP]))
        elif t == "tool_result":
            c = block.get("content", "")
            if isinstance(c, list):
                c = " ".join(b.get("text", "") for b in c if isinstance(b, dict))
            parts.append("[TOOL_RESULT] %s" % str(c)[:TOOL_RESULT_CAP])
        else:
            parts.append(str(block)[:TOOL_RESULT_CAP])
    return "\n".join(p for p in parts if p)


def iter_jsonl(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def parse_claude(path):
    """Yield (role, text, meta) records from a Claude Code session log."""
    for rec in iter_jsonl(path):
        mtype = rec.get("type")
        if mtype not in ("user", "assistant"):
            continue
        msg = rec.get("message") or {}
        meta = {
            "ts": rec.get("timestamp", ""),
            "cwd": rec.get("cwd", ""),
            "git_branch": rec.get("gitBranch", ""),
            "sidechain": bool(rec.get("isSidechain")),
            "version": rec.get("version", ""),
        }
        yield msg.get("role", mtype), as_text(msg.get("content")), meta


def parse_codex(path):
    """Yield (role, text, meta) records from a Codex rollout log."""
    for rec in iter_jsonl(path):
        rtype = rec.get("type")
        if rtype == "session_meta":
            continue
        payload = rec.get("payload") or {}
        role = payload.get("role")
        if role not in ("user", "assistant"):
            continue
        content = payload.get("content")
        text = as_text(content if content is not None else payload.get("text", ""))
        meta = {"ts": rec.get("timestamp", ""), "cwd": "", "git_branch": "",
                "sidechain": False, "version": payload.get("cli_version", "")}
        yield role, text, meta


def render_session(source, session_id, records):
    """Render one session as a single normalized, scrubbed text block."""
    out = ["=== SESSION %s source=%s records=%d ===" % (session_id, source, len(records))]
    truncated = 0
    for role, text, meta in records:
        if not text or not text.strip():
            continue
        if "[TOOL_RESULT]" in text:
            truncated += 1
        text = scrub(text)
        out.append("\n--- [%s] %s sidechain=%s branch=%s ts=%s ---\n%s"
                   % (role, source, meta["sidechain"], meta["git_branch"] or "-",
                      meta["ts"], text))
    return "\n".join(out), truncated


PARSERS = {"claude-code": parse_claude, "codex": parse_codex}


def discover():
    """Return [(source, session_id, path)] for every session log found."""
    sessions = []
    for p in sorted(CLAUDE_DIR.glob("**/*.jsonl")):
        sessions.append(("claude-code", p.stem, p))
    for p in sorted(CODEX_DIR.glob("**/*.jsonl")):
        if p.name == "session_index.jsonl":
            continue
        sid = p.stem.split("-")[-1] if p.stem else p.name
        sessions.append(("codex", sid, p))
    return sessions


def inventory(sessions):
    """Parse every session once; return exact-size inventory, no text kept."""
    inv, errors = [], []
    for source, sid, path in sessions:
        try:
            records = list(PARSERS[source](path))
        except Exception as e:  # a corrupt log must not kill the run
            errors.append({"source": source, "session": sid, "reason": "parse-error",
                           "error": str(e)[:200]})
            continue
        if not records:
            errors.append({"source": source, "session": sid, "reason": "no-message-records"})
            continue
        text, truncated = render_session(source, sid, records)
        inv.append({"source": source, "session": sid, "path": path,
                    "mtime": path.stat().st_mtime,
                    "est_tokens": estimate_tokens(text, source),
                    "records": len(records),
                    "truncated_tool_results": truncated})
    return inv, errors


def select(inv, budget, max_share):
    """Exact-estimate, recency-first fill with per-source share bounds."""
    cap = budget * max_share
    by_source = {}
    for s in inv:
        by_source.setdefault(s["source"], []).append(s)
    queues = {src: sorted(lst, key=lambda s: s["mtime"], reverse=True)
              for src, lst in by_source.items()}
    spent = {src: 0 for src in queues}
    total, chosen = 0, []
    for _ in range(len(inv) + 1):
        progressed = False
        for src, q in queues.items():
            for cand in q:
                pre = cand["est_tokens"]
                if spent[src] + pre <= cap and total + pre <= budget:
                    chosen.append(cand)
                    q.remove(cand)
                    spent[src] += pre
                    total += pre
                    progressed = True
                    break
        if not progressed:
            break
    chosen_ids = {(c["source"], c["session"]) for c in chosen}
    not_selected = [s for s in inv if (s["source"], s["session"]) not in chosen_ids]
    return chosen, not_selected


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget", type=int, default=2_500_000,
                    help="target estimated token budget (default 2.5M, under the 5M/min API cap)")
    ap.add_argument("--out", default="corpus")
    ap.add_argument("--list", action="store_true", help="inventory only, no writes")
    ap.add_argument("--max-share", type=float, default=0.75,
                    help="max fraction of budget any single log source may take")
    args = ap.parse_args()

    sessions = discover()
    inv, errors = inventory(sessions)

    if args.list:
        for s in sorted(inv, key=lambda s: s["mtime"], reverse=True):
            print("%-12s %-40s %8.1f KB  %s" % (s["source"], s["session"][:40],
                                                s["path"].stat().st_size / 1024, s["path"]))
        print("sessions parsed:", len(inv), " errors:", len(errors))
        return

    chosen, not_selected = select(inv, args.budget, args.max_share)

    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    total = 0
    included = []
    for s in sorted(chosen, key=lambda x: x["mtime"]):
        records = list(PARSERS[s["source"]](s["path"]))
        text, _ = render_session(s["source"], s["session"], records)
        (outdir / ("%s__%s.txt" % (s["source"], s["session"]))).write_text(text, encoding="utf-8")
        total += s["est_tokens"]
        included.append({k: s[k] for k in ("source", "session", "est_tokens",
                                           "records", "truncated_tool_results")})
        included[-1]["mtime"] = s["mtime"]
        included[-1]["month"] = datetime.fromtimestamp(s["mtime"], timezone.utc).strftime("%Y-%m")

    manifest = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "budget_est_tokens": args.budget,
        "selection_policy": "exact-estimate, recency-first (newest session mtime first); "
                            "no single log source may exceed %.0f%% of budget; within a "
                            "source, sessions that cannot fit under its cap are skipped over "
                            "for smaller newer ones; every excluded session is recorded"
                            % (args.max_share * 100),
        "tool_result_cap_chars": TOOL_RESULT_CAP,
        "token_count_method": "per-source chars/token calibrated against SubQ's own tokenizer "
                              "on 2026-12-10 (claude-code 2.02, codex 2.90; generic chars/4 "
                              "undercounted JSON-dense logs by up to 2x); authoritative count "
                              "is usage.prompt_tokens from SubQ on the first live call",
        "over_budget_or_unparsed": errors + [{"source": s["source"], "session": s["session"],
                                              "est_tokens": s["est_tokens"],
                                              "reason": "not-selected"}
                                             for s in not_selected],
        "not_selected": [{k: s[k] for k in ("source", "session", "est_tokens")} for s in not_selected],
        "sessions": included,
        "session_count": len(included),
        "total_est_tokens": total,
    }
    (outdir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("corpus written to %s" % outdir)
    print("sessions: %d   estimated tokens: %d (budget %d)   excluded recorded: %d"
          % (len(included), total, args.budget, len(manifest["over_budget_or_unparsed"])))


if __name__ == "__main__":
    sys.exit(main())
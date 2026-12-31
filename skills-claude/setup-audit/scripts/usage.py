#!/usr/bin/env python3
"""Count MCP, skill, agent and slash-command use in Claude Code transcripts.

  usage.py [--since YYYY-MM-DD]

Prints the period the transcripts really cover: "never used" means in that
period only. Calls copied into a resumed session are counted once.
"""
import argparse
import collections
import glob
import json
import os
import re

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--since", default="")
since = ap.parse_args().since
root = os.path.expanduser("~/.claude/projects")
files = glob.glob(root + "/**/*.jsonl", recursive=True)
tables = {k: collections.defaultdict(lambda: [0, set(), ""]) for k in ("MCP server", "Skill", "Agent", "Command")}
seen, first, last = set(), "9", ""


def add(table, key, session, ts):
    row = tables[table][key]
    row[0] += 1
    row[1].add(session)
    row[2] = max(row[2], ts[:10])


for f in files:
    session = os.path.relpath(f, root).split(os.sep)[1].replace(".jsonl", "")
    for line in open(f, errors="replace"):
        if '"tool_use"' not in line and "<command-name>" not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        ts, m = d.get("timestamp") or "", d.get("message")
        if not ts or ts[:10] < since or not isinstance(m, dict):
            continue
        first, last = min(first, ts), max(last, ts)
        c = m.get("content")
        if isinstance(c, str):
            if d.get("uuid") not in seen:
                seen.add(d.get("uuid"))
                for x in re.findall(r"<command-name>/?([^<]+)</command-name>", c):
                    add("Command", "/" + x, session, ts)
            continue
        for b in c if isinstance(c, list) else []:
            if not isinstance(b, dict) or b.get("type") != "tool_use" or b["id"] in seen:
                continue
            seen.add(b["id"])
            name, inp = b["name"], b.get("input") or {}
            if name.startswith("mcp__"):
                add("MCP server", name.split("__")[1], session, ts)
            elif name == "LSP":
                add("MCP server", "(built-in LSP tool)", session, ts)
            elif name == "Skill":
                add("Skill", str(inp.get("skill")), session, ts)
            elif name in ("Agent", "Task"):
                add("Agent", str(inp.get("subagent_type")), session, ts)

print("%d transcript files, covering %s to %s" % (len(files), first[:10], last[:10]))
for title, rows in tables.items():
    print("\n== " + title)
    for k, v in sorted(rows.items(), key=lambda x: -x[1][0]):
        print("%6d calls  %4d sessions  last %s  %s" % (v[0], len(v[1]), v[2], k))

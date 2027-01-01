#!/usr/bin/env python3
"""Tokens the first request carries, and which MCP servers start.

  footprint.py [--model sonnet] [--cwd DIR]

Sends one short prompt under four setups. The full setup starts every
configured MCP server and runs your hooks.
"""
import argparse
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--model", default="sonnet")
ap.add_argument("--cwd", default=os.getcwd())
a = ap.parse_args()
SETUPS = {"full": [], "no skills": ["--disable-slash-commands"], "no MCP": ["--strict-mcp-config"],
          "default (--safe-mode)": ["--safe-mode"]}


def probe(item):
    name, flags = item
    try:
        p = subprocess.run(["claude", "-p", "Reply with OK only.", "--model", a.model, "--output-format", "stream-json",
                            "--verbose", "--no-session-persistence", "--max-budget-usd", "1"] + flags,
                           cwd=a.cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=110)
    except subprocess.TimeoutExpired:
        return name, None, []
    events = [json.loads(l) for l in p.stdout.splitlines() if l.startswith("{")]
    init = next((e for e in events if e.get("subtype") == "init"), {})
    usage = next((e["message"]["usage"] for e in events if e.get("type") == "assistant"), None)
    tokens = usage and sum(usage.get(k) or 0 for k in
                           ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return name, tokens, init.get("mcp_servers", [])


with ThreadPoolExecutor(4) as ex:
    rows = list(ex.map(probe, SETUPS.items()))
for name, tokens, _ in rows:
    print("%-24s %s" % (name, "%d tokens" % tokens if tokens else "FAILED"))
print("\nMCP servers in the full setup ('pending' means still starting, so check those in a longer session):")
for s in rows[0][2]:
    print("  %-10s %s" % (s.get("status"), s.get("name")))

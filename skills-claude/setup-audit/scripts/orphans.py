#!/usr/bin/env python3
"""List orphaned script processes (parent PID 1) with their whole tree. Stops nothing.

An entry is a candidate, not a verdict: launchd and systemd services also have
parent PID 1. Find out what each one is before stopping it.
"""
import collections
import os
import re
import subprocess

ps = subprocess.run(["ps", "-axo", "pid=,ppid=,uid=,rss=,etime=,command="], capture_output=True, text=True).stdout
procs = {}
for line in ps.splitlines():
    f = line.split(None, 5)
    if len(f) == 6:
        procs[f[0]] = f
children = collections.defaultdict(list)
for f in procs.values():
    children[f[1]].append(f[0])


def tree(pid):
    out, stack = [], [pid]
    while stack:
        p = stack.pop()
        out.append(p)
        stack += children[p]
    return out


rows = []
for pid, f in procs.items():
    if f[1] == "1" and f[2] == str(os.getuid()) and re.match(r"\S*(node|python[\d.]*|uvx?|npx|npm|docker|bun|deno|java)\s", f[5], re.I):
        t = tree(pid)
        rows.append((sum(int(procs[p][3]) for p in t) / 1024, len(t), pid, f[4], f[5][:110]))
print("%d processes on the machine; %d orphan candidates holding %d processes, %d MB (shared memory counted more than once)"
      % (len(procs), len(rows), sum(r[1] for r in rows), sum(r[0] for r in rows)))
for mb, n, pid, age, cmd in sorted(rows, reverse=True):
    print("%7d MB  %4d procs  pid %-7s up %-12s %s" % (mb, n, pid, age, cmd))

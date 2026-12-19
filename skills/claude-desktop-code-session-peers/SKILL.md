---
name: claude-desktop-code-session-peers
description: |
  Claude desktop-app Code sessions are cross-session peers like terminal ones,
  and a new one can be started from outside the app with a claude:// deep link.
  Use when: (1) ListAgents shows a session you did not start in a terminal, or
  you need to message a session the user runs in the desktop app, (2) you want
  to start a Code session in the desktop app from a script, another session or
  a LaunchAgent, with the prompt already sent, (3) you launched one that way and
  need its peer name, (4) an empty "New session" in the app is missing from
  ListAgents. Covers the registry fields that mark a desktop session
  (entrypoint "claude-desktop"), the claude://code/new?q=...&folder=... link,
  how to find the session it started, worktree cwds, and why the call has to
  run in the user's GUI login session.
author: Claude Code
version: 1.0.0
date: 2026-12-19
source: https://github.com/voitta-ai/skillz
source_file: skills/claude-desktop-code-session-peers/SKILL.md
---

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/claude-desktop-code-session-peers/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

# Claude desktop Code sessions as peers

## Problem

The Claude desktop app runs Code sessions too. Nothing in the app says they
are reachable from terminal sessions, or that one can be started from
outside the app. Both are true on macOS: a desktop Code session registers in
the same peer address book, and a `claude://` link starts a new one with the
prompt already sent.

## Desktop sessions register like CLI ones

Each desktop Code session writes `~/.claude/sessions/<pid>.json`, the file
`ListAgents` reads for peers, with:

| Field | Desktop | Terminal |
|---|---|---|
| `entrypoint` | `"claude-desktop"` | `"cli"` |
| `kind` | `"interactive"` | `"interactive"` |
| `peerProtocol` | `1` | `1` |
| `messagingSocketPath` | `/tmp/cc-socks/<pid>.sock` | same |

So `ListAgents` lists them and `SendMessage` reaches them like any terminal
session. The process is the app's bundled `claude`
(`~/Library/Application Support/Claude/claude-code/<ver>/.../claude
--output-format stream-json --input-format stream-json ...`), a child of
`Claude.app/Contents/Helpers/disclaimer`.

**Nothing runs until the first message.** An empty "New session" in the app
has no process and no registry entry, so it is not a peer. Both appear after
the first message is sent.

## Starting one from outside the app

```bash
open 'claude://code/new?q=<url-encoded prompt>&folder=<url-encoded absolute path>'
```

- `prompt` works in place of `q`. `folder` can repeat. `file` is also
  accepted.
- The session starts in that folder with the prompt already sent, and
  registers within about 20 seconds.
- The routes are in the app's URL handler (`claudeURLHandler` in
  `Contents/Resources/app.asar`). Others there: `code/new?window=new`,
  `code/continue?session=last`, `code/needs-input`, `code/main-window`,
  `code/search`, and `claude://resume?session=<cli session id>`, which
  imports a CLI session into the app. Only `code/new` with `q`/`folder` was
  run; the others are known from the handler's code only.

### The caller does not choose the name

The peer name is the title the app generates from the prompt, recorded with
`nameSource: "user"`. A first message of "hi" got a derived
`<adjective>-<name>-<hash>` instead. There is no parameter for the name, and
no id comes back from `open`. To find the session you launched, watch for a
new registry file after the `open`:

- `entrypoint == "claude-desktop"`;
- `startedAt` (milliseconds since the epoch) after the time of the `open`;
- `cwd` equal to the folder you passed or inside it (see the next point).

These identify a candidate, not your session for certain: a session started
by hand at the same moment in the same folder also matches. So accept the
result only when exactly one entry matches. With two or more, nothing ties
either one to your launch: list them and let a person decide before sending
anything. Exit non-zero when `open` fails or nothing registers in time.

```bash
#!/bin/bash
# usage: launch-desktop-session.sh <absolute folder> <prompt>
folder=$1 prompt=$2
enc() { python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1],safe=""))' "$1"; }
t0=$(python3 -c 'import time;print(int(time.time()*1000))')
open "claude://code/new?q=$(enc "$prompt")&folder=$(enc "$folder")" || { echo "open failed" >&2; exit 1; }
python3 - "$t0" "$folder" <<'PY'
import glob, json, os, sys, time
t0, folder = int(sys.argv[1]), os.path.realpath(sys.argv[2])
deadline = time.time() + 60
while time.time() < deadline:
    found = []
    for p in glob.glob(os.path.expanduser("~/.claude/sessions/*.json")):
        try:
            d = json.load(open(p))
        except (OSError, ValueError):
            continue
        cwd = os.path.realpath(d.get("cwd", ""))
        if (d.get("entrypoint") == "claude-desktop" and d.get("startedAt", 0) >= t0
                and (cwd == folder or cwd.startswith(folder + os.sep))):
            found.append(d)
    if len(found) == 1:
        print(found[0]["name"], found[0]["pid"])
        sys.exit(0)
    if len(found) > 1:
        for d in found:
            print("candidate:", d["name"], d["pid"], d.get("cwd"), file=sys.stderr)
        print("more than one new desktop session in this folder; not choosing", file=sys.stderr)
        sys.exit(2)
    time.sleep(2)
print("no desktop session registered within 60 s", file=sys.stderr)
sys.exit(1)
PY
```

### The cwd may be a worktree

With the app's Worktree option on, the session's cwd was
`<folder>/.claude/worktrees/<generated>`, not the folder. Match the cwd by
path, as above, and name files in the prompt by absolute path, because a
relative path resolves inside the worktree.

### `open` needs the user's GUI login session

`open` hands the URL to Launch Services in the logged-in user's GUI session.
A per-user LaunchAgent runs there and should be able to call it; a
LaunchDaemon runs outside any user session and cannot. The LaunchAgent case
is not tested yet.

## Verification

Verified once on 2026-12-19: the link started a session with the prompt sent,
which registered within 20 seconds with `entrypoint: "claude-desktop"`,
`peerProtocol: 1`, an app-generated name (`nameSource: "user"`) and a cwd of
`<folder>/.claude/worktrees/<generated>`.

To check it again on a host with the desktop app: run the `open` line with a short prompt and
a folder, then call `ListAgents` from a terminal session. A new row should
appear within about 20 seconds, and its registry file should have
`entrypoint: "claude-desktop"` and a cwd under the folder.

## Notes

- Verified 2026-12-19 on macOS with Claude Code 2.1.353 inside the desktop
  app.
- The route list comes from reading the app bundle, not from documentation;
  a later app version can change it.

## Related

- `claude-code-cross-session-messaging`: how to talk to a session once it is a
  peer (replies, idle notices, unauthenticated senders).
- `rename-session`: the three names of a terminal session; a desktop session
  has no cmux tab, and its name comes from the app.

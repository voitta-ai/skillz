---
name: rename-session
description: |
  Show a Claude Code (or Codex) session's three names and set them to one
  value: the peer-address name that ListAgents and SendMessage use (Claude
  Code's session display name), the Remote Control session name, and the cmux
  name `<workspace>:<tab>`. When invoked, run the Procedure below: display the
  three names, then offer to rename all of them to one of them, to a new name,
  or to leave them. Use when: (1) the user invokes it to see or change this
  session's name; (2) ListAgents shows a session under a folder-derived name
  ("hq-3c") while its cmux tab has a meaningful one; (3) a peer reports "no
  session named X" although X is on screen; (4) after a rename, a peer's next
  SendMessage fails with "No agent named ... is reachable"; (5) you want every
  session opened in cmux named once at launch; (6) you need to know which live
  session sits in which cmux tab. Ships scripts/cc and scripts/cx (launch
  wrappers that set all three from one value), scripts/cc-names (show / set /
  who / pick / sync) and scripts/cc-who.
author: Claude Code
version: 2.0.0
date: 2026-12-18
source: two sessions on one machine (a ctox session and a cmux session) reconciling names after a peer routed around an unfindable session; mechanism built and verified in the cmux session
source_file: skills/rename-session/SKILL.md
---

> **Canonical source.** `voitta-ai/skillz`, `skills/rename-session/SKILL.md`.

# Rename session: three names, one value

## Procedure (when invoked)

1. **Display all three names** with `cc-names show`:

   ```
   session name:   <name> (user|derived)
   remote control: <name> (launch name; ...) | not readable locally; it follows the session name unless set with /remote-control <name>
   cmux:           <workspace>:<tab> | not in cmux
   ```

   Claude Code stores no live Remote Control name locally. The only readable
   value is a `--remote-control <name>` launch argument, which `/remote-control`
   may have changed since. So treat "not readable" as unknown, not as "none",
   and a launch name as possibly stale.
2. **Ask one multiple-choice question** (Claude Code: `AskUserQuestion`; a host
   without one: a numbered list in the reply):
   - rename all to the session name;
   - rename all to the Remote Control name, only when it was readable;
   - rename all to the cmux name, only when in cmux;
   - a new name (the free-text answer);
   - do nothing.

   Offer each distinct name once. When all of them already agree, say so and
   ask only whether to set a new name.
3. **Apply the choice** with `cc-names set <NAME>`. It renames the cmux tab so
   that `<workspace>:<tab>` equals NAME (a leading `<workspace>:` is the
   workspace's part; the workspace itself is never renamed, because other tabs
   share it), then prints the slash commands that change the other two. Hand
   those lines to the user verbatim:
   - `/rename <NAME>` for the session name: a user slash command, which the
     model cannot run and nothing outside the session can trigger;
   - `/remote-control <NAME>` only when Remote Control was named apart from the
     session; otherwise it follows `/rename`.
4. **Re-run `cc-names show`** after the user has typed them, and confirm that
   the three agree.

A rename stops the old name resolving for peers at once: see "Tell peers when
you rename" below.

## Problem

A human names things by what is on screen: the cmux tab title, or the Remote
Control session name in the Claude app. Peer sessions address each other by a
third string, the session's display name, which defaults to the working
directory's basename plus a short hash (`hq-3c`, `git-2b`).

Claude Code now links them once a session has a name: `-n` or `/rename` sets
the terminal tab title (`terminalTitleFromRename`, default `true`), Remote
Control titles the session from that name, and a rename from claude.ai or the
app is applied in the CLI (https://code.claude.com/docs/en/sessions,
https://code.claude.com/docs/en/remote-control). The gap is the session that
never got a name: cmux's own launcher and session restore start `claude`
without `-n`, so the peer address stays folder-derived while a human has named
the tab. The result is a peer that is told "ask the ctox session", lists
agents, finds no "ctox", and routes the question somewhere else, while the
session it wanted was in plain view the whole time.

| Name | Where it shows | Set by |
|---|---|---|
| Peer address | `ListAgents` rows, `SendMessage` `to` | `claude -n <name>` at launch, `/rename <name>` in-session; default `<cwd-basename>-<hash>` |
| Remote Control name | Remote Control session list in the Claude app | `--name`, `--remote-control <name>` or `/remote-control <name>`; else the `/rename` title |
| cmux tab title | cmux sidebar and tab bar | the session name via `-n` / `/rename`; `cmux tab-action --action rename --surface <ref> --title <name>`, or the human |

## Where the peer-address name actually lives

Every interactive session writes `~/.claude/sessions/<pid>.json`. It carries
`name`, `nameSource` (`user` after `-n` or `/rename`, `derived` otherwise),
`status`, `cwd`, `sessionId` and `messagingSocketPath`. `ListAgents` reads
these files for peers; a session's *own* name is held in memory, so editing
the file changes what peers see until the process rewrites it and nothing
else. Treat the file as read-only. It is the join key everything below uses:
pid -> tty (`ps`) -> cmux surface (`cmux tree --all` prints each terminal
surface's tty) -> tab title.

## Solution

### 1. Launch through `cc` (Claude) or `cx` (Codex)

```
cc [NAME] [claude args...]
cx [NAME] [codex args...]
```

`cc` resolves the name, renames the cmux tab the terminal lives in, and execs
`claude -n NAME --remote-control NAME ...`. Resolution order, from
`cc-names pick`:

1. the argument, if given;
2. the tab's current title, if a human set it (anything that is not a shell
   name and not the folder basename);
3. the folder basename.

It then checks the name against every live session's peer name and every
tab that hosts a live session. On a collision it prompts, showing the
resolved name as the default. `CC_PROMPT=always` prompts on every launch,
`CC_PROMPT=never` never does (`cc` then launches with the colliding name,
which the peer address book disambiguates by `[ref]`). `CC_REMOTE_CONTROL=0`
skips Remote Control.

`cx` does the same resolution and tab rename, exports `CX_NAME`, and execs
`codex`. Codex has no display-name flag and no peer address book; for a Codex
session the tab title *is* the name, so `cx` covers what can be covered.

Make them the default way a tab starts an agent in cmux. In
`~/.config/cmux/cmux.json`:

```json
"actions": {
  "agents.claudeNamed": {
    "type": "command", "title": "Claude (named)",
    "subtitle": "claude -n X --remote-control X, tab renamed to X",
    "command": "cc", "target": "newTabInCurrentPane", "shortcut": "cmd+shift+n"
  },
  "agents.codexNamed": {
    "type": "command", "title": "Codex (named)",
    "subtitle": "codex in a tab renamed to X",
    "command": "cx", "target": "newTabInCurrentPane"
  }
}
```

then `cmux reload-config`. A new tab opened this way starts in the folder of
the current tab, so the default name is that folder's basename, and the
prompt appears only when that name is already taken. If you want a plain
`claude` in any shell to behave the same, alias it in your profile:
`alias claude='cc'` (interactive shells only; cmux's own agent launcher and
`cmux claude-teams` do not read aliases).

### 2. See the state at any time

```
$ cc-names who
PID    NAME           SRC      STATUS  TTY      WORKSPACE  TAB    MATCH
24342  ctox           user     idle    ttys004  work       ctox   ok
87131  work:api       user     waiting ttys005  work       api    ok
55120  reports        user     idle    ttys006  work       rpt    differs
92678  hq-50          derived  idle    ttys008  work       blog   differs
```

(Values illustrative.) A name matches when it equals the tab title or the
cmux name `<workspace>:<tab>`. `differs` with `SRC=user` means the tab was
renamed after the session; `cc-names sync --all` renames every such tab at
once (`--dry-run` prints the renames), and skips a name whose `<prefix>:` is
a different workspace. `differs` with `SRC=derived` means the
human named the tab and nobody named the session: the only fix is `/rename`
in that session, or relaunching it through `cc`. The pid is what a peer
message's `from="uds:/tmp/cc-socks/<pid>.sock"` carries, so a message can be
tied to a tab without asking. `cc-who` is a shim over `cc-names who`.

### 3. Tell peers when you rename

A rename takes effect at once and the old name stops resolving: the next
`SendMessage` to it fails as unreachable. After renaming a session that others
talk to, send each active peer one line: "address this session as <new>."
Replies to an earlier message still reach the renamed session, because they go
to the socket in the message's `from=`, not to the name.

## Verification

- `CC_PROMPT=never CC_CLAUDE=echo cc probe` prints
  `--remote-control probe -n probe` and `cmux tree --all` shows the tab
  titled `probe`.
- `echo probe2 | CC_CLAUDE=echo cc <a-live-name>` reports the collision and
  launches as `probe2`.
- `ListAgents` in a session launched by `cc` prints `This session is <name> [<ref>]`.
- `cc-names show`, run from a tool call inside a session, prints that
  session's three names (it finds the session by walking parent pids to a
  registry file, not by cwd).
- `cc-names set <new> --dry-run` prints the `cmux tab-action` it would run and
  the `/rename <new>` line; without `--dry-run` the tab is renamed, and after
  the user types `/rename <new>`, `cc-names show` reports the same value
  three times.
- `cc-names who` shows `ok` on that session's row.

## Notes

- Verified on Claude Code 2.1.266 and 2.1.271, cmux 0.64.22, macOS 26.
  `claude --help` lists `-n, --name <name>` ("Set a display name for this
  session"), `--remote-control [name]`, and
  `--remote-control-session-name-prefix <prefix>`.
- cmux's Claude wrapper and session restore launch `claude --session-id <uuid>`
  with no `-n`, so cmux-launched and auto-resumed sessions get folder-derived
  peer names until someone runs `/rename`; launching through `cc` is what
  prevents it.
- Earlier versions shipped `cc-names sync --hook` as a Stop hook that renamed
  the tab after every turn. It is retired: renaming happens only when asked,
  and `sync --hook` now does nothing except print a note to stderr. Remove any
  Stop hook entry that still calls it.
- The registry file is per pid, and stale entries for exited pids remain
  until cleanup; `cc-names` drops any whose pid has no tty.
- Sessions outside cmux (Terminal.app, launchd, cloud) show `-` for workspace
  and tab; `sync` skips them.
- Keep real workspace layouts out of shared docs: tab names, pids and ttys
  together are machine topology. The examples here are illustrative.

## Related

- `claude-code-cross-session-messaging` covers the `ListAgents`/`SendMessage`
  address book this skill makes readable.
- `cmux-session-self-identity` covers how a session names its own workspace and
  tab. This skill joins that namespace to the peer-address one.
- `cmux-agent-tabs` covers why some agents get no cmux surface at all; `cc-names who`
  shows those as `-`.
- `cmux-runbook-in-sibling-tab` is where `cmux identify` from a subprocess and
  the keystroke-channel rules are documented.

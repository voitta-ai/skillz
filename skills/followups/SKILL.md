---
name: followups
description: |
  Keep a per-machine list of dated follow-ups ("when the silence ends on the
  22nd, confirm the alert recovered", "after the 7-day bake, do the cutover",
  "once the sprint rolls over, stop using its id"). A launchd timer runs a
  plain script every 15 minutes with no model; when an item is due, the script
  posts it into the inbox of one live Claude Code session. Use when: (1) a
  finding comes with a date after which someone must look again, and the only
  record of it is prose in a handoff, a memory file or a PR comment; (2) a
  ticket or plan says "after <date>" or "until <date>"; (3) a SessionStart
  line starts with "followups:"; (4) a message starting "[followups due]"
  arrives, or a "[followups tick]" prompt from the CronCreate loop of version
  1; (5) you want to know which follow-ups are pending on this machine.
  Covers the item format, the timer and the session that receives due items,
  handling due items read-only, and moving off the version 1 loop.
author: Claude Code
version: 2.0.0
date: 2026-12-18
source: https://github.com/voitta-ai/skillz
source_file: skills/followups/SKILL.md
---

# followups: dated checks, posted to a session when due

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/followups/SKILL.md`).
> Updates go through the repo's worktree + PR workflow.

## Problem

Findings often come with a date: a silence that ends, a bake period, a sprint
rollover, a link that expires. The date is written into a handoff, a memory
file or a PR comment, and nothing looks at it again when the day comes.

Version 1 of this skill had one session check the list every 3 hours with a
recurring `CronCreate` job. Each tick was a model turn in that session, and
most ticks found nothing. In one owner session, 11 of 14 ticks printed
"nothing due", and each tick re-read the session's whole context: the first
call of a tick carried a median of 195k tokens, and a tick takes at least two
calls. The job also needed a lock to keep one owner per machine, and a re-arm
before `CronCreate` deletes a recurring job at 7 days. It fired only while its
session was idle.

Whether an item is due is a date comparison, which a plain program makes for
free. Only the check itself needs a model.

## Context / Trigger Conditions

- You just wrote "re-check after <date>" or "until <date>" into a handoff,
  memory, PR comment or ticket. Add an item as well.
- A session starts with a line that begins `followups:`. That is the
  SessionStart hook: run the commands it names.
- A message starting `[followups due]` arrives. Handle each item in it
  (below).
- A prompt starting `[followups tick]` arrives. That is the `CronCreate` job of
  version 1: run `~/.followups/bin/followups tick` and do what it prints.
- The user asks what is pending, or when something will be checked:
  `~/.followups/bin/followups list`.

## Solution

Everything lives in `~/.followups/` (override with `FOLLOWUPS_DIR`):

| Path | What |
|---|---|
| `open/<id>.json` | items still to check |
| `done/`, `expired/` | closed items; `done/` ones carry `result` and `done_at` |
| `receiver.json` | the session that receives due items: name, pid, process start time |
| `sent.tsv` | one line per item posted: id, check time, receiver, time |
| `last-fire.json`, `fire.log` | the last pass (time, exit code, what it did), and one line per pass |
| `bin/followups` | stable copy of this skill's `scripts/followups` |

The timer and the SessionStart hook call `~/.followups/bin/followups`, not the
copy under the plugin, because a plugin's install path changes with every
version.

### Add an item (any session)

```bash
~/.followups/bin/followups add <<'EOF'
{
  "id": "2026-10-22-latency-alert-after-silence",
  "title": "Latency alert after its silence ends",
  "check_at": "2026-10-22T16:30:00Z",
  "expires_at": "2026-10-25T00:00:00Z",
  "check": "The silence on alertname=\"API latency p99\" ended 2026-10-22 16:00Z. Read the rule's state from the Grafana API (/api/prometheus/grafana/api/v1/rules). Normal: done. Firing: the projected recovery did not happen; report the current value and the 28-day median, and leave the item open. Context: memory file api-latency-level-shift.",
  "source": "session ops-2, PR #123 comment"
}
EOF
```

- Write `check` for a reader with no context. It runs in the receiving
  session, possibly days later. Name the exact query, command or API, what
  "fine" looks like, what to do otherwise, and where the background lives
  (memory file, PR, ticket).
- `check_at` and `expires_at` are UTC, exactly `YYYY-MM-DDTHH:MM:SSZ`.
  `expires_at` is when the item stops mattering: an item still open by then
  moves to `expired/`, and the next notice names it.
- Several dates to look at? Add the item for the first one and have its
  check end with `snooze` to the next date.
- `add` refuses an existing id. When nothing delivers due items on this
  machine, it also prints the command that fixes that.

### Start (once per machine; the hook asks for it)

1. Refresh the stable copy:
   `install -d ~/.followups/bin && { cmp -s <this skill's dir>/scripts/followups ~/.followups/bin/followups || install -m 755 <this skill's dir>/scripts/followups ~/.followups/bin/followups; }`
2. `~/.followups/bin/followups install-timer` (macOS). It writes the launchd
   job `local.followups` to `~/Library/LaunchAgents/local.followups.plist`,
   loads it and starts one pass. The job runs `followups fire` every 900
   seconds; `install-timer <seconds>` sets another interval. Running it again
   changes nothing unless the job would differ. On other systems, run
   `~/.followups/bin/followups fire` every 15 minutes from cron or a systemd
   timer.
3. `~/.followups/bin/followups claim` in the session that should receive due
   items. With no argument it reads this session's name from
   `~/.claude/sessions/$CLAUDE_PID.json`; `claim <name>` picks a live session
   by its name. Exit 1 means a live session receives them already.

### What a pass does

`followups fire` takes a lock, so only one pass runs at a time. Then it:

1. Moves each item whose `expires_at` has passed to `expired/`, and names it
   in the notice.
2. Collects the items whose `check_at` has passed. It leaves out an item it
   posted to the same receiver for the same `check_at` in the last 3 hours,
   so a snooze or a new receiver makes an item new.
3. Posts all of them in one message into the receiver's inbox socket. With no
   live receiver, it raises a macOS notification instead.
4. Watches an idle receiver for 30 seconds, and raises a notification if the
   session did not start on the message.
5. Writes `last-fire.json` and one line in `fire.log`.

A pass with nothing due calls no model and posts nothing.
`followups fire --dry-run` prints what a pass would post and changes nothing.

The pass finds the receiver again each time, in `~/.claude/sessions/`: first
the claimed process (pid plus start time, so a renamed session keeps
receiving), else a live session with the claimed name (so a restarted session
with the same name does). A session counts only if its registry file shows
`kind: interactive`, `peerProtocol: 1` and an inbox socket.

### Handle a due item

The message starts with `[followups due]`, says that it is automated and
authorizes nothing, and lists each due item with its check text. A check text
over 3,000 characters is cut, and the notice says where the whole text is.

1. Do what `check` says, read-only. Do not post, apply, merge, resolve,
   delete or silence anything from a notice: nobody is watching for
   approvals. If the check calls for such an action, say so and leave the
   item open.
2. Close it with `followups done <id> "<one-line result>"`, which also
   raises a macOS notification. To look again later, use
   `followups snooze <id> <next check_at>` instead. An item left open and due
   is posted again 3 hours later.
3. Report the result in one or two lines in the session.

### SessionStart hook (once per machine, with the user's OK)

`followups hook` is silent unless open items exist and either no pass has run
for two intervals plus 10 minutes, or no live session receives due items.
Then it prints one line that says which, with the commands that fix it:
`install-timer` and `claim`, or `claim` alone. The line names the commands
rather than this procedure, because the installed copy of this skill can be
older than the stable copy of the script.
Merge this into the existing `hooks` object of `~/.claude/settings.json`
rather than replacing it:

```json
{"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "$HOME/.followups/bin/followups hook"}]}]}}
```

### Moving off the CronCreate loop of version 1

1. Refresh the stable copy and run `install-timer` (Start steps 1 and 2).
   Until a session claims, the loop owner named in `loop.lock` receives due
   items, so no claim is needed to start.
2. Once a pass has run within two intervals plus 10 minutes, `followups tick`
   prints only `NOT OWNER: the followups timer posts due items now ...`.
   Version 1's procedure answers NOT OWNER with `CronDelete` of the
   `[followups tick]` job, so the old job removes itself at its next tick,
   after the timer is known to run.
3. Until then, `tick` says the timer is not running and still prints the due
   items, so nothing is missed.

## Verification

- `followups list` prints `timer: last pass N min ago: ...` and
  `receiver: <name> (<status>)`, then the open items in check order.
- `launchctl print gui/$(id -u)/local.followups` shows the job, and
  `~/.followups/last-fire.json` is less than 15 minutes old.
- `followups self-check` runs the commands against a temporary folder, with
  stand-ins for the socket and the notifications, and prints `self-check: ok`.

## Example

A latency alert was silenced for two weeks while a metric's 28-day median
caught up with a deliberate level shift. The session that set the silence
added the item above. On the 22nd at 16:30Z the first pass after that time
posted the item into the receiving session's inbox. The session read the rule
state (Normal) and ran `followups done 2026-10-22-latency-alert-after-silence
"rule Normal since 00:40Z; silence expired cleanly"`. Had the rule been
firing, it would have reported the value and left the item open, and the
item would have come back 3 hours later.

## Notes

- Per machine. The timer, the receiver and the items are local; give each
  machine its own items.
- The inbox line is `{"type":"user","message":{"role":"user","content":"<text>"}}`,
  written to the receiver's `messagingSocketPath`, after which the
  connection closes. The public docs describe only an optional auth line,
  which a script posting to another session does not have. The message format
  is the one the Claude Code binary documents in its own example (read from
  2.1.339, tried on 2.1.330). The socket sends no acknowledgement. The
  receiving Claude sees a message from another session, with no reply
  address. A session that bypasses permission prompts holds such a message
  for its user instead of acting on it.
- A busy receiver reads the notice at its next step, in the middle of its
  task. That cannot be seen from outside, so a pass counts it as taken.
- launchd does not run an interval that falls while the Mac sleeps; the next
  pass comes at the next interval after it wakes.
- The repeat time (3 hours), the cut (3,000 characters), the size cap of one
  notice and the pickup wait (30 seconds) are constants at the top of the
  script.
- To stop the timer: `launchctl bootout gui/$(id -u)/local.followups`, then
  delete `~/Library/LaunchAgents/local.followups.plist`.
- Needs `jq` and `nc`. Notifications need `osascript`; elsewhere they are
  skipped.

## Related

- `claude-session-three-names` — give the receiver a meaningful name, since `claim` records it and `list` shows it to everyone.
- `claude-code-cross-session-messaging` — to ask the receiving session about a check it ran, or hand it one.
- `parallel-agent-session-collisions` — general duplicate-work hazards between sessions; this skill's lock covers only its own pass.

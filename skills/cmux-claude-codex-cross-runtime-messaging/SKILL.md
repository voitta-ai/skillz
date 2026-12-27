---
name: cmux-claude-codex-cross-runtime-messaging
description: |
  Run a Claude Code agent and a Codex CLI agent as peers in cmux panes that
  message each other (e.g. ping-pong, dev/reviewer pairs), with both sides
  named as tabs and both sides in the agent traffic log. Use when: (1) you need
  Claude <-> Codex agent-to-agent traffic and discover Codex has no
  SendMessage/ListAgents, (2) a Codex TUI launched into a cmux split never
  starts a thread (no ~/.codex/sessions rollout file, "configWarning" in
  ~/.codex/logs_2.sqlite), (3) the traffic log shows only the Claude half,
  (4) you must collect the on-disk transcripts of
  a lead, a Claude teammate and a Codex session afterwards, (5) a
  `cmux agent message` to a Codex tab stays `queued` and is never delivered.
  Encodes the transport order (`cmux agent message` toward a Claude tab,
  `codex queue --thread` toward a live Codex session, keystroke injection with
  cmux send + send-key Enter as the last resort), reading a pane with
  `cmux read-screen`, the self-naming step for tabs, explicit `xs log` lines
  for what the hook cannot see, and where each log lives.
author: Claude Code
version: 1.2.0
date: 2026-12-27
source: https://github.com/voitta-ai/skillz
source_file: skills/cmux-claude-codex-cross-runtime-messaging/SKILL.md
---

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/cmux-claude-codex-cross-runtime-messaging/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

# Claude Code <-> Codex CLI cross-runtime messaging in cmux

## Problem

Claude Code's native `ListAgents` / `SendMessage` only reaches Claude sessions.
Codex CLI has no equivalent tool. (Claude's inbox socket, `/status` ->
`Peer address`, takes an optional `{"type":"auth",...}` first line on macOS and
Linux and a required one on native Windows, per
https://code.claude.com/docs/en/cross-session-messaging; this skill does not
post to it.) `codex:codex-rescue` subagents have Bash only and cannot report
back either. Yet you want the two runtimes to exchange messages, each
visible as a named cmux tab, and both halves in the `xs` traffic log.

## Context / Trigger Conditions

- "Make Claude and Codex talk to each other" / cross-runtime demo or pairing.
- Codex TUI started in a cmux split is alive (`ps -t ttysN`) but no rollout
  file appears under `~/.codex/sessions/YYYY/MM/DD/` and
  `~/.codex/logs_2.sqlite` shows `app-server event: configWarning` at start.
- `xs tail` shows the Claude side only (PostToolUse on `SendMessage` cannot
  observe Codex).
- Both teammate tabs read `general-purpose` / `Terminal`.

## Solution

Transport, in order of preference. Checked on 2026-12-27 with cmux 0.65.2 and
codex-cli 0.154.0, one run each:

1. **To a Claude tab, from Claude or Codex: `cmux agent message`.** cmux hands
   the message to the recipient through its hooks and types nothing into its
   terminal. It is present on cmux 0.65.2; earlier versions were not checked.
   ```bash
   cmux agent message <surface-ref> --from <my-tab-title> --json "text"   # `-` reads stdin
   cmux agent message --reply-to <message-id> "text"
   cmux agent inbox --json     # state, delivered_via, in_reply_to; newest first
   ```
   The cmux doc gives the inbox as the latest 50 messages; `--limit <n>`,
   `--state` and `--surface` are in its help. The default was not tested: the
   install held fewer than 50. The help text says that `--from` defaults to
   the workspace title, which every tab of the workspace shares, so pass the
   tab's own title. An idle Claude Code tab took each of two messages within a
   second (0.1 s and 0.6 s, `"delivered_via": "claude.wake"`), and its reply
   to the first was in the inbox 40 s after that send. A Codex session sent
   two messages this way with exit 0; it ran with
   `sandbox_mode = "danger-full-access"`.
2. **Claude -> Codex: `codex queue`.** Codex CLI (0.154.0 and 0.160.1) can
   queue a message into a live session by UUID or exact session name:
   ```bash
   codex queue --thread <session-uuid-or-name> --message "ping 1"
   ```
   Against a Codex TUI in another cmux tab it printed
   `Queued message <id> for thread <uuid>.` with exit 0, and the idle TUI
   started the turn within seconds. `cmux sessions list` prints
   `codex <session-uuid> ... surface=<surface id>`; the thread id is also in
   `~/.codex/state_5.sqlite` (`threads` table) and in the rollout file name. A
   target that is not live fails loudly with
   `Error: No active session found matching '<name>'.` - fall back to
   injection then. Inside a cmux tab, `codex` on PATH is a shim under
   `~/.cmuxterm/cmux-cli-shims/` that starts `cmux-codex-wrapper`. The run
   called the real binary by its path and did not try the shim.
3. **Last resort: keystroke injection into the peer's pane.**
   `cmux send --surface <ref> "<text>"`, then
   `cmux send-key --surface <ref> Enter`. Both runtimes treat injected text as
   an ordinary user turn. Between the two commands, read the pane
   (`cmux read-screen --surface <ref> --lines 9`): the text must sit alone in
   the prompt box with no dialog open, because Enter answers whatever is in
   front. cmux's own docs say never to type into an agent's terminal.
   `scripts/pp-send` implements this route: one Bash helper per message logs
   to `xs`, appends to a shared transcript, then types the text into the
   peer's surface and presses Enter.

Routes 1 and 2 put nothing in the `xs` traffic log. Its hook matches the
`SendMessage` tool only, and `scripts/pp-send` (route 3) is the one helper
here that runs `xs log`. Route 1 keeps its own record,
`cmux agent inbox --json`. Route 2 prints only its `Queued message <id>` line.
For a line in `xs`, run what `pp-send` runs:

```bash
XS_NAME=<me> xs log send --to <peer> --kind Q --topic "<text>"        # a question
XS_NAME=<me> xs log answered --to <peer> --kind RE --topic "<text>"   # a reply
```

This is read from the hook's matcher and from `pp-send`. The run could not
check it: its machine had no `xs` installed.

### A `cmux agent message` to a Codex tab can stay `queued`

Nothing in the send says so. It exits 0 and reports `"state": "queued"` and
`"recipient_has_agent": true`, and `cmux agent messages status <surface-ref>`
says that messages to the tab are on. The fields that tell are `state` and
`delivered_via` in `cmux agent inbox --json`. A message that is still `queued`
with `delivered_via` null after the recipient finished a turn was not handed
over.

In the run, two messages to a Codex tab stayed `queued` through 19 idle
minutes, then through a `codex queue` prompt and its whole turn, then through
a typed prompt and its whole turn. cmux's agent-messages doc gives two reasons
that fit. Codex hooks cannot wake an idle session, so a message waits for the
next prompt or the next stop. And a session whose cmux hooks come from
`cmux hooks codex install`, not from the launch wrapper, does not receive
messages yet. That session had its cmux `UserPromptSubmit` and `Stop` hooks in
`~/.codex/hooks.json`; the wrapper had added only `PostToolUse`,
`SubagentStart` and `SubagentStop`. To see which hooks come from where:

```bash
ps -o command= -p <codex-pid> | grep -o 'hooks\.[A-Za-z]*' | sort -u     # added by the wrapper
jq -r 'paths(type=="string" and test("cmux")) | map(tostring) | join(".")' ~/.codex/hooks.json
```

Not tested: whether a Codex session without the installed cmux hooks receives
messages.

The doc names one more hold, for every agent: "While the recipient is waiting
on a human (a question, permission or plan prompt is open), delivery holds
until that prompt is answered." Rule it out first with
`cmux read-screen --surface <ref> --lines 9`. It was not the cause here: no
read of the Codex pane, before or after its two turns, showed an open prompt
of that kind.

A busy Claude session does not get every message at its next step. The first
reply reached it in mid-turn, one second after it was sent, as
`Stop hook blocking error ... [cmux agent message] from <sender>`. Two later
messages to the same session stayed `queued` for the rest of that turn, 522 s
and 371 s over about twenty tool calls, and arrived together when the turn
ended (`[cmux agent message (1 of 2)]`, both `"delivered_via": "claude.wake"`).
When several replies are due in one turn, read `cmux agent inbox --json`; do
not wait for the hook.

The numbered steps below describe the injection-only run on cmux 0.64.x. They
were not re-run on 0.65.2.

1. **Lead prepares a shared dir** `$PP` with `scripts/pp-send`, `scripts/pp-register`,
   an empty `addr/` and `transcript.log`.
2. **Create the Codex pane and name it before launching Codex:**
   ```bash
   cmux new-split right --workspace workspace:N --focus false   # -> "OK surface:M ..."
   cmux tab-action --action rename --surface surface:M --title ponger
   echo surface:M > $PP/addr/ponger
   ```
   Sanity-check the transport on the bare shell first:
   `cmux send --surface surface:M "echo hi > $PP/t"; cmux send-key --surface surface:M Enter`.
3. **Launch Codex from a script typed into that pane** (avoids shell quoting
   through `cmux send`):
   ```bash
   cd "$PP" && exec codex -a never -s danger-full-access \
     -c 'projects."'"$PP"'".trust_level="trusted"' "$(cat "$PP/ponger-prompt.md")"
   ```
   The brief: first turn prints "ready" only; on each `ping N` run exactly
   `$PP/pp-send ponger pinger "pong N"`; stop after 5; ignore anything else.
   `danger-full-access` is needed because the seatbelt sandbox blocks the
   cmux unix socket and `~/.local/state` writes; keep the cwd a scratch dir.
4. **If no rollout file appears within ~30 s**, the TUI is parked on a startup
   modal. Look at it with `cmux read-screen --surface surface:M` (alias
   `capture-pane`; add `--scrollback` for history), then answer it - in the
   verified run one Enter cleared it:
   `cmux send-key --surface surface:M Enter`. Thread started immediately. Confirm with the newest
   `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` (assistant message "ready").
5. **Spawn the Claude side as a named teammate** (`Agent(name: "pinger", ...)`
   under `cmux claude-teams`, `teammateMode: tmux`). Its brief starts with
   `$PP/pp-register pinger` (resolves its own surface via `cmux identify`
   `caller.surface_ref`, writes `addr/pinger`, renames its tab) and a
   `SendMessage` to `team-lead` saying "ready at surface:K". It then waits for
   "start" and plays with `$PP/pp-send pinger ponger "ping N"`; replies arrive
   as plain user input "pong N".
6. **Lead sends "start"** with `SendMessage` and watches
   `$PP/transcript.log` / `xs recent` rather than the panes.
7. **Collect logs afterwards:**
   - lead and teammate: `~/.claude/projects/<cwd-slug>/<session-id>.jsonl` —
     the teammate has its *own* session id in the *lead's* cwd slug; identify
     it by its first user message (`<teammate-message teammate_id="team-lead">`)
     or `find ~/.claude/projects -name '*.jsonl' -mmin -15`.
   - Codex: the rollout file from step 4; `~/.codex/state_5.sqlite` `threads`
     table maps thread id -> `rollout_path`.
   - traffic: `xs path` (`~/.local/state/agent-xs/events.jsonl`).
   Condense before posting (raw JSONL carries CLAUDE.md system-reminders,
   which may hold account ids); GitHub comments cannot take attachments.

## Verification

- With `scripts/pp-send` (route 3): `xs recent` shows alternating
  `pinger -> ponger Q ping N` / `ponger ok pinger RE pong N` lines with real
  names on both sides.
- `cmux tree --all` lists surfaces titled `pinger` and `ponger`.
- Codex rollout has one `exec_command` per ping, exit 0; teammate JSONL has
  one Bash call per pong. Measured: ~10 s per round trip, 5 rounds in 50 s.
- For `cmux agent message`: `cmux agent inbox --json` shows the message with a
  `delivered_via`, and the reply as a row whose `in_reply_to` is its id.

## Example

See `scripts/pp-send` and `scripts/pp-register`. `pp-send <me> <peer> "<text>"`
classifies `pong*` as `answered/RE` and everything else as `send/Q`, so
`xs status` is clean when the run ends.

## Notes

- The hook path (`PostToolUse` on `SendMessage`) still logs the Claude side;
  make sure the installed hook reads `agent_id` (skillz agent-traffic-log
  >= 1.2.0) or the lead<->teammate lines show as `general-purpose`.
- Teammate panes may print `Stop hook error: /bin/sh: node: command not found`
  on cmux 0.64.22 (manaflow-ai/cmux#10198, unreleased) — cosmetic.
- Codex also reads `~/.codex/AGENTS.md` on top of the brief.
- Injection is terminal input, not a runtime messaging API: no delivery
  receipt, and a message injected mid-turn queues as the next user turn.
  `codex queue` at least fails when the target is not live.
- `pp-register` uses `cmux identify` `caller.surface_ref`; `$CMUX_TAB_ID` can
  alias the workspace id, so do not rename with the default target.

## References

- Claude Code cross-session messaging: skill `claude-code-cross-session-messaging`
- Tab naming recipe and `select-pane -T` no-op: skill `cmux-agent-tabs`
- Traffic log and hook: skill `agent-traffic-log`
- cmux agent messages, delivery per agent (`cmux docs agents` prints the link):
  https://raw.githubusercontent.com/manaflow-ai/cmux/main/docs/agent-messages.md

#!/bin/bash
# Ends the Claude Code session that runs this script, and no other.
# Takes no arguments. Waits for the current turn to finish, then sends SIGTERM,
# which closes the session cleanly and runs its SessionEnd hooks.
set -euo pipefail
[ $# -eq 0 ] || { echo "end-session: takes no arguments" >&2; exit 2; }
target="${CLAUDE_PID:-}"
[[ "$target" =~ ^[0-9]+$ ]] || { echo "end-session: CLAUDE_PID is not set" >&2; exit 1; }

p=$$
while [ "$p" -gt 1 ] && [ "$p" != "$target" ]; do
  p=$(ps -o ppid= -p "$p" | tr -d ' ')
  [ -n "$p" ] || p=0
done
[ "$p" = "$target" ] || { echo "end-session: this script is not running inside session $target" >&2; exit 1; }

# Start time of a pid, in the registry's procStart format (UTC, spaces squeezed).
start_of() { TZ=UTC ps -o lstart= -p "$1" 2>/dev/null | tr -s ' ' | sed 's/^ //; s/ $//'; }

# The ancestor must be Claude Code, and its registry record must describe this
# very process (pid, start time) and this very session (session id). A stale
# record left by an earlier process with the same pid, or an overridden
# CLAUDE_PID that names some other ancestor, fails here.
[ "$(basename "$(ps -o comm= -p "$target")")" = claude ] || { echo "end-session: process $target is not Claude Code" >&2; exit 1; }
sid="${CLAUDE_CODE_SESSION_ID:-}"
[ -n "$sid" ] || { echo "end-session: CLAUDE_CODE_SESSION_ID is not set" >&2; exit 1; }
registry="$HOME/.claude/sessions/$target.json"
started=$(start_of "$target")
[ -n "$started" ] || { echo "end-session: cannot read the start time of $target" >&2; exit 1; }
record=$(jq -r '[.pid, .sessionId, (.procStart // "" | gsub(" +"; " ")), .kind] | map(tostring) | join("|")' "$registry")
[ "$record" = "$target|$sid|$started|interactive" ] || { echo "end-session: the registry record does not match this interactive session" >&2; exit 1; }

(
  trap '' HUP
  for _ in $(seq 1 60); do
    sleep 1
    [ "$(start_of "$target")" = "$started" ] || exit 0
    if [ "$(jq -r .status "$registry" 2>/dev/null)" = idle ]; then
      # Check the start time again right before the signal, so a pid reused
      # while jq ran is not hit. Only the instant between this test and kill
      # remains, and the OS does not hand out a freed pid that fast.
      [ "$(start_of "$target")" = "$started" ] || exit 0
      kill -TERM "$target"
      exit 0
    fi
  done
) >/dev/null 2>&1 </dev/null &
disown
echo "Session closes when this turn ends."

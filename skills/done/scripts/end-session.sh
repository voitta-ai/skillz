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

registry="$HOME/.claude/sessions/$target.json"
[ "$(jq -r .kind "$registry")" = interactive ] || { echo "end-session: not an interactive session" >&2; exit 1; }
started=$(ps -o lstart= -p "$target")

(
  trap '' HUP
  for _ in $(seq 1 60); do
    sleep 1
    [ "$(ps -o lstart= -p "$target" 2>/dev/null)" = "$started" ] || exit 0
    if [ "$(jq -r .status "$registry" 2>/dev/null)" = idle ]; then
      kill -TERM "$target"
      exit 0
    fi
  done
) >/dev/null 2>&1 </dev/null &
disown
echo "Session closes when this turn ends."

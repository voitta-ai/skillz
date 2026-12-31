---
name: done
description: |
  End-of-session checklist for Claude Code. Checks whether this session left
  work unfinished, asks whether to continue or save a handoff, runs
  claudeception once for the whole session, then closes the session. Use when
  the user types /done, or an alias they installed such as /bye, /exit or
  /quit.
disable-model-invocation: true
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/end-session.sh")
author: Claude Code
version: 1.0.0
date: 2026-12-28
source: https://github.com/voitta-ai/skillz
source_file: skills/done/SKILL.md
---

# Done

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/done/SKILL.md`).
> Updates go through the repo's worktree + PR workflow.

The user wants to end this session.

## 1. Is anything left?

Check, read-only:

- requests in this conversation that are unfinished, unverified or waiting for
  the user's answer
- background tasks and subagents that are still running
- in each repository this session changed: uncommitted files, unpushed commits,
  and open pull requests from this session

Count only this session's work. Changes that were there before, or that belong
to another session, are not left over.

## 2. Nothing left

Go to step 4.

## 3. Something left

Ask with AskUserQuestion. List what is left in the question itself. Options:

- **Continue**: carry on with the remaining work now. Skip the steps below.
- **Save a handoff and exit**: write the handoff, then go to step 4.

Follow any other answer as given.

Handoff file: if the user's instructions say where progress or handoffs go,
follow them. Otherwise, in a git repository with a `.claude/` folder, update
the existing progress file there, or create `.claude/handoff-<topic>-<date>.md`.
Elsewhere, ask where to put it. For each
open item write task, guardrails, done when, and verification. Add the current
state and the paths, branches and pull requests involved. Never include keys,
secrets or IDs. Say what a running background task will lose when the session
closes.

## 4. Learnings

Invoke the `claudeception` skill once for the whole session and let it finish.
If it is not installed, or nothing is worth keeping, move on.

## 5. Exit

Write the final message first: what was finished, the handoff path if there is
one, and anything claudeception saved. Then, as the last action, run exactly:

```
"${CLAUDE_SKILL_DIR}/scripts/end-session.sh"
```

It closes the session when the turn ends. If it fails or is denied, do not try
another way. Tell the user to press Ctrl-C twice.

## Notes for maintainers

- **Why a skill and not a hook.** `SessionEnd` runs after the conversation is
  over: it cannot ask the user, use the session's context, or start the exit.
  A `UserPromptSubmit` reminder runs on every prompt.
- **How the exit works.** Claude Code documents no way for a skill to exit. The
  script waits until the session is idle and sends it SIGTERM, which closes it
  cleanly and runs its `SessionEnd` hooks. It checks that it runs inside the
  session it is about to end. It relies on `CLAUDE_PID` and on
  `~/.claude/sessions/<pid>.json`, which are undocumented (tried on 2.1.358, macOS),
  and needs `jq`. After 60 seconds without an idle session it gives up.
- **Claude Code only.** Codex has neither the variable nor the registry file.

### Optional aliases

A skill can take over the built-in `/exit` and `/quit`, but then leaving always
costs a model turn, and Ctrl-C twice is the immediate way out. Anything that
types `/exit` into a session also gets the checklist. Aliases are personal
skills that point at a copy of this one in `~/.claude/skills/done`:

```bash
for n in bye exit quit; do
  mkdir -p ~/.claude/skills/$n
  cat > ~/.claude/skills/$n/SKILL.md <<EOF
---
name: $n
description: Alias of /done, the end-of-session checklist.
disable-model-invocation: true
allowed-tools: Bash($HOME/.claude/skills/done/scripts/end-session.sh) Read(~/.claude/skills/done/SKILL.md)
---

Read $HOME/.claude/skills/done/SKILL.md and follow it now. In it,
CLAUDE_SKILL_DIR is $HOME/.claude/skills/done.
EOF
done
```

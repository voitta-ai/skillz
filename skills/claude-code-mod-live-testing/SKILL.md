---
name: claude-code-mod-live-testing
description: |
  Test a Claude Code mod (a plugin with a hooks module) in real sessions
  against a fake version of the service it talks to. Use when: (1) a mod polls
  or posts to an outside API and its behaviour depends on turns, permissions,
  restarts, reloads or what the model does, (2) `claude plugin test` passes but
  the mod misbehaves in a real session, (3) a live test passes and you are not
  sure that it tested the case, (4) two test sessions disturb each other or
  time out for no clear reason, (5) you must show that code enforces a rule,
  not that the model happened to obey the prompt. Ships a small fake HTTP
  service and a mod that redirects the service's URLs to it.
author: Claude Code
version: 1.0.0
date: 2026-12-31
source: https://github.com/voitta-ai/skillz
source_file: skills/claude-code-mod-live-testing/SKILL.md
---

# Live testing of a Claude Code mod

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/claude-code-mod-live-testing/SKILL.md`).
> Updates go through the repo's worktree + PR workflow.

## When to go live

Use `claude plugin test` for what a hook returns. It is faster and repeatable.
The bundled `plugin-authoring` skill covers it, along with writing, validating
and loading a mod. Go live only for what a unit test cannot show: turns,
permission prompts, restarts, reloads, and how the model reacts.

## Method

`S` is `${CLAUDE_SKILL_DIR}/scripts`.

1. **Fake the service.** Run `python3 "$S/fake_service.py" PORT`. Set answers with
   `POST /_reply/<path>` and read what the mod sent with `GET /_requests`. If
   the mod needs a conversation that grows, extend a copy of the script.
2. **Redirect the calls.** Copy `$S/redirect-mod` and edit its two constants.
   It hooks `http.fetch` and sends the service's URLs to the fake, so the mod
   under test needs no test switch.
3. **Start a real session** in its own tmux server, with a copy of the mod:

   ```bash
   tmux -L modtest new-session -d -s t -x 160 -y 50 -c "$RIG/cwd" \
     "claude --model haiku --debug-file $RIG/debug.log --settings $RIG/settings.json \
      --plugin-dir $RIG/copy --plugin-dir $RIG/redirect-mod"
   tmux -L modtest send-keys -t t "a prompt"; sleep 1; tmux -L modtest send-keys -t t Enter
   ```

   `settings.json` holds fake option values. Never use real tokens. A new
   folder can stop at the trust question, so look at the screen first
   (`tmux -L modtest capture-pane -p -t t`).
4. **Shorten long times in the copy only**: change constants such as an hour or
   a day with `sed`, and check that the edit matched.
5. **Wait for a condition, not a time.** Poll `/_requests` or the screen until
   the expected line appears, with a limit.
6. **Clean up**: `tmux -L modtest kill-server`, and stop the fake by its PID.

## Make a pass mean something

- **Confirm that the condition occurred.** Read the order of events in the
  debug log before you count a pass. A test of "reload during a turn" passed
  without testing it: the reload and typed slash commands waited until the turn
  ended (seen on 2.1.358, with the file edited from outside the session). What
  tested the case was a copy changed to forget its in-memory variable, which is
  what a reload does to it.
- **To test that code enforces a rule, remove the rule from the prompt** in the
  copy. Otherwise a pass may only show that the model obeyed.
- **Break it once.** Take the fix out of the copy and see the test fail.
- **Repeat model-dependent cases**, and on more than one model. In one case a
  small model applied a bare "yes" to the wrong request until the context stood
  right before the person's words. A single pass would have hidden that.

## Traps

| Symptom | Cause | What to do |
|---|---|---|
| Timeouts with two test sessions, though each works alone | `$.store` is shared by all sessions on the machine, so two copies fight over one lock or connection | Run one rig at a time. This also applies to the real mod if it is in use on the same machine |
| Results from an earlier run | An old fake still holds the port | `fake_service.py` refuses to start then. Stop the old one by its PID |
| Files missing after some days | The rig was in a temp folder that gets cleaned | Keep the rig in a durable folder outside the repo |
| The mod forgets its state | Module variables are lost at every reload and restart | Keep lasting state in `$.store`, tied to `$.session.id()` |

## Verification

- `/_requests` shows the mod's calls to the redirected prefix. That proves the
  redirect works for those calls, not that nothing else reached the real
  service: the mod forwards every other URL unchanged. List every URL the mod
  can call (search its code for `http`) and give each outside service its own
  prefix in the redirect before you claim isolation.
- For each claim there is a run where the debug log shows the condition, and a
  run with the fix removed that fails.

## Limits

The method was used on one mod that talks to one chat service, on macOS. The
two scripts are generic versions of that rig. They were checked with a small
sample mod on Claude Code 2.1.358.

---
name: roast
description: |
  Opt-in roast of the user, written from what they did since the last one: prompts typed
  to Claude Code and Codex, the operations their agents ran, their GitHub and Jira activity, with private details masked. Use when the user
  types /roast with on, off, now, status, lang or every. Off until they turn it on; once on, the plugin's
  UserPromptSubmit hook delivers one at an unannounced moment about once per period (a day by default).
argument-hint: "on | off | now | status | lang <language> | every <day|week|N>"
allowed-tools: Bash(python3 *scripts/roast.py*)
disable-model-invocation: true
author: Claude Code
version: 1.1.0
date: 2026-12-27
source: https://github.com/voitta-ai/skillz
source_file: skills/roast/SKILL.md
---

# Roast

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/roast/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

## Problem

A day of agent sessions is a precise record of how its author works: what they asked for, how many times, at what
hour, and what they dropped halfway. Nobody reads it back to them. This skill does, as a comedy roast: the insults
are the form, the material is true, and the target asked for it.

## Run the command

The user typed `/roast` with these arguments: `$ARGUMENTS` (none means `status`). Run the script beside this file
with exactly those arguments, each one quoted:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/roast.py" <arguments>
```

- After `now`, the script prints a brief and the material. Write the roast it describes as your reply.
- After anything else, it prints one status line. Show the user that line and stop.

| Argument | Effect |
|---|---|
| `on` | Opt in. The next prompt the user types gets the first roast; later ones come unannounced, about once per period. |
| `off` | Opt out. The hook reads nothing and says nothing. |
| `now` | One roast in this reply. Works while off and leaves the schedule alone. |
| `status` | On or off, language, period. It never says when the next one comes. |
| `lang <language>` | Language of the roast, free text: `English` (default), `Russian`, or any other the model writes. |
| `every <day\|week\|N>` | Period: `day` (default), `week`, or N days. |

There is one level: full force, profanity included. A user who does not want that does not turn it on.

## How it fires

The plugin registers one `UserPromptSubmit` hook, `roast.py hook`. Before each prompt it reads the state file and,
when the mode is on and the scheduled moment has passed, prints the brief and the material as context for that
turn. The reply opens with the roast, then a `---` line, then the answer to what was asked. The hook then schedules
the next one at a random moment between half a period and one and a half periods ahead, so it averages one per
period and cannot be predicted from the last.

The hook says nothing when any of these holds:

- No state file, or the mode is off.
- The session is unattended: `CLAUDE_CODE_SESSION_ATTENDED` is `0`, `CLAUDE_CODE_ENTRYPOINT` starts with `sdk`,
  or the payload carries an `agent_id`. A roast in the output of a `claude -p` script would break that script.
- The prompt does not look typed: it starts with `<`, `[`, `#`, `/` or `Another Claude session`. Task
  notifications, channel and peer messages, tick prompts and slash commands begin that way. The roast stays due
  and lands on the next prompt that passes.

A prompt that a schedule sends as plain prose passes that test, so the brief also tells the model to hold the
roast for the next typed message when the turn it is answering was not typed.

State is one JSON file, `$CLAUDE_CONFIG_DIR/.roast.json` (default `~/.claude/.roast.json`): on or off, language,
period in days, the last delivery and the next moment. No file means off, so installing the plugin changes nothing
until `/roast on`.

A roast is at most 7 paragraphs of 2 to 3 sentences.

## What it reads

Only when a roast is due or asked for, and without asking: the script collects everything itself, read-only, so no
tool call of the model needs a confirmation. A roast from the hook covers the time since the last one, 11 days at
most. The first one, and `/roast now`, cover one period: 24 hours for `day`, 7 days for `week`.

| Source | What | Needs |
|---|---|---|
| Claude Code transcripts under `$CLAUDE_CONFIG_DIR/projects/` | typed prompts, interrupted turns, and counts of what the agents ran: `git`, `gh`, cloud and package commands by their first words, connector tools (Jira, Slack and so on) by name, file edits | nothing |
| Codex sessions under `$CODEX_HOME/sessions/` | typed prompts and connector tool counts | nothing |
| GitHub | commit, review, PR and issue counts, PR and issue titles, the starts of issue comments | `gh`, logged in |
| Jira | the user's own issues that changed: title, status, dates | `JIRA_URL` (https), `JIRA_USERNAME`, `JIRA_API_TOKEN` in the environment |

A source that is missing, fails or takes over 8 seconds is left out. Prompts are sampled evenly over the time
covered, 160 characters each. The hook's block stays under 9,500 characters, with a share per source; `/roast now`
gets three times as much. Command arguments, tool output and assistant text are never passed on, and subagent
transcripts are not opened.

## What it masks

Before anything reaches the model the script masks credentials, email addresses, links, domains, file paths, IP
addresses, amounts of money, long numbers and @names. It also masks every term in the machine's private wordlist
(`$SKILLZ_SENSITIVE_TERMS_FILE`, default `~/.config/skillz/sensitive-terms.txt`: one regular expression per line,
the file that this repo's publish gate reads). Client names belong there. Text about pay, health, legal matters and
the like is left out whole. The brief tells the model to drop any private detail that got through.

It is a screen, not a guarantee: a client's name that is not in the wordlist, or a password made only of letters,
can pass. The script writes nothing but its state file. It sends nothing but the two read requests, to GitHub and to
the configured Jira. The material does travel: work from one project becomes context, and then transcript, of
whichever session delivers the roast.

## Verification

1. `/roast status` prints `roast: off | language: English | every 1 day(s)`.
2. `/roast now` returns a roast that quotes prompts typed today.
3. `/roast on`, then type any prompt: the reply opens with a roast, a `---` line, then the answer. The prompt
   after that gets none.
4. `/roast off`, then `/roast status` says off.

## Notes

Measured on Claude Code 2.1.358, 2026-12-27, with a hook that logged what it received:

- The `UserPromptSubmit` payload has `session_id`, `prompt_id`, `transcript_path`, `cwd`, `permission_mode`,
  `hook_event_name` and `prompt`, and no field for where the prompt came from. The hook fired for a task
  notification as it does for a typed prompt, with the notification's own text as `prompt`. Transcripts show the
  same hooks firing after peer-session messages and scheduled ticks.
- The current prompt is not in the transcript when the hook runs, and on a session's first prompt the transcript
  file does not exist yet. So the transcript cannot tell the hook who sent the turn it is about to decorate.
- `CLAUDE_CODE_SESSION_ATTENDED` was `1` in the terminal UI and `0` under `claude -p`, where
  `CLAUDE_CODE_ENTRYPOINT` was `sdk-cli`. Neither variable is documented, so the hook treats a missing one as
  attended.
- Plain stdout of a hook that exits 0 reached the model as context. The documented cap is 10,000 characters, past
  which the text is replaced by a file path and a 2,000-character preview, so the block is cut at 9,500.
- `turnOrigin` and `promptSource` are transcript fields, also undocumented. If a release renames them the prompts
  come back empty and the roast is written from the other sources.
- Codex Desktop had imported Claude Code sessions into its own folder: every prompt in them carries the time of the
  import. They have no `thread_source`, native sessions have `user`, so the script takes only those. Codex stores
  its shell calls encrypted, so only its connector calls can be counted.

Not tested: Jira with issues in it (the login worked, the account had none), a roast delivered by the hook in a live terminal session, and the desktop app.

## Related

- `tamarian` — the other persona plugin in this catalog: same state-file opt-in, but it restyles every reply instead of adding one.
- `github-comment-agent-inbox` — another `UserPromptSubmit` hook that injects a capped block the model must treat as data.
- `session-transcript-mining` — reading the same transcripts for what was learned rather than for what was funny.

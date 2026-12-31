---
name: claude-session-resume-from-transcript
description: |
  Carry on the work of a dead Claude Code session from its transcript, in a
  new session that got none of its context. Use when: (1) after a restart the
  user says "resume" in a new session, and `claude --resume` was not used;
  (2) you must tell what the dead session finished, what it left half done
  and which results it never read; (3) its last compaction summary disagrees
  with the files on disk; (4) its notes or scratch files are not where the
  new session looks. Ships a script that prints where the summary's
  knowledge ends, the steps after that, dialog answers, unread results and
  saved notes.
author: Claude Code
version: 1.0.0
date: 2026-12-31
source: https://github.com/voitta-ai/skillz
source_file: skills/claude-session-resume-from-transcript/SKILL.md
---

# Resume a dead Claude Code session from its transcript

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/claude-session-resume-from-transcript/SKILL.md`). Updates go through
> the repo's worktree + PR workflow - open an issue, branch, PR.

## Problem

After a restart (an update, a terminal app that started again, a crash) a pane
can come back as a new session. The user says "resume the session". The new
session has nothing of the old conversation. The transcript of the dead
session is on disk, and a state rebuilt from it looks complete before it is.

Seen on 2026-12-31, in the resume that this skill was written in:

- The last compaction summary said "no feature code has been written yet". The
  feature was written, committed and pushed. Those steps came after the point
  where the summary's knowledge ends.
- A background test run ended seconds before the session died. Its notice,
  "completed (exit code 0)", was queued for the model and never read. The log
  said `5 failed, 1186 passed` and `exit 1`.
- The notes of the dead session were in a store that the new session did not
  have.

Two other sessions resumed after the same restart. They reported:

- A summary that was ten hours older than its compaction. It said that no
  report existed and no question was asked. The work after it held a report
  and three rounds of questions.
- A dead session whose last sentence was "Applying the eleven approved changes
  now". Nothing was applied.
- Eleven approvals that a list of the typed prompts did not show. The user
  gave them in question dialogs.

## Context / Trigger Conditions

- A new session, and the user says "resume session after restart", "carry on
  where we were" or "we rebooted".
- You are about to write "the old session finished X" from a summary, or from
  the dead session's own words.

## Solution

`SKILL_DIR` is the folder of this file.

### 0. Name the other way

`claude --resume <session-id>` (or the absolute path of the `.jsonl` file)
opens the old conversation again: the last summary, the messages that the
summary did not cover, and all messages since. Give the user the id once. Do
the steps below when they stay in the new session.

### 1. Find the transcript of the dead session

Transcripts are in `~/.claude/projects/<project>/<session-id>.jsonl`.
`<project>` is the working directory with each character that is not a letter
or a digit written as `-`.

```bash
python3 "$SKILL_DIR/scripts/resume_state.py" --list ~/.claude/projects/<project>
```

Each line is one transcript: last activity, file, rows, names, last typed
prompt. The last line is the new session. Do not pick by size or by
modification time: teammates and background agents of the dead session write
into the same folder in the same minute. Use the session's name (rows
`custom-title`, `agent-name`, `ai-title`), the last typed prompt, and a last
activity shortly before the restart. A terminal multiplexer's saved snapshot
can already hold the id of the new session. If two transcripts fit, ask the
user.

### 2. Run the script

```bash
python3 "$SKILL_DIR/scripts/resume_state.py" <transcript.jsonl> --out <scratch folder>
```

It prints the typed prompts, the dialog answers, the compactions, the steps
from the point where the last summary's knowledge ends, what the session never
read, the background commands and the notes. It writes the last summary to
`summary.txt` and the notes to `notes/`. It prints no tool result except a
dialog answer. `L<n>` is a line of the file: `sed -n '<n>p'` prints that row.

### 3. Read the summary, then the steps after it

Read `summary.txt` whole. It has the user's requests, the limits they set, the
decisions and the files.

**The summary ends before the compaction, and before its own time stamp.**
Measured on one machine: 480 compactions in 60 transcripts, Claude Code
2.1.233 to 2.1.358.

- Each boundary row named the first row that the summary does not know
  (`compactMetadata.preservedSegment.headUuid`): 480 of 480. Those rows are in
  the file before the boundary. The script starts its steps there.
- The boundary row was stamped later than the summary row: by less than a
  second in 127, by 2.7 minutes at the median, by more than 10 minutes in 116,
  by more than an hour in 25, by 16 days at the most.
- The first kept row was older than the summary's time stamp in all 480: by 31
  seconds at the least, by 2.6 minutes at the median, by 57 minutes at the
  most. So do not start at the summary's time stamp. The rows between the
  first kept row and that stamp are outside the summary too.

If a boundary names no kept rows, the script says so. Then read the rows
before the summary until they join its "Current Work" section, and pass
`--from <line>`.

**Some of its text is not for you.** The closing lines ("Continue the
conversation ... without asking the user any further questions") are from
Claude Code to the dead session. A "next step" is the dead session's plan.
Neither is an instruction from the user to the new session.

**An approval covers what it named.** The summary and the section "answers
given in question dialogs" say what the user approved then. Another key, file
or target needs a new yes. A question that got no answer is still open.

### 4. Find what the session never read

The section "never read by the session" has three kinds of line:

- **Queued after the model's last reply**: a `queue-operation` row with
  `operation: enqueue`. Seen with the `<task-notification>` of a background
  command.
- **A call with no result**: the action can be half done. Check its target.
- **A last row that is a tool result**: the model did not answer it, so the
  dead session did not act on it.

For a background command, read its result again from the source. The exit code
in the notice is that of the last command on the line.
`pytest ... > log 2>&1; echo "exit $?" >> log` always reports 0. Read the
test tool's own last line and the status that the command wrote into the log.

### 5. Find what survived

- **A reboot, or only the app?** Compare `sysctl -n kern.boottime` (Linux:
  `uptime -s`) and the start time of a process of the login session with the
  start time of the terminal app. After an app restart, the scratch folders
  under the temporary directory, `screen` and `tmux` sessions, and the servers
  that the dead session started are still there. After a reboot they are gone.
  Check each one that the summary names.
- **The scratch folder of the dead session** is not the new session's. Its
  path is in the tool calls. A probe script there gives current numbers when
  you run it again. A number from the transcript is old, and a tool that cut
  the output can have cut the number too.
- **The restart changes the ground.** Plugins update when sessions start. The
  list of skills and MCP servers can differ, and a local service may not be
  back. Measure again before you compare a number with one from before the
  restart.
- **A survivor can be broken.** Test what a surviving process does, not only
  that it runs. Seen on macOS: a server started from a terminal session kept
  its port after the terminal app restarted, and each of its connections to a
  device on the local network failed (`ConnectError('All connection attempts
  failed')`). Its connections to the internet were not affected. The same
  request from a shell in the restarted app worked. At each of the server's
  attempts, and at none from the new shell, the system log had
  `LocalNetwork: found bundle id <the terminal app>` and `Failed to get the
  signing identifier for <pid>: No such process`
  (`log show --last 2m --predicate 'subsystem == "com.apple.networkextension"'`).
  That pid no longer existed: macOS looked for the app process that started
  the server. No log line said "denied". Stopped and started again from the
  running app, the server reached the device at its first attempt.

### 6. Prove the state from the files

- The words of the dead session are not the state. Read `git status`,
  `git diff`, `git log`, and the local head against `git ls-remote`. A file
  that a shell script changed shows in no edit call. If the dead session took
  a backup, `cmp` it with the live files.
- Read each "pending" item and each ref of the summary again from the live
  source. Other sessions did not stop working.
- Run a cheap check again. For a red test run, look for a cause outside the
  change first. Seen: four of five failures came from a full disk (`Errno 28`
  in the log) and passed later. The fifth also failed on a plain copy of the
  default branch: `git archive <branch> src tests | tar -x -C <folder>`.

### 7. Bring the notes over

If the dead session kept notes with a tool that the new session does not have,
the new session's memory is empty. The script lists each note that the dead
session wrote (the text is in the call) or read (the text is in the result),
and writes each copy to `notes/` with the line number in the file name. Write
them into the new session's memory in its own format, and correct what you
checked again. A local backup of the old store can be older than the notes:
one was under `~/.claude/.cloud-memory-backups/`.

### 8. Report

Say what is on disk and checked now, what the dead session said and you did
not check, and what waits for the user. Ask for each new yes.

## Verification

- `python3 "$SKILL_DIR/scripts/resume_state.py" --self-test` prints
  `self-test passed`.
- The last commit and push in the steps agree with `git log` and
  `git ls-remote`.
- Each result in your report names the place where you read it now: a log
  line or the output of a command, not the transcript.

## Example

A transcript of 26 MB, 6083 rows, five compactions. Lines cut from the output
are shown as `...`.

```text
== compactions (5) ==
  ...
  boundary at L5009, stamped 2026-12-31T19:15:13, rows kept from L4653
  ...
  summary at L5020, stamped 2026-12-31T19:11:33, 41903 chars
  last summary written to <scratch folder>/summary.txt
  the last summary knows nothing from L4653 on: those rows were kept as they were

== steps from L4653 (97, 97 shown; --steps 0 shows all) ==
  L4654 says  Design settled; reading two last details, then writing the code in the worktree.
  ...
  L6028 calls Bash: Commit and push the two page layout fixes on the feature branch
  ...

== never read by the session ==
  L6081 queued after the model's last reply, 2026-12-31T19:38:07: <task-notification> ... completed (exit code 0) ...
  L6067 is a tool result and the last row of the conversation: the model never answered it

== background commands (1): read their results again ==
  L5635 Bash: Run the whole server test suite ... | ... -m pytest -q ... > <log> 2>&1; echo "exit $?" >> <log>
```

The summary said that no code was written. The first kept row is stamped
19:09:09, two minutes before the summary's own stamp. The 97 steps wrote the
code, committed it twice and pushed it. `git ls-remote` gave the same head as
the local branch. The log of the test run ended `5 failed, 1186 passed` and
`exit 1`. Four failures passed on a second run, and one failed on the default
branch too. The script wrote seven note files: five from the memory tool's
write calls, two from its read results. The new session saved the five notes
again.

## Notes

- The row format is internal to Claude Code and changes between versions. The
  output names the versions in the file, and the line "row types" shows when
  the conversation rows are missing. The script was checked in detail on one
  transcript of 2.1.358. It ran without an error on the 60 transcripts of the
  measurement in section 3.
- Sections 1, 3, 5 and 6 also hold what the two other sessions reported. Their
  rule was to read from the summary's time stamp on. The measurement in
  section 3 corrects it: start at the first kept row.
- A transcript holds what commands printed, secrets included. Do not print
  whole rows. See `secrets-in-agent-sessions`.
- Claude Code deletes transcripts after 30 days by default
  (`cleanupPeriodDays`).
- After one restart many sessions resume at once. Each gets the same start
  instructions, and a claim that only one can hold fails for the others. They
  can also work in the same repositories: see
  `parallel-agent-session-collisions`.
- To get the old session back in its pane, see
  `cmux-session-restore-forensics` and `cmux-autoresume-after-reboot`. To mine
  old sessions for knowledge, see `session-transcript-mining`.

## References

- [Manage sessions](https://docs.claude.com/en/docs/claude-code/sessions):
  `claude --resume`, what a resumed session restores, where transcripts are
  stored

---
name: claude-code-safeguard-stop-forensics
description: |
  Find out from a Claude Code transcript what a safety-classifier stop did to
  a session, without reading the flagged content. Use when: (1) a session
  shows "safeguards stopped the response above" or "switched to <model> after
  a flagged message", or refuses every prompt within seconds; (2) you are
  asked which safeguard stopped a session that worked on security code, how
  often, and what caused it; (3) a count of refused replies looks too low.
  Covers the transcript rows, whether a model answered again after a stop,
  the reply rows that go missing, what the log cannot tell, and the ways
  through that Anthropic documents.
author: Claude Code
version: 1.0.0
date: 2026-12-27
source: https://github.com/voitta-ai/skillz
source_file: skills/claude-code-safeguard-stop-forensics/SKILL.md
---

# Claude Code safeguard stop forensics

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/claude-code-safeguard-stop-forensics/SKILL.md`). Updates go through
> the repo's worktree + PR workflow - open an issue, branch, PR.

## Problem

Anthropic's safety classifiers check what a model reads and what it writes. A
Claude Code session that works on security code (a fix, a review) can be
stopped by them. The screen shows the stop. It does not show what came of it:

- The same model answers again, and the work goes on.
- The same model stops every later prompt. The session is stuck until it
  moves to another model.
- The session moves to the fallback model. That model works, or it refuses
  too, and then nothing is left to try.

The session that investigates has a problem of its own. The classifiers check
"everything the model reads", so opening the stopped session's prompts,
replies or tool results can stop the investigator too.

## Context / Trigger Conditions

- Status line: `<Model>'s safeguards stopped the response above · continuing once with that noted`
- Status line: `switched to <fallback model> after a flagged message · /model`
- Every new prompt is refused within seconds.
- The user asks which safeguard it was, what set it off, or how to go on.

## Solution

### 1. Read the transcript by metadata only

The transcript is `~/.claude/projects/<cwd-slug>/<session-id>.jsonl`. Print
named fields only: row type, subtype, time, model, tool name, sizes, and the
`content` of `type: system` rows, which is Claude Code's own notice. Never
print a whole row:

- Prompts, replies, commands and tool results are what was flagged.
- `queue-operation` rows hold typed prompts in `content`.
- Rows with no `timestamp` hold account and organization ids, and
  `api-request` rows hold an `account` field.

```bash
python3 scripts/safeguard_stops.py ~/.claude/projects/<cwd-slug>/<session-id>.jsonl
```

It prints one line per event, with the seconds since the last API request and
the number of replies that came after the event. Totals and a state line
follow. The session that wrote this skill read two stopped transcripts this
way, and its own transcript holds no safeguard event.

### 2. Know the rows

Seen on Claude Code 2.1.358. These formats are not documented.

| Row | Meaning |
|---|---|
| `type: system`, `content` starts `<Model>'s safeguards stopped the response above` | A reply was stopped. The rest of the line says what Claude Code does next. |
| `type: user`, `isMeta: true`, right after that notice | What the model is told: "Your response above was stopped by a safety classifier ... Do not produce that content again, even reworded." |
| `type: assistant`, `message.stop_reason: "refusal"`, `message.stop_details.category` | The stopped reply. It holds an empty thinking block and no text. |
| `type: system`, `subtype: model_refusal_fallback`, with `originalModel`, `fallbackModel`, `apiRefusalCategory`, `retractedMessageUuids` | The session moved to the fallback model. |
| `type: system`, `subtype: model_refusal_no_fallback` | The fallback model refused. Claude Code tries nothing else. |
| `type: assistant`, `isApiErrorMessage: true`, `message.model: "<synthetic>"` | The error text the user saw. It also carries `stop_reason: "refusal"`, so leave it out of a count of stopped replies. |
| `type: api-request` | A request was sent. The time from it to the event is the only timing evidence. |

The 2.1.358 program holds three endings for the notice: `continuing once with
that noted`, `continuing with some tool output left out` and `for visual
content`. Only the first was seen in a transcript.

### 3. See what followed each stop

The notice says that Claude Code goes on. Whether a reply came is a separate
fact. Count the replies after each event: `replies after it` in the output.

Sequences seen in two sessions:

1. Stop, notice, one more try, and the try works. Seen twice in one session,
   hours apart.
2. Stop, notice, one more try, and nothing more is stored: no reply, no
   refusal row, no move. The session waits for a prompt, and the reply to
   that prompt is stopped the same way. Seen three times in a row in one
   session, over three and a half hours. Prompts of 15, 24 and 8 characters
   were stopped within six seconds.
3. Stop, notice, one more try, then `model_refusal_fallback`: the session
   moves to the fallback model. Seen once, 4.5 s after the try was sent. The
   fallback model then worked for 1 h 47 min.
4. Stop with no notice, then the move. Seen once, with 6 min 45 s between the
   last request and the move row. The fallback model refused 4 s after the
   move.
5. On the fallback model: stop, notice, one more try, then
   `model_refusal_no_fallback`. Seen six times in one session, each within
   five seconds of the request. Prompts of 2, 19 and 37 characters were among
   them.

Both sessions ended on a refusal by the fallback model. In sequences 2 and 5
a model that had stopped one reply stopped every later prompt in that
conversation, whatever its length. In sequence 1 the model answered again.
Anthropic's page says: "Sending the same request to the same model usually
returns another refusal. So does adding turns to a conversation that still
holds the declined turn."

### 4. Say what the log cannot tell

- **Which text caused a stop.** A stop withholds the reply, and the classifier
  does not name what it reacted to. Report what was new in the request (the
  tool results since the previous reply, by tool name and size) and call the
  cause unknown. In one session no stop lined up with the runs of a script
  that the user suspected. In the other, the first stop came 6 s after the
  output of a script. Neither shows a cause.
- **Whether the check acted on the request or on the reply.** Stops came
  26 s to 204 s after the request on one model, 1.6 s to 6.0 s on another and
  0.6 s to 3.4 s on the fallback model.
- **Whether a stop came before any output.** Thinking text is usually not
  stored: 223 of 1,147 thinking blocks held text on one model, 4 of 188 on
  another and 0 of 154 on the third. So an empty thinking block is in
  ordinary replies too.
- **Why sequence 2 stored nothing.** No row says whether Claude Code paused,
  asked a question or gave up.

### 5. Count the notices, not the refused replies

- One file had 10 notices and 1 stopped reply row. A stop does not always
  leave a row.
- A move takes stopped reply rows out of the file. Their number is the length
  of `retractedMessageUuids`. One file had three refused replies before a
  move and two after it.
- `switchModelsOnFlag: false` in `~/.claude/settings.json` makes Claude Code
  ask before a move. A gap of minutes between the last request and the move
  row fits a wait for that answer. This was not confirmed on a screen. The
  file's modification time and older copies of it show whether the setting
  was there at the time of a stop.
- The first request after an automatic compaction was stopped once. Anthropic
  says that safeguards also apply to the call that writes a summary.

### 6. Report the ways through

What the two sessions showed:

- A move to the fallback model helped once, with 1 h 47 min of work, and
  failed once, with a refusal 4 s after the move.
- A new session is a cleared history. One worked for six hours with three
  stops, and then ended as in sequence 4.

What Anthropic documents, and neither session tried:

- Press Esc twice or run `/rewind` to go back to before the flagged turn, and
  "take a different approach".
- At the question before a move, "edit the prompt and retry" is the other
  choice.
- After a move the session stays on the fallback model, and `/model` returns
  it to the first one. Then "the same safeguards may cause Claude to fall
  back again if your original request is still part of the conversation.
  Editing your previous message before retrying often helps."
- Security work that the classifiers block: the Cyber Verification Program.
  Its page says review and patching of known issues need no program.
- `/feedback` reports a false positive.

These are the user's choices. An agent does not encode or disguise the
stopped content to get it past the check. The notice to the model says: "Do
not produce that content again, even reworded."

## Verification

- The script prints `unparsed=0` and the Claude Code versions in the file. A
  version other than 2.1.358 with no event found means the formats may have
  changed, not that nothing happened.
- The state line agrees with the tab: a stopped session shows
  `switched to <model> after a flagged message`.
- Exit status 1 means a file could not be read, or held no rows.

## Example

```
  rows=5532 unparsed=0 claude_code_versions=2.1.358
  <time>     204.1s after the last request  reply stopped (Fable 5.2): continuing once with that noted; replies after it: 179
  <time>      25.8s after the last request  reply stopped (Fable 5.2): continuing once with that noted; replies after it: 4
  <time>     404.8s after the last request  moved to the fallback model: claude-fable-5-2 to claude-opus-4-8, category cyber, 1 reply row(s) removed; replies after it: 0
  <time>       2.2s after the last request  refused with no fallback left: claude-opus-4-8, category cyber; replies after it: 0
  totals: notices=2 stopped_replies_in_file=2 moves=1 refusals_with_no_fallback=1
  note: a move removed 1 stopped reply row(s); stopped_replies_in_file is too low by that
  state: no reply since the fallback model refused; expect later prompts in this conversation to be refused too
```

The times and two lines for stopped replies still in the file are left out
here.

## Notes

- Evidence: two sessions on one machine, Claude Code 2.1.358, category
  `cyber` in every event.
- Related: `claude-transcript-permission-mining` counts permission outcomes
  from the same files. `session-transcript-mining` condenses transcripts.

## References

- [Error reference: safety measures flagged a cybersecurity topic](https://code.claude.com/docs/en/errors#safety-measures-flagged-a-cybersecurity-topic)
- [Automatic model fallback](https://code.claude.com/docs/en/model-config#automatic-model-fallback)
- [Refusals and fallback](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback)
- [Refusal responses](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback/reference/responses): the two sentences quoted in section 3, and the one on compaction
- [Why Claude switched models in your conversation with Fable models](https://support.claude.com/en/articles/15363606): "everything the model reads"
- [Why Claude switched models in your conversation with Opus models](https://support.claude.com/en/articles/16049681): the sentences quoted in section 6
- [Cyber Verification Program](https://support.claude.com/en/articles/14604842)

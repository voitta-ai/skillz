#!/usr/bin/env python3
"""Print what a fresh session needs to carry on the work of a dead Claude Code session.

From one transcript (~/.claude/projects/<cwd-slug>/<session-id>.jsonl) it prints:

  - the session's names, its Claude Code versions and its last activity
  - the prompts a person typed, and the answers they gave in question dialogs
  - each compaction, and the row where the last summary's knowledge ends
  - the steps from that row on: the model's text and one line per tool call
  - what the session never read: what was queued for the model after its last
    reply, tool calls with no result, a last row that got no answer
  - the background commands (read their results again)
  - the notes it saved with a memory tool (the text is in the call) or read with
    one (the text is in the result), or wrote into a memory folder

It prints no tool result except a dialog answer, so a secret that a command
printed in the old session is not printed again. With --out DIR it writes the
last summary to DIR/summary.txt and every note to DIR/notes/.

Usage: resume_state.py <transcript.jsonl> [--out DIR] [--from LINE] [--steps N]
       resume_state.py --list <folder of transcripts>
       resume_state.py --self-test

LINE numbers are line numbers of the file (sed -n '<LINE>p' prints the row).
Exit status: 0 when the file was read, 1 when it could not be read or held no
conversation, 2 for wrong arguments. The row format is internal to Claude Code
and can change, so the output names the versions found in the file. Checked in
detail on a transcript of 2.1.358, and run without an error on 60 transcripts
of 2.1.233 to 2.1.358.
"""
import argparse
import glob
import json
import os
import re
import sys
from collections import Counter

SUMMARY_START = "This session is being continued from a previous conversation"
# user rows that Claude Code writes itself, stored like typed prompts
NOT_TYPED = ("<command-", "<local-command-", "<task-notification", "<bash-", "<system-reminder",
             "[Request interrupted", SUMMARY_START)
ABOUT_KEYS = ("description", "file_path", "path", "skill", "query", "pattern", "url", "to", "command")
PATH_KEYS = ("file_path", "path", "name", "key")
NOTE_FIELDS = ("content", "file_text", "text", "body")
NAME_KEYS = ("customTitle", "agentName", "aiTitle")
DIALOG = "AskUserQuestion"


def load(path):
    """Return (numbered, bad): the rows as (line number, row), and how many lines did not parse."""
    numbered, bad = [], 0
    with open(path, errors="replace") as handle:
        for line, raw in enumerate(handle, 1):
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
            except ValueError:
                row = None
            if isinstance(row, dict):
                numbered.append((line, row))
            else:
                bad += 1
    retval = (numbered, bad)
    return retval


def as_dict(value):
    retval = value if isinstance(value, dict) else {}
    return retval


def blocks(row):
    """Return the content blocks of a user or assistant row."""
    content = as_dict(row.get("message")).get("content")
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    retval = [block for block in content or [] if isinstance(block, dict)]
    return retval


def text_of(row):
    retval = "\n".join(str(block.get("text", "")) for block in blocks(row) if block.get("type") == "text")
    return retval


def result_text(block):
    """Return the text of a tool_result block."""
    content = block.get("content")
    if isinstance(content, list):
        content = "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    retval = str(content or "")
    return retval


def one_line(text, limit):
    flat = " ".join(str(text).split())
    retval = flat if len(flat) <= limit else flat[:limit] + " ..."
    return retval


def is_summary(row):
    """True for the row that holds a compaction summary."""
    retval = row.get("type") == "user" and (bool(row.get("isCompactSummary")) or text_of(row).startswith(SUMMARY_START))
    return retval


def typed_text(row):
    """Return the text of a prompt that a person typed, or '' for every other row."""
    retval = ""
    if row.get("type") == "user" and not row.get("isSidechain") and not row.get("isMeta") and not is_summary(row):
        text = text_of(row).strip()
        if text and not text.startswith(NOT_TYPED):
            retval = text
    return retval


def first_text(given, keys):
    """Return the first non-empty string among the given keys of a tool call's input, or ''."""
    retval = ""
    for key in keys:
        if isinstance(given.get(key), str) and given[key].strip():
            retval = given[key]
            break
    return retval


def about(block):
    """Return a short label for a tool call: the tool and what the call was for."""
    label = one_line(first_text(as_dict(block.get("input")), ABOUT_KEYS), 160)
    retval = "%s: %s" % (block.get("name"), label) if label else str(block.get("name"))
    return retval


def note_of(block):
    """Return (path, text) when a tool call holds a note, else None. text is None for an edit or a read."""
    name = str(block.get("name") or "")
    given = as_dict(block.get("input"))
    path = first_text(given, PATH_KEYS)
    retval = None
    if "memory" in name.lower() and (path or first_text(given, NOTE_FIELDS)):
        retval = (path or name, first_text(given, NOTE_FIELDS) or None)
    elif name in ("Write", "Edit") and "/memory/" in path:
        retval = (path, given.get("content") if name == "Write" else None)
    return retval


def collect(numbered, start=None):
    """Return the state of a session: a dict of the lists that render() prints."""
    line_of = {row["uuid"]: line for line, row in numbered if isinstance(row.get("uuid"), str)}
    state = {"rows": len(numbered), "types": Counter(), "versions": Counter(), "cwds": [], "branches": [],
             "names": {}, "latest": "", "typed": [], "answers": [], "boundaries": [], "summaries": [], "steps": [],
             "open_calls": [], "unread": [], "unanswered": None, "background": [], "notes": [], "start": 0,
             "kept": None}
    calls, dialogs, reads, queued, steps = {}, set(), {}, [], []
    last_reply, last_line, last_row = 0, 0, {}
    for line, row in numbered:
        kind = str(row.get("type"))
        state["types"][kind] += 1
        if row.get("version"):
            state["versions"][str(row["version"])] += 1
        for key, into in (("cwd", "cwds"), ("gitBranch", "branches")):
            if row.get(key) and row[key] not in state[into]:
                state[into].append(row[key])
        for key in NAME_KEYS:
            if row.get(key):
                state["names"][key] = row[key]
        stamp = row.get("timestamp") if isinstance(row.get("timestamp"), str) else ""
        state["latest"] = max(state["latest"], stamp)      # rows are not in time order around a compaction
        if kind == "system" and row.get("subtype") == "compact_boundary":
            kept = as_dict(as_dict(row.get("compactMetadata")).get("preservedSegment"))
            state["boundaries"].append((line, stamp, line_of.get(kept.get("headUuid"))))
        elif kind == "queue-operation" and row.get("operation") == "enqueue":
            queued.append((line, stamp, one_line(row.get("content", ""), 900)))
        if kind not in ("user", "assistant") or row.get("isSidechain"):
            continue
        last_line, last_row = line, row
        if is_summary(row):
            state["summaries"].append((line, stamp, text_of(row)))
            continue
        typed = typed_text(row)
        if typed:
            state["typed"].append((line, stamp, one_line(typed, 200)))
            steps.append((line, "asks ", one_line(typed, 300)))
        for block in blocks(row):
            if block.get("type") == "tool_result":
                uid = block.get("tool_use_id")
                calls.pop(uid, None)
                if uid in dialogs:
                    state["answers"].append((line, stamp, one_line(result_text(block), 1200)))
                    steps.append((line, "answr", one_line(result_text(block), 300)))
                if uid in reads and result_text(block).strip():
                    state["notes"].append(reads[uid] + (result_text(block),))
            if kind != "assistant":
                continue
            last_reply = line
            if block.get("type") == "text" and str(block.get("text", "")).strip():
                steps.append((line, "says ", one_line(block["text"], 300)))
            elif block.get("type") == "tool_use":
                calls[block.get("id")] = (line, about(block))
                steps.append((line, "calls", about(block)))
                given = as_dict(block.get("input"))
                if block.get("name") == DIALOG:
                    dialogs.add(block.get("id"))
                if given.get("run_in_background"):
                    state["background"].append((line, about(block), one_line(given.get("command", ""), 600)))
                note = note_of(block)
                if note and note[1] is None and "memory" in str(block.get("name")).lower():
                    reads[block.get("id")] = (line, "%s (its result)" % block.get("name"), note[0])
                elif note:
                    state["notes"].append((line, str(block.get("name")), note[0], note[1]))
    state["open_calls"] = sorted(calls.values())
    state["unread"] = [item for item in queued if item[0] > last_reply]
    if last_row.get("type") == "user":
        state["unanswered"] = (last_line, "a prompt" if typed_text(last_row) else "a tool result")
    if start is None and state["summaries"]:
        # The summary knows nothing from the first kept row on. Do not use the summary's own time stamp for
        # this: in 480 measured compactions the first kept row was older than that stamp, by 31 s to 57 min.
        start = state["boundaries"][-1][2] if state["boundaries"] else None
        state["kept"] = bool(start)
        start = start or state["summaries"][-1][0]
    state["start"] = start or 0
    state["steps"] = [step for step in steps if step[0] >= state["start"]]
    retval = state
    return retval


def render(path, state, bad, out, limit):
    """Return the report as lines. With `out`, also write the last summary and the notes there."""
    lines = []
    add = lines.append
    add("transcript: %s" % path)
    add("rows: %d (%d unreadable) | Claude Code %s | last activity %s"
        % (state["rows"], bad, ", ".join(sorted(state["versions"])) or "version not recorded", state["latest"][:19]))
    add("names: %s" % (", ".join("%s=%r" % item for item in sorted(state["names"].items())) or "none"))
    add("cwd: %s | branch: %s" % (", ".join(state["cwds"]) or "?", ", ".join(state["branches"]) or "?"))
    add("row types: %s" % ", ".join("%s %d" % item for item in state["types"].most_common(8)))
    add("")
    add("== prompts a person typed (%d) ==" % len(state["typed"]))
    for line, stamp, text in state["typed"]:
        add("  L%d %s  %s" % (line, stamp[:19], text))
    add("")
    add("== answers given in question dialogs (%d) ==" % len(state["answers"]))
    for line, stamp, text in state["answers"]:
        add("  L%d %s  %s" % (line, stamp[:19], text))
    add("")
    add("== compactions (%d) ==" % len(state["boundaries"]))
    for line, stamp, kept_from in state["boundaries"]:
        kept = ", rows kept from L%d" % kept_from if kept_from else ""
        add("  boundary at L%d, stamped %s%s" % (line, stamp[:19], kept))
    for line, stamp, text in state["summaries"]:
        add("  summary at L%d, stamped %s, %d chars" % (line, stamp[:19], len(text)))
    if state["summaries"]:
        if out:
            with open(os.path.join(out, "summary.txt"), "w") as handle:
                handle.write(state["summaries"][-1][2])
            add("  last summary written to %s" % os.path.join(out, "summary.txt"))
        else:
            add("  pass --out DIR to write the last summary to a file")
        if state["kept"]:
            add("  the last summary knows nothing from L%d on: those rows were kept as they were" % state["start"])
        elif state["kept"] is False:
            add("  no kept rows are named: read the rows before L%d and find where the summary ends (--from LINE)"
                % state["summaries"][-1][0])
    add("")
    steps = state["steps"]
    shown = steps if not limit else steps[-limit:]
    add("== steps from L%d (%d, %d shown; --steps 0 shows all) ==" % (state["start"], len(steps), len(shown)))
    for line, kind, text in shown:
        add("  L%d %s %s" % (line, kind, text))
    add("")
    add("== never read by the session ==")
    for line, stamp, text in state["unread"]:
        add("  L%d queued after the model's last reply, %s: %s" % (line, stamp[:19], text))
    for line, label in state["open_calls"]:
        add("  L%d call with no result (it may be half done): %s" % (line, label))
    if state["unanswered"]:
        add("  L%d is %s and the last row of the conversation: the model never answered it" % state["unanswered"])
    if not (state["unread"] or state["open_calls"] or state["unanswered"]):
        add("  nothing found")
    add("")
    add("== background commands (%d): read their results again ==" % len(state["background"]))
    for line, label, command in state["background"]:
        add("  L%d %s | %s" % (line, label, command))
    add("")
    add("== notes it saved or read (%d) ==" % len(state["notes"]))
    for line, tool, where, text in state["notes"]:
        target = ""
        if out and text is not None:
            os.makedirs(os.path.join(out, "notes"), exist_ok=True)
            name = "L%d-%s" % (line, re.sub(r"[^\w.\-]", "_", os.path.basename(where)) or "note")
            target = os.path.join(out, "notes", name)   # the line number keeps every copy of one note
            with open(target, "w") as handle:
                handle.write(text)
        size = "an edit: read the file itself" if text is None else "%d chars" % len(text)
        add("  L%d %s %s (%s)%s" % (line, tool, where, size, " -> " + target if target else ""))
    retval = lines
    return retval


def list_sessions(folder):
    """Return one line per transcript in a folder, oldest last activity first: which one is the dead session?"""
    found = []
    for path in glob.glob(os.path.join(folder, "*.jsonl")):
        state = collect(load(path)[0])
        last = state["typed"][-1][2][:70] if state["typed"] else ""
        found.append((state["latest"][:19], os.path.basename(path), state["rows"],
                      ", ".join("%s=%r" % item for item in sorted(state["names"].items())), last))
    retval = ["%s  %s  %d rows  %s  | last prompt: %s" % item for item in sorted(found)]
    return retval


def self_test():
    def use(uid, name, given):
        retval = {"type": "tool_use", "id": uid, "name": name, "input": given}
        return retval

    def result(uid, text="SECRET"):
        part = {"type": "tool_result", "tool_use_id": uid, "content": text}
        retval = {"type": "user", "message": {"content": [part]}}
        return retval

    def says(uuid, stamp, *parts):
        retval = {"type": "assistant", "uuid": uuid, "timestamp": stamp, "message": {"content": list(parts)}}
        return retval

    rows = [
        {"type": "user", "timestamp": "2026-01-01T00:00:01Z", "version": "9.9.9", "cwd": "/w", "gitBranch": "b",
         "message": {"content": "do the thing"}},
        says("a1", "2026-01-01T00:00:02Z", {"type": "text", "text": "old step"}),
        says("a2", "2026-01-01T00:00:06Z", {"type": "text", "text": "kept step"},
             use("t1", "Bash", {"description": "run tests", "command": "pytest > log; echo done",
                                "run_in_background": True}),
             use("q1", DIALOG, {"questions": []})),
        result("t1"),
        result("q1", 'Your questions have been answered: "May I?"="Yes"'),
        {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-01-01T00:00:08Z",
         "compactMetadata": {"preservedSegment": {"headUuid": "a2"}}},
        {"type": "user", "isCompactSummary": True, "timestamp": "2026-01-01T00:00:07Z",
         "message": {"content": SUMMARY_START + ". No code written yet."}},
        says("a3", "2026-01-01T00:00:09Z", {"type": "text", "text": "after summary"},
             use("t2", "mcp__memory__memory_write", {"path": "/x/note.md", "content": "note body"}),
             use("t4", "mcp__memory__memory_read", {"path": "/x/old.md"})),
        result("t2"),
        result("t4", "old note body"),
        says("a4", "2026-01-01T00:00:10Z", use("t3", "Read", {"file_path": "/f"})),
        {"type": "queue-operation", "operation": "enqueue", "timestamp": "2026-01-01T00:00:11Z",
         "content": "<task-notification> completed (exit code 0)"},
        {"type": "custom-title", "customTitle": "the pane"},
    ]
    state = collect(list(enumerate(rows, 1)))
    assert [item[0] for item in state["typed"]] == [1]
    assert state["boundaries"] == [(6, "2026-01-01T00:00:08Z", 3)] and state["start"] == 3 and state["kept"]
    assert [item[0] for item in state["summaries"]] == [7]
    assert [step[2] for step in state["steps"] if step[1] == "says "] == ["kept step", "after summary"]
    assert [item[2] for item in state["answers"]] == ['Your questions have been answered: "May I?"="Yes"']
    assert state["open_calls"] == [(11, "Read: /f")]
    assert [item[0] for item in state["unread"]] == [12]
    assert state["unanswered"] is None
    assert state["background"] == [(3, "Bash: run tests", "pytest > log; echo done")]
    assert state["notes"] == [(8, "mcp__memory__memory_write", "/x/note.md", "note body"),
                              (8, "mcp__memory__memory_read (its result)", "/x/old.md", "old note body")]
    assert state["latest"] == "2026-01-01T00:00:11Z" and state["names"] == {"customTitle": "the pane"}
    text = "\n".join(render("t.jsonl", state, 0, None, 0))
    assert "SECRET" not in text and "note body" not in text and "L12 queued" in text and '"May I?"="Yes"' in text
    assert "knows nothing from L3 on" in text
    assert collect(list(enumerate(rows[:4], 1)))["unanswered"] == (4, "a tool result")
    assert collect(list(enumerate(rows, 1)), start=11)["steps"] == [(11, "calls", "Read: /f")]
    unnamed = [dict(row, compactMetadata={}) if row.get("subtype") else row for row in rows]
    bare = collect(list(enumerate(unnamed, 1)))
    assert bare["start"] == 7 and bare["kept"] is False   # no kept rows named: the steps start at the summary
    assert "no kept rows are named" in "\n".join(render("t.jsonl", bare, 0, None, 0))
    print("self-test passed")


def main():
    parser = argparse.ArgumentParser(description="Print what a fresh session needs to carry on a dead session's work.")
    parser.add_argument("transcript", nargs="?")
    parser.add_argument("--out", help="folder for the last summary and the notes")
    parser.add_argument("--from", dest="start", type=int, help="print the steps from this line on")
    parser.add_argument("--steps", type=int, default=400, help="print the last N steps (0: all)")
    parser.add_argument("--list", dest="folder", help="list the transcripts of one project folder")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    status = 0
    if args.self_test:
        self_test()
    elif args.folder:
        print("\n".join(list_sessions(args.folder)))
    elif not args.transcript:
        parser.error("give a transcript, --list or --self-test")
    else:
        numbered, bad = [], 0
        try:
            numbered, bad = load(args.transcript)
        except OSError as error:
            print("cannot read %s: %s" % (args.transcript, error), file=sys.stderr)
            status = 1
        state = collect(numbered, args.start)
        if status == 0 and not (state["types"]["user"] or state["types"]["assistant"]):
            print("no conversation rows in %s: wrong file, or the row format changed" % args.transcript,
                  file=sys.stderr)
            status = 1
        if status == 0:
            if args.out:
                os.makedirs(args.out, exist_ok=True)
            print("\n".join(render(args.transcript, state, bad, args.out, args.steps)))
    return status


if __name__ == "__main__":
    sys.exit(main())

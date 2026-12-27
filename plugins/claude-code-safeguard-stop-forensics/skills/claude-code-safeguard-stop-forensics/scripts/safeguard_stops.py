#!/usr/bin/env python3
"""List the safeguard events in Claude Code transcripts, by metadata only.

For each event it prints the time, the seconds since the last API request, a
label, and how many replies came after it. It prints no prompt, reply, command,
tool result or id field, so the session that runs it does not load the content
that was flagged.

Usage: safeguard_stops.py <transcript.jsonl> [<transcript.jsonl> ...]

Exit status: 0 when every file was read, 1 when a file could not be read or
held no rows, 2 for no arguments. Row formats are those of Claude Code
2.1.358. They are not documented and can change, so the output names the
versions found in a file.
"""
import json
import re
import sys
from datetime import datetime

NOTICE_RE = re.compile(r"^(.{2,40})'s safeguards stopped the response above\W*(.*)$", re.S)
NOTICE = "notice"
KEPT = "kept"
MOVE = "move"
DEAD = "dead"


def parse_time(stamp):
    """Return a datetime for an ISO timestamp, or None."""
    retval = None
    if isinstance(stamp, str) and stamp:
        try:
            retval = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            retval = None
    return retval


def message_of(row):
    """Return the message object of a row, or an empty dict."""
    message = row.get("message")
    retval = message if isinstance(message, dict) else {}
    return retval


def ordinary_reply(row):
    """True for a reply that is neither stopped nor the on-screen error text."""
    retval = (row.get("type") == "assistant" and not row.get("isApiErrorMessage")
              and message_of(row).get("stop_reason") != "refusal")
    return retval


def classify(row):
    """Return (kind, label, removed rows) for a safeguard row, or None."""
    retval = None
    kind = row.get("type")
    subtype = row.get("subtype") or ""
    message = message_of(row)
    content = row.get("content")
    notice = NOTICE_RE.match(content) if isinstance(content, str) else None
    if kind == "system" and notice:
        ending = " ".join(notice.group(2).split())[:70] or "no ending text"
        label = "reply stopped (%s): %s" % (notice.group(1), ending)
        retval = (NOTICE, label, 0)
    elif kind == "system" and subtype == "model_refusal_fallback":
        removed = row.get("retractedMessageUuids")
        removed = len(removed) if isinstance(removed, list) else 0
        label = "moved to the fallback model: %s to %s, category %s, %d reply row(s) removed" % (
            row.get("originalModel"), row.get("fallbackModel"), row.get("apiRefusalCategory"), removed)
        retval = (MOVE, label, removed)
    elif kind == "system" and subtype == "model_refusal_no_fallback":
        label = "refused with no fallback left: %s, category %s" % (
            row.get("originalModel"), row.get("apiRefusalCategory"))
        retval = (DEAD, label, 0)
    elif kind == "assistant" and message.get("stop_reason") == "refusal" and not row.get("isApiErrorMessage"):
        details = message.get("stop_details")
        if not isinstance(details, dict):
            details = {}
        label = "stopped reply still in the file: %s, category %s" % (message.get("model"), details.get("category"))
        retval = (KEPT, label, 0)
    return retval


def kind_of(row):
    """Return the kind of a safeguard row, or None."""
    found = classify(row)
    retval = found[0] if found else None
    return retval


def read_rows(path, tally):
    """Yield the parsed rows of a transcript; count the lines that do not parse."""
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                row = None
            if isinstance(row, dict):
                yield row
            else:
                tally["unparsed"] += 1


def collect(rows):
    """Return the safeguard events of parsed rows, each with the replies that came after it."""
    events = []
    versions = set()
    count = 0
    last_request = None
    replies = set()
    for row in rows:
        count += 1
        if isinstance(row.get("version"), str):
            versions.add(row["version"])
        when = parse_time(row.get("timestamp"))
        if row.get("type") == "api-request" and when:
            last_request = when
        found = classify(row)
        if found:
            if events:
                events[-1]["replies"] = len(replies)
            replies = set()
            events.append({"when": when, "request": last_request, "kind": found[0], "label": found[1],
                           "removed": found[2], "replies": 0})
        elif ordinary_reply(row):
            # one reply is stored as several rows that share a message id
            replies.add(message_of(row).get("id") or "row-%d" % count)
    if events:
        events[-1]["replies"] = len(replies)
    retval = {"events": events, "rows": count, "versions": sorted(versions)}
    return retval


def state(events):
    """Return one line that says how the session stands, from its last event."""
    retval = "no safeguard event found"
    if events:
        last = events[-1]
        if last["replies"]:
            retval = "the session went on: %d replies after the last safeguard event" % last["replies"]
        elif last["kind"] == DEAD:
            # with no move before it, the first model refused in a category that has no fallback
            moved = any(event["kind"] == MOVE for event in events)
            who = "the fallback model refused" if moved else "a refusal with no fallback to try"
            retval = "no reply since %s; expect later prompts in this conversation to be refused too" % who
        elif last["kind"] == MOVE:
            retval = "moved to the fallback model, and no reply from it is in the file"
        else:
            retval = "no reply has followed the last stop"
    return retval


def report(path, found, unparsed):
    """Print the events of one transcript."""
    counts = {NOTICE: 0, KEPT: 0, MOVE: 0, DEAD: 0}
    removed_total = 0
    print(path)
    print("  rows=%d unparsed=%d claude_code_versions=%s" % (
        found["rows"], unparsed, ",".join(found["versions"]) or "-"))
    for event in found["events"]:
        counts[event["kind"]] += 1
        removed_total += event["removed"]
        stamp = event["when"].isoformat(timespec="seconds") if event["when"] else "-"
        gap = "-"
        if event["when"] and event["request"]:
            gap = "%.1fs" % (event["when"] - event["request"]).total_seconds()
        tail = "" if event["kind"] == KEPT else "; replies after it: %d" % event["replies"]
        print("  %s  %9s after the last request  %s%s" % (stamp, gap, event["label"], tail))
    print("  totals: notices=%d stopped_replies_in_file=%d moves=%d refusals_with_no_fallback=%d" % (
        counts[NOTICE], counts[KEPT], counts[MOVE], counts[DEAD]))
    if removed_total:
        print("  note: a move removed %d stopped reply row(s); stopped_replies_in_file is too low by that" % removed_total)
    if counts[NOTICE] > counts[KEPT]:
        print("  note: %d notice(s) but %d stopped reply row(s); a stop does not always leave a row, so count the notices" % (
            counts[NOTICE], counts[KEPT]))
    if unparsed:
        print("  note: %d line(s) could not be parsed; every count can be too low" % unparsed)
    if found["rows"]:
        print("  state: %s" % state(found["events"]))
    else:
        print("  state: nothing to read, the file holds no rows")


def selfcheck():
    """Fail early if the row patterns this script relies on stop matching."""
    notice = {"type": "system", "subtype": "informational",
              "content": "Opus 4.8's safeguards stopped the response above \u00b7 continuing once with that noted"}
    assert classify(notice) == (NOTICE, "reply stopped (Opus 4.8): continuing once with that noted", 0)
    move = {"type": "system", "subtype": "model_refusal_fallback", "retractedMessageUuids": ["a"]}
    assert classify(move) == (MOVE, "moved to the fallback model: None to None, category None, 1 reply row(s) removed", 1)
    dead = {"type": "system", "subtype": "model_refusal_no_fallback"}
    assert kind_of(dead) == DEAD
    assert kind_of({"type": "assistant", "message": {"stop_reason": "refusal"}}) == KEPT
    shown = {"type": "assistant", "isApiErrorMessage": True, "message": {"stop_reason": "refusal"}}
    assert kind_of(shown) is None
    quoted = {"type": "user", "message": {"content": "X's safeguards stopped the response above"}}
    assert kind_of(quoted) is None
    assert parse_time("2026-01-01T00:00:01.500Z") is not None
    assert parse_time("") is None
    part_one = {"type": "assistant", "message": {"id": "m1", "stop_reason": None}}
    part_two = {"type": "assistant", "message": {"id": "m1", "stop_reason": "tool_use"}}
    assert state(collect([])["events"]) == "no safeguard event found"
    assert state(collect([part_one, notice, {"type": "api-request"}])["events"]) == "no reply has followed the last stop"
    assert state(collect([notice, part_one, part_two])["events"]).startswith("the session went on: 1 replies")
    assert state(collect([notice, move])["events"]).startswith("moved to the fallback model")
    assert state(collect([move, part_two, notice, dead, shown])["events"]).startswith("no reply since the fallback model")
    assert state(collect([part_two, notice, dead, shown])["events"]).startswith("no reply since a refusal with no fallback")


def main(argv):
    selfcheck()
    retval = 0
    if len(argv) < 2:
        print((__doc__ or "").strip())
        retval = 2
    for path in argv[1:]:
        tally = {"unparsed": 0}
        try:
            found = collect(read_rows(path, tally))
        except OSError as error:
            print("%s\n  cannot read: %s" % (path, error.strerror))
            retval = 1
            continue
        report(path, found, tally["unparsed"])
        if not found["rows"]:
            retval = 1
    return retval


if __name__ == "__main__":
    sys.exit(main(sys.argv))

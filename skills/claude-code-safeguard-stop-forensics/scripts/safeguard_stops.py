#!/usr/bin/env python3
"""List the safeguard events in Claude Code transcripts, by metadata only.

For each event it prints the time, the seconds since the last API request, a
label, and how many replies came after it. When no reply has followed the last
stops, it also prints what was new in the request before the first of them (tool
names and sizes) and which prompt to rewind to (time and size). It prints no
prompt, reply, command, tool result or id field, so the session that runs it
does not load the content that was flagged.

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
# user rows that Claude Code writes itself, stored like typed prompts
NOT_TYPED = ("<command-", "<local-command-", "<task-notification", "<bash-", "[Request interrupted")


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
    """True for a model's reply: not stopped, and not a row Claude Code wrote itself."""
    retval = (row.get("type") == "assistant" and not row.get("isApiErrorMessage")
              and message_of(row).get("model") != "<synthetic>"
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


def blocks_of(row):
    """Return the content blocks of a row; text content becomes one text block."""
    content = message_of(row).get("content")
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    retval = [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
    return retval


def size_of(value):
    """Return the number of characters of text in a content value."""
    retval = 0
    if isinstance(value, str):
        retval = len(value)
    elif isinstance(value, list):
        retval = sum(size_of(item) for item in value)
    elif isinstance(value, dict):
        retval = size_of(value.get("text")) + size_of(value.get("content"))
    return retval


def typed_prompt(row):
    """True for a user row that starts a turn: no tool result, note or summary."""
    blocks = blocks_of(row)
    retval = (row.get("type") == "user" and not row.get("isMeta") and not row.get("isCompactSummary")
              and bool(blocks) and all(block.get("type") != "tool_result" for block in blocks)
              and not str(blocks[0].get("text") or "").startswith(NOT_TYPED))
    return retval


def inputs_of(row, tools):
    """Return (what, characters) for each input the row adds to the next request."""
    retval = []
    if row.get("type") == "system" and row.get("subtype") == "compact_boundary":
        retval.append(("compaction", 0))
    elif row.get("type") == "attachment":
        attachment = row.get("attachment")
        kind = attachment.get("type") if isinstance(attachment, dict) else None
        size = size_of(row.get("rendered"))
        if size:
            retval.append(("attachment %s" % kind, size))
    elif row.get("isCompactSummary"):
        retval.append(("compaction summary", size_of(blocks_of(row))))
    elif typed_prompt(row):
        retval.append(("prompt", size_of(blocks_of(row))))
    elif row.get("type") == "user":
        for block in blocks_of(row):
            if block.get("type") == "tool_result":
                name = tools.get(block.get("tool_use_id"), "unknown tool")
                retval.append(("%s result" % name, size_of(block.get("content"))))
    return retval


class OpenRun:
    """Follows the rows of the main conversation up to a run of stops with no reply since."""

    def __init__(self):
        self.tools = {}
        self.parents = {}
        self.prompts = {}
        self.leaf = None
        self.prompt = None
        self.fresh = []
        self.compacted = False
        self.model = None
        self.models = {}
        self.stop = None
        self.left = False

    def add(self, row, is_event):
        """Take in one row."""
        uuid = row.get("uuid")
        if row.get("isSidechain"):
            return
        if uuid:
            # a compaction row has no parent; its logical parent is the row before it
            self.parents[uuid] = row.get("parentUuid") or row.get("logicalParentUuid")
            self.leaf = uuid
        if is_event:
            self.left = False
            if self.stop is None:
                self.stop = {"prompt": self.prompt, "fresh": self.fresh, "compacted": self.compacted,
                             "model": self.model}
            return
        if ordinary_reply(row):
            self.stop = None
            self.fresh = []
            self.left = False
            self.model = message_of(row).get("model")
            self.models[uuid] = self.model
            for block in blocks_of(row):
                if block.get("type") == "tool_use":
                    self.tools[block.get("id")] = block.get("name")
            return
        if typed_prompt(row):
            if self.stop and self.stop["prompt"] and self.descends(uuid, self.stop["prompt"]["uuid"]) is False:
                # a rewind left the stopped turn behind, so its stop says nothing about this branch
                self.stop = None
                self.fresh = []
                self.left = True
                self.model = self.last_model(uuid)
            self.prompt = {"uuid": uuid, "when": parse_time(row.get("timestamp")), "size": size_of(blocks_of(row))}
            self.prompts[uuid] = self.prompt
            self.compacted = False
        found = inputs_of(row, self.tools)
        if any(what == "compaction" for what, _ in found):
            self.compacted = True
        if self.stop is None:
            self.fresh = self.fresh + found

    def descends(self, node, target):
        """True if target is node or before it by parent links, False if not, None if the links break off."""
        retval = None
        seen = set()
        while retval is None and node in self.parents and node not in seen:
            seen.add(node)
            if node == target:
                retval = True
            node = self.parents[node]
            if retval is None and node is None:
                retval = False
        return retval

    def last_model(self, node):
        """Return the model of the nearest reply before node on its branch, or None."""
        retval = None
        seen = set()
        while node and node not in seen and retval is None:
            seen.add(node)
            retval = self.models.get(node)
            node = self.parents.get(node)
        return retval

    def back(self):
        """Return how many prompts back the rewind point is in the live branch, or None."""
        retval = None
        target = self.stop["prompt"]["uuid"] if self.stop and self.stop["prompt"] else None
        count = 0
        seen = set()
        node = self.leaf
        while node and node not in seen and retval is None:
            seen.add(node)
            if node in self.prompts:
                count += 1
                if node == target:
                    retval = count
            node = self.parents.get(node)
        return retval


def collect(rows):
    """Return the safeguard events of parsed rows, each with the replies that came after it."""
    events = []
    versions = set()
    count = 0
    last_request = None
    replies = set()
    run = OpenRun()
    for row in rows:
        count += 1
        if isinstance(row.get("version"), str):
            versions.add(row["version"])
        when = parse_time(row.get("timestamp"))
        if row.get("type") == "api-request" and when:
            last_request = when
        found = classify(row)
        run.add(row, bool(found))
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
    retval = {"events": events, "rows": count, "versions": sorted(versions), "run": run}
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


def advice(run):
    """Return the lines on a run of stops with no reply since: what was new, and where to rewind."""
    retval = []
    if run.stop:
        fresh = ", ".join("%s (%d chars)" % item for item in run.stop["fresh"]) or "nothing in the file"
        retval.append("new before the first stop of this run (suspects, not a cause): %s" % fresh)
        prompt = run.stop["prompt"]
        if prompt:
            back = run.back()
            place = "%d back from the end" % back if back else "not on the current branch by parent links"
            when = prompt["when"].astimezone().strftime("%Y-%m-%d %H:%M:%S") if prompt["when"] else "unknown time"
            retval.append("rewind point: the prompt of %s local time, %d chars, %s" % (when, prompt["size"], place))
        else:
            retval.append("rewind point: none, no typed prompt before the first stop; start a new session")
        if run.stop["compacted"]:
            retval.append("note: a compaction lies between the rewind point and the stop; a rewind across one is untested")
        if run.stop["model"]:
            retval.append("last model that replied before this run: %s" % run.stop["model"])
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
        standing = state(found["events"])
        if found["run"].left:
            standing = "a rewind left the stopped turn behind; no reply and no stop has followed the new prompt yet"
        print("  state: %s" % standing)
        for line in advice(found["run"]):
            print("  %s" % line)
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
    ask = {"type": "user", "uuid": "p1", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": "secret"}}
    call = {"type": "assistant", "uuid": "a1", "parentUuid": "p1",
            "message": {"id": "m2", "model": "m", "content": [{"type": "tool_use", "id": "t1", "name": "Bash"}]}}
    result = {"type": "user", "uuid": "r1", "parentUuid": "a1",
              "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "secret"}]}}
    later = {"type": "user", "uuid": "p2", "parentUuid": "r1", "message": {"content": "ho"}}
    lines = advice(collect([ask, call, result, notice, later, dead])["run"])
    assert lines[0].endswith(": Bash result (6 chars)")
    assert "6 chars, 2 back from the end" in lines[1]
    assert "secret" not in " ".join(lines)
    assert advice(collect([ask, notice, call])["run"]) == []
    moved = dict(later, uuid="p3", parentUuid=None, message={"content": "other"})
    lines_moved = advice(collect([ask, call, result, notice, moved, dead])["run"])
    assert "5 chars, 1 back from the end" in lines_moved[1]
    assert not any("last model" in line for line in lines_moved)
    assert collect([ask, call, result, notice, moved])["run"].left
    filler = {"type": "assistant", "message": {"id": "m3", "model": "<synthetic>", "stop_reason": "stop_sequence"}}
    assert advice(collect([ask, call, result, notice, later, dead, filler])["run"]) == lines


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

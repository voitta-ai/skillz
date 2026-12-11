#!/usr/bin/env python3
"""Check that each quote in an item of an agent-drafted review appears in a source that the same item cites.

A quote gate that pools every source of a section passes a quote credited to the wrong source; this check does not.

Usage:
  python3 -I item_source_check.py ITEMS.md SOURCES.tsv               exit 1 if any quote misses
  python3 -I item_source_check.py --attribute TEXT.md SOURCES.tsv    list the sources holding each quote

ITEMS.md   Markdown. An item is a block that starts with "- " and runs to the next "- ", blank line or heading.
           Quotes are runs of 3 or more characters in straight double quotes.
SOURCES.tsv  One "<regex><TAB><path>" per line ("#" starts a comment). An item cites <path> when <regex> matches the
           item's text, so map each way the items name a source (its URL, "the README", "issue #5") to a local
           plain-text dump of it. In --attribute mode the regex column is only a label, such as a work id.
"""
import re
import sys
import unicodedata

QUOTE_MARKS = dict.fromkeys(map(ord, "‘’‚‛′“”„‟″«»\"'`"), None)
DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")


def norm(s):
    s = unicodedata.normalize("NFKC", s).lower().translate(DASHES).translate(QUOTE_MARKS)
    s = re.sub(r"[*_`~|]+", " ", s)  # markdown emphasis and table bars differ between a dump and its rendering
    s = re.sub(r"\s+", " ", s)
    retval = re.sub(r" ([.,;:)])", r"\1", s).strip()
    return retval


def blocks(text):
    out, cur = [], None
    for line in text.splitlines():
        if line.startswith("- ") or not line.strip() or line.startswith("#"):
            if cur:
                out.append(" ".join(cur))
            cur = [line] if line.startswith("- ") else None
        elif cur is not None:
            cur.append(line.strip())
    if cur:
        out.append(" ".join(cur))
    retval = out
    return retval


def load_sources(path):
    rows = []
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if line.strip() and not line.startswith("#"):
            pat, src = line.split("\t", 1)
            rows.append((pat, src, norm(open(src, encoding="utf-8", errors="replace").read())))
    retval = rows
    return retval


def quotes(text):
    retval = [q for q in re.findall(r"\"([^\"]{3,})\"", text) if norm(q).rstrip(".,;: ")]
    return retval


def check(items_path, rows):
    items = blocks(open(items_path, encoding="utf-8").read())
    n, misses = 0, 0
    for item in items:
        cited = [(src, t) for pat, src, t in rows if re.search(pat, item)]
        for q in quotes(item):
            n += 1
            qn = norm(q).rstrip(".,;: ")
            if not any(qn in t for _, t in cited):
                misses += 1
                found = [src for _, src, t in rows if qn in t]
                print(f"MISS [{item[2:62]}] \"{q[:70]}\" | cited: {[s for s, _ in cited]} | found in: {found[:3]}")
    print(f"{len(items)} items, {n} quotes, {misses} not in a source the same item cites")
    retval = 1 if misses else 0
    return retval


def attribute(text_path, rows):
    paragraphs = [" ".join(p.split()) for p in re.split(r"\n\s*\n", open(text_path, encoding="utf-8").read())]
    for para in paragraphs:
        for m in re.finditer(r"\"([^\"]{3,})\"", para):
            qn = norm(m.group(1)).rstrip(".,;: ")
            if qn:
                labels = sorted({pat for pat, _, t in rows if qn in t})
                print(f"{','.join(labels) or 'NONE'} | ...{para[max(0, m.start() - 80):m.start()]} >> {m.group(1)[:60]}")
    retval = 0
    return retval


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 3 and args[0] == "--attribute":
        code = attribute(args[1], load_sources(args[2]))
    elif len(args) == 2:
        code = check(args[0], load_sources(args[1]))
    else:
        sys.exit(__doc__)
    sys.exit(code)

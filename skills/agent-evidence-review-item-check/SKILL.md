---
name: agent-evidence-review-item-check
description: |
  Check an evidence or literature review that agents drafted from fetched pages before
  publishing it or building a synthesis on it. Use when: (1) agents read the sources
  through a fetch tool that returns summaries and short quotes, (2) a verbatim-quote check
  passed and you are about to call the write-up checked, (3) quotes are checked against a
  section's pooled sources, so one credited to the wrong post or paper still passes,
  (4) a synthesis quotes works by name. Covers a per-item cited-source check script, an
  independent item-level verifier, whole-item corrections marked as the editor's, one
  rule per claim, and keyword scans that include verbs and non-Latin text.
author: Claude Code
version: 1.0.0
date: 2026-12-11
source: https://github.com/voitta-ai/skillz
source_file: skills/agent-evidence-review-item-check/SKILL.md
---

# Agent evidence review: item-level check

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/agent-evidence-review-item-check/SKILL.md`).

## Problem

An agent that reads sources through a fetch tool sees excerpts. It can quote every
sentence verbatim and still attach the quote to the wrong claim: the wrong actor, the
wrong cause, the wrong experiment, the wrong table. A quote check proves that the words
are in the source. It does not prove that they mean what the write-up says. In one review,
all 30 evidence items an agent drafted passed a verbatim-quote check, and an item-level
check against the full texts found problems in 21 of them.

## Context / Trigger Conditions

- Sub-agents drafted the review, and the drafting agent never held the full text. In the
  case above, its fetch tool returned summaries and quotes of at most about 125 characters.
- The quote gate pools all sources of a section or of a synthesis, so a quote found
  anywhere passes.
- The conclusions hinge on single words or scopes, such as whether a model "understands",
  or whether a control was off in all sessions or in most.

## Solution

1. Keep the verbatim-quote gate: it is necessary, not sufficient. Normalise case,
   whitespace, quote marks, dashes and markdown emphasis. Keep the letters of every
   script: a normaliser that keeps only `[a-z0-9]` reduces a Russian quote to its digits
   and punctuation, and then reports a match it could not test. Allow-list only rendering
   artefacts, each with its reason.
2. Run the per-item cited-source check, `python3 -I scripts/item_source_check.py
   ITEMS.md SOURCES.tsv`. Every quote in an item must appear in a source that the same item cites.
   SOURCES.tsv maps each way the items name a source (its URL, "the README", "issue #5")
   to a local plain-text dump of it.
3. For synthesis text that names works ("W7 says ..."), run the script with
   `--attribute` and compare each quote's holders with the work its sentence names.
4. Give the items to an independent verifier together with the full texts, not excerpts.
   Ask for one verdict per item: OK, or the kind of problem. The kinds are: who or what
   acted; the stated cause; which experiment or run; which table or figure; scope (all
   or some sessions, one run or several); duplicate; cannot be checked. The verifier is a
   model too, so confirm each finding against the full text before rewriting, and confirm
   its proposed correction as well: in one check, 2 of 25 findings were right but came
   with a correction that would itself have been wrong.
   Give each verifier a numbered item file (the verdict lines, and each synthesis
   sentence or table cell about its works), and require one entry per number, so the
   result is countable: "31 of 31 items checked: k OK, m PROBLEM". Have it write the
   full report to a file and reply with only the count line and the path: a long
   result returned in an agent's completion message can arrive truncated. Parse the
   counts from the report files when you build, and assert them against the published
   text; never copy them from completion messages. Stop the verifiers before you
   publish: one rewrote its report nine minutes after it said it was done, and a hand
   count taken from its message was off by one. Give it the
   rules to judge by (each review's own stated rule), and have it list separately any
   place where the rule is applied differently across works; you decide those.
5. Correct whole items, not phrases. A patched phrase leaves the wrong frame around the
   right words. Anchor each replacement on the item's unique headline prefix, and assert
   that the anchor occurs exactly once. Keep the agent's output frozen, and apply the
   corrections from an old/new edit list at assembly time, so that every change can be
   reviewed. Mark each corrected item, and add one section note with the count, such as
   "problems in 21 of 30 items, although the quotes were verbatim".
6. When the verifiers show one claim judged by different tests in different reviews,
   set one rule per claim, write it into the method, and apply it to every work. That
   includes the works graded neutral, not only the ones whose verdicts drew the finding:
   a rule re-tested only on the cells it would keep can still leave a neutral cell wrong.
   Report verdicts changed by the new rule apart from verdicts changed because of
   errors. In one review, five verdicts changed: two from errors, three from a rule.
7. Rerun keyword scans with verbs as well as nouns, on every work, including those
   reviewed last. A scan for "intelligence" missed "does neither think nor understand"
   in one paper and "allows one to understand a different language" in another, and each
   passage changed a verdict.
8. When several evidence sections feed one synthesis, count events, not reports: one
   incident described in two sections is one data point.
9. In the method section, say plainly which parts had an item-level check and which had
   only the quote check.

## Verification

- `item_source_check.py` exits 0 on the items, and its count line shows the number of
  quotes you expect: it exits 1 when it finds no quote at all. Change one quoted word in a
  copy and confirm that it exits 1.
- In the `--attribute` output, each quote is held by the work its sentence names, or the
  mismatch is explained in the text.
- Each verifier finding is either corrected and marked, or rejected with the full-text
  passage that refutes it.
- Every count in the published text equals the count parsed from the verifier report
  files at build time, and the verifiers were stopped before that build.

## Example

The 21 problem items included the following:

- "39 failed runs" were a throttled upstream feed, not failing agents.
- "Off for nine days" was off in most sessions over nine days; the post says "off more
  often than on".
- A count of flagged actions came from a different control than the one the item named.
- Eight refusals were in one session, not across all sessions.
- An item cited a source that could not be re-read; its quotes were found in two other
  posts, and it was re-sourced to them.

The per-item check also caught a quote that matched only after markdown bold markers
were stripped. That is why the normaliser drops emphasis characters.

## Notes

- If a fetch is refused, do not route around the refusal. Re-source the item, or mark it
  as not checkable.
- An LLM verifier and an LLM judge are the same kind of tool. Say whether either was ever
  checked against people.

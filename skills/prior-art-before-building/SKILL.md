---
name: prior-art-before-building
description: |
  Search for existing implementations before building a technical wheel, and
  record what was found and what was done with each. Use when: (1) starting
  implementation of a protocol client, transport adapter, parser, crypto or
  auth flow, or format converter, (2) writing a task, issue or plan for such
  work, (3) opening a PR that adds one. Technical components only: opinionated
  product behaviour (an agent's policies, voice, gating) is built in-house by
  design and is exempt.
author: Claude Code
version: 1.0.0
date: 2026-12-09
source: https://github.com/voitta-ai/skillz
source_file: skills/prior-art-before-building/SKILL.md
---

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/prior-art-before-building/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

# Prior art before building

## Rule

Before building a technical wheel, search for existing implementations and
record what turned up and what was done with each. This applies to all work,
not only new projects. The search is cheap; finding the prior art after the
wheel is built is not.

**In scope** - components whose correct behaviour is defined outside your
project:

- protocol clients and transport adapters
- parsers and format converters
- crypto and auth flows

**Exempt** - opinionated product behaviour: an agent's policies, voice, gating
rules. Those are yours by design, and no outside implementation is the right
answer.

## When

- Before writing the first line of the component.
- When writing the task, issue or plan for it: the search belongs in the task,
  not after the PR.

## Where to look

- Libraries for the protocol or format, in the project's language and any other.
- Other projects' adapters for the same protocol, especially projects of the
  same kind as yours (another agent, another bot, another client).
- Forks of those: fixes for edge cases often live in a fork and never reach
  upstream.

## What to record

One line per candidate: what it is, its license, and the verdict.

| Verdict | Meaning |
|---|---|
| used | it is a dependency now |
| diffed against | its behaviour or edge cases were compared with ours; no code taken |
| copied from | code was taken; see below |
| rejected | not used, with the reason (license, abandoned, wrong shape, too large) |

Before copying code, check the license that covers the exact file at the exact
revision (a fork can differ from upstream) and that it is compatible with the
destination project. Keep its notice. If either is unclear, do not copy: diff
against it instead.

"Searched, found nothing" is a valid record; say what was searched.

Put it in the task or issue text when the work is planned, or in the PR
description when it is not.

## Example

A transport adapter for a chat protocol was mostly built before two MIT-licensed
adapters for the same protocol turned up in other agent projects. Neither would
have replaced it: both were shaped around their host project. But one handled
device verification and attachment edge cases the new adapter had not reached
yet, and was worth diffing against. A search at the start would have cost
minutes and put those cases in the plan instead of in a later fix.

Record from that case:

```
Prior art
- adapter A (MIT): diffed against - verification and attachment handling
- adapter B (MIT): rejected - tied to its host's event model
```

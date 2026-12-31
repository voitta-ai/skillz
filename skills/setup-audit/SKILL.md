---
name: setup-audit
description: |
  Audit a Claude Code (and Codex) setup: skills, base prompt, hooks, plugins,
  MCP servers, leftover processes and idle repositories. Measures first, then
  puts each removal to the user as a question. Use when: (1) the user asks for
  a setup audit, a cleanup or a "what can we delete" pass, (2) a new model
  generation may have made skills or prompt rules unnecessary, (3) sessions
  start slowly, the machine swaps, or MCP servers fail to start, (4) the last
  audit is a few months old. Ships scripts for a with/without test of skills,
  usage counts from transcripts, tokens per request, and orphaned processes.
author: Claude Code
version: 1.0.0
date: 2026-12-29
source: https://github.com/voitta-ai/skillz
source_file: skills/setup-audit/SKILL.md
---

# Setup audit

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/setup-audit/SKILL.md`).
> Updates go through the repo's worktree + PR workflow.

## Task

Find what in this setup no longer earns its place, and help the user remove it.
The parts below are the fixed core. They are a floor, not the whole audit: also
look for what is new since the last one.

## Guardrails

- Measuring is read-only. Before the user answers, remove, disable, stop,
  archive or merge nothing. One exception needs a question first: the full
  setup in `footprint.py` is a real session, so its hooks fire and its MCP
  servers start. Read the hooks before running it. If one writes or sends
  anything, ask the user, or run only the other three setups.
- One decision per question, with the numbers in the question and the
  recommendation first. If a choice covers several items, let the user pick
  among them. An item the user did not pick stays.
- Back up before changing. Move skills, agents and commands to a dated backup
  folder instead of deleting them. MCP configs hold credentials: keep their
  backup at mode 600 and never print it.
- Reports contain repository names, server names and habits. Keep them out of
  public repositories. Write a separate version if one is to be published.
- Say what a number covers. "Never used" means in the transcripts that still
  exist, on this machine.
- The skill test costs money or subscription usage. Give an estimate and set
  `--cap` before a full run. As a guide, 210 skills plus retests came to about
  $40 at list prices.

## Start from the last audit

Look for the previous report (memory, then the project's `.claude/` folder; ask
if there is none). Check three things first: did its removals stick, did its
open decisions get made, and did a problem it fixed come back. A problem that
returns needs a fix at its cause, not another cleanup.

## Core

`S` is `${CLAUDE_SKILL_DIR}/scripts`.

| Part | How | What to look for |
|---|---|---|
| Usage | `$S/usage.py [--since DATE]` | Servers, skills, agents and commands with no calls in the period |
| Request size | `$S/footprint.py` | What skills and MCP add over `--safe-mode`; servers that fail to start |
| Skills: still needed? | `$S/skill_ab_test.py` | See below |
| Skills: duplicates | the `personal-skills-shadow-bundle-audit` skill | Personal copies hiding newer plugin versions |
| Base prompt | read CLAUDE.md, AGENTS.md, memory, hooks and plugin instructions together | Rules that contradict each other, describe removed tools, break their own rule, or restate a default |
| Hooks | settings files, then usage counts | Firings compared with the times the hook changed anything |
| Processes | `$S/orphans.py` | Servers and brokers that outlived their session |
| Repositories | `gh repo list <org> --no-archived --limit 1000 --json name,pushedAt,isFork,description` | No push in 90 days; then who wrote it, open issues and PRs, and whether anything here runs from it |

### Is a skill still needed?

1. Run `skill_ab_test.py --out DIR --cap USD PATHS`. Take the paths from the
   catalog, not from one plugin: skills that ship only as their own plugin are
   easy to miss. Afterwards, compare the tested names with the full list.
2. Run it with `--strict` on every skill that scored full without itself, then
   once more on the candidates that are left, with a new `--out` folder so that
   it writes new questions. Do not skip this: one full score means little. In
   the first audit 67 of 210 skills passed round one and 29 passed round two.
   Of the eight chosen for removal, three passed round three.
3. Read what the model missed. A missed warning about a wrong conclusion or a
   destructive step is a reason to keep the skill, whatever the score.
4. Propose retiring a skill only if it scored full in all three rounds with
   nothing leaked, and it ships no script, no other skill refers to it, it has
   no open PR, and it is not in regular use.

If the user maintains a skill catalog, test its open PRs too. For a new skill,
use its file at the PR's head; for an update, use only the added lines, saved as
a `SKILL.md`. Then recommend merge, amend or close for each PR.

Check description lengths as well. Claude Code cuts `description` plus
`when_to_use` at 1,536 characters, so triggers after that point are never seen.

The test shows that the model knows the answer when asked. It does not show
that it would think of it unprompted in the middle of long work. Say so in the
report. A skill of kind `local` that scores low is doing its job.

The test does not show that a skill is true. It checks answers against the
skill's own text, so a wrong skill can score full marks with itself. Before
recommending that a skill or PR be kept or merged, check its main claim against
the vendor's documentation or a live run.

### Is a tool still needed?

- Zero calls can mean broken rather than unwanted. Find out why a server fails
  before proposing removal: it may never have been built, or an unpinned
  dependency may have moved.
- Look for earlier evaluations in notes and benchmarks before giving a verdict.
- A tool list that is deferred costs few tokens, but every session still starts
  its own copy of each local server. Count memory and processes too.
- Check every client's config. Codex keeps its own list.
- Open sessions keep their servers until they restart.

### Stopping leftovers

An orphan is a candidate, not a verdict. Read the state its owner keeps, check
for active jobs again immediately before stopping each one, and use its own
shutdown command if it has one. Afterwards, check that its children are gone.

## Open-ended pass

Spend part of every audit outside the table. Ask:

- What was added since the last audit, and did it get used?
- What did the user correct, repeat or complain about in recent sessions?
- Which guards interrupt work without preventing anything?
- What do Claude Code or Codex now do themselves that we built?
- What would you not install today?

When a finding here turns up in two audits, move it into the core table.

## Done when

- Every part of the core has a result, or a stated reason why it was skipped.
- Every proposal was put to the user, and approved changes are made and checked
  in a new session.
- The report records: numbers with their limits, what was changed, where the
  backups are, what the user decided to keep and why, and what is still open.
- The next audit can find the report.

## Verification

Run `footprint.py` and `orphans.py` again and compare them with the first run.
Start a new session and confirm that the kept servers connect. Count orphans
again a day later: if they are back, the cause is still there.

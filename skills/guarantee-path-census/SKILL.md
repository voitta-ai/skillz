---
name: guarantee-path-census
description: |
  Review (or finish) a change whose deliverable is a RULE rather than a
  feature - "this source must never carry an AI-written draft", "this
  tenant's data must not leave the region", "this action requires approval"
  - by enumerating every path from input to the guarded output instead of
  checking the decision point. Use when: (1) a PR adds an invariant whose
  cost of failure is external (someone else's terms of use, a licence, a
  privacy boundary, a regulator), (2) a review keeps returning findings
  that are "the same rule, somewhere else" rather than new defects, (3) the
  rule is enforced where the decision is MADE but the decision is then
  CARRIED - stored on a record, merged into a payload, read by a daemon,
  acted on by a click minutes or days later, (4) you are about to say a
  guarantee is done because the streaming path honours it, (5) the rule is
  about delivery - "nothing is lost silently", "everyone is told" - and the
  code retries, then gives up, (6) the check goes by a name or label and the
  guarded read or send by a stored id. Supplies the
  five paths that recur, the seven construction rules that came out of
  fixing them (decide on identity not on a threshold; the restrictive
  decision wins; carry the decision where nothing else writes; require a
  grant, never the absence of a refusal; re-read policy rather than cache
  it; a second reader of a config must mirror the first reader's parser;
  check and act by the same key), and how to judge which findings in this
  family are real.
author: Claude Code
version: 1.2.0
date: 2026-12-26
source: https://github.com/voitta-ai/skillz
source_file: skills/guarantee-path-census/SKILL.md
---

# Guarantee path census

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/guarantee-path-census/SKILL.md`). Updates go through the repo's
> worktree + PR workflow.

## Problem

A feature is done when its happy path works. A guarantee is done when no path
escapes it. Review habits are built for the first kind of change, so a
guarantee gets read the way a feature does: find the decision, check it is
correct, approve. The decision is almost always correct. What ships is every
other route to the same output.

Measured on one PR (voitta-ai/agents#165, closing #161). The deliverable was a
single rule: a lead from a source whose terms require that posts be the
member's own may not carry an AI-written draft. Seven rounds of adversarial
review produced **eight** defects, and **not one was the rule being wrong**:

| # | Where the rule failed | Shape |
|---|---|---|
| 1 | the decision consulted the route's score test, so a `min_score` threshold bypassed it | decided on the wrong attribute |
| 2 | the "nothing arrived from this source" diagnostic counted per route, so one valid name masked a typo beside it | the diagnostic lied by omission |
| 3 | a deferred action re-ran the generator from a stored record, with no routing to consult | deferred path |
| 4 | that record was a payload the step executor merges each step's result into, so a neighbouring step could overwrite the flag | carried in a writable channel |
| 5 | the check rejected an explicit refusal instead of requiring a grant, so a record written before the field existed read as permission | absence treated as consent |
| 6 | a grant recorded when the record was created outlived a veto added afterwards | staleness |
| 7 | the policy reader understood one of the two config forms the builder accepts | two readers, one config |
| 8 | the long-running listener loaded config once and served startup policy for days | cross-process |

Rounds 3-8 are one class: enforced where the decision is *made*, absent
everywhere the decision is *carried*. Each fix was local - a few lines - and
each was invisible from the diff, because the escaping path lives in a file the
change does not touch.

## Context / Trigger conditions

Run the census when any of these hold:

- The change's deliverable is phrased as a rule: *must never*, *only if*, *not
  for this one*, *requires approval first*.
- The cost of a miss is **external**: another party's terms of use, a licence,
  a privacy or tenancy boundary, a regulator. Internal preferences do not earn
  this much review; a rule that exists because someone else can act on a breach
  does.
- A review has already produced two or more findings that are the same rule in
  a different place. That is the signal that you are reviewing a guarantee and
  grading it as a feature.
- The code decides once and then **carries** the decision: a flag on a stored
  record, a key in a dict other code merges into, a value cached on a
  long-lived object.
- The enforcement and the policy are read by **two different readers** (a
  builder and a checker, a sweep and a daemon).

## Solution

### 1. List the paths, then check each one

Five recur. Name them explicitly; a path you cannot name is a path nobody
checked:

1. **Immediate / streaming** - the signal is handled as it arrives. This is the
   one everybody checks.
2. **Batch / flush** - the same output assembled at the end of a run, often by
   different code with different formatting (a digest, a summary message).
3. **Deferred** - a click, a queue, a retry, a stored record acted on later. The
   deciding process has exited; whatever it knew is gone unless it was written
   down. **This is where guarantees go to die**, because the deferred code is
   usually a separate plugin that cannot see the configuration that set the rule.
4. **Cross-process** - a daemon, listener or watcher that loaded configuration
   once. Its policy is the policy at startup, which in practice means days old.
5. **Staleness** - the stored record is older than the rule. The rule was added
   *because* someone just learned something; every record written before that
   moment carries the old answer.

For each path, ask the two questions that actually find the hole: *what reads
the decision here, and could it have been written by something other than the
decider?*

### 2. Seven construction rules

Six came out of fixing the eight above, the seventh out of a later change. They
are what to build, and what to check for in review:

- **Decide on identity, not on a threshold.** Defect 1: the veto asked a
  function that tested score *and* source, so a restricted source's item scoring
  below the restricted route's threshold fell through to an unrestricted route
  and was generated. Routing thresholds decide *where* something goes; identity
  decides *whether the rule applies*. Tying them lets a tuning knob defeat a
  compliance rule, with a config that reads as though the rule is in force.
- **The restrictive decision wins, order-independently.** If several rules match
  and any forbids, it is forbidden - even when only the first one acts. A rule
  that depends on the order entries happen to be listed in is not a rule.
- **Carry the decision where nothing else writes.** Defect 4: the flag sat in a
  payload that the step executor merged each step's result into, so a
  configurable step returning the same key lifted the ban with no code change at
  all. Move it to a channel the merge cannot reach (a separate context argument,
  a read-only field) and leave a copy in the payload as the inspectable record.
- **Require a grant, never the absence of a refusal.** Defect 5: `if flag is
  False: refuse` treats "no flag" as permission, and "no flag" is exactly what
  every record written before the field existed looks like. Require `is True`,
  and write the field on **every** record from then on so that absent means
  precisely "older than this rule".
- **Re-read policy; do not cache it.** Defect 8: one small file read per guarded
  action, against a model call or a network post, is free. Fall back to the
  cached value only when the file has become unreadable.
- **A second reader of the same config must mirror the first reader's parser,
  including its precedence.** Defect 7: the builder accepted two config shapes
  (a list of routes, or - failing that - the object itself as a single route);
  the policy reader understood only the first, so the rule written in the second
  shape was honoured by the sweep and invisible to the checker. Write the second
  reader against the first reader's code, not against the documentation, and
  copy its precedence rules.
- **Check and act by the same key, resolved at the same moment.** Measured on
  voitta-ai/shmobster#699. What is said in one chat group may be shown in another
  conversation only while that group is private. The privacy check went by the
  group's label in a config file; the read went by the group's id, remembered from
  an earlier message. The operator gives the label to another group, and the check
  asks about the new group while the read returns the old group's words, although
  the old group may be public by then. Each half was correct. The same hole came
  back three times after the first fix:
  - The first form: the remembered id outlived the label's move. A fingerprint of
    who is in the group was stored with the id, to notice the move.
  - **Twins:** two groups with the same people have the same fingerprint.
  - **An event older than the move:** a message that had waited in a queue was
    handled after it, and brought the old id back together with the new
    fingerprint.
  - **A replayed answer:** a send whose answer was lost was repeated under the same
    idempotency key, and the API gave back the answer from before the move.

  What closes it, best first: the check returns the id that the read then uses; or
  the id comes only from an operation that resolved the name at that moment (a new
  send does; a received event does not, nor does the stored answer to a repeated
  key), and one id stands under one name only. An unknown fingerprint matches
  nothing: two failed reads are equal. If a case stays open, name it in the code.
  And if the remembered id needs a third fix, stop patching it: ask for the first
  way, even when that means one field more from another service.

### 3. Then re-review the fix itself

Each fix adds a path. After fixing the deferred path, the deferred path's
*inputs* become a surface - that is how defects 4, 5, 6 and 8 arrived, each one
created or exposed by the previous round's fix. Expect the round count to
exceed your estimate, and stop only on a round that finds nothing new.

### 4. For a delivery guarantee, list the exits

"Nothing is lost silently" is not broken by a path around the rule. It is broken
where the code stops trying. Ask of each exit: *what does the person see after
this one, and does that message depend on the thing that just failed?*

Measured on voitta-ai/shmobster#689. The deliverable: an approval request that
is open when the process restarts gets a fresh card, or a line that says it is
lost. Three rounds of adversarial review led to two changes, and to none of the
three leaks below. All three were at an exit:

| Exit | What leaked |
|---|---|
| **Gave up** after 15 minutes of failed posts | the request was withdrawn, and "it was withdrawn" was posted once, into the same outage. After the recovery: nothing |
| **Rejected** outright, no retry | the new card was the old one plus one line, which took it over the size limit. The notice named the new id, which nobody had seen, and not what was lost |
| **Could not find out**, taken for a "no" | the check whether the group is private could not be read, so the post was withheld. A withheld card was dropped without a word, as if the group were known to be open |

What to build:

- **The notice gets a queue of its own**, saved like the thing it is about, and
  retried for much longer (hours, not minutes). The final give-up is a log line.
- **Say what was lost in terms the reader has seen**: the old id, and the content.
- **Walk the rejected exit and the failed exit separately.** A copy with one more
  line in it can be rejected where the original was not.
- **"Could not find out" is an answer of its own.** Keep the item and try again.
  Drop it only on a known "no". If the caller has to ask the check a second time
  for the reason, "fine now" also means keep: that answer is about another moment.
- **Check expiry before each retry**, not only once at the start.

## Verification

- For every path you named, write the check that **fails before the fix and
  passes after**, and put the path in its name (`..._on_the_approval_path`). A
  census you cannot point at in the checks is a census you did from memory.
- Verify the negative too: an unrestricted source still produces output, at the
  same score, on the same paths. Four of the eight fixes could have been
  "correctly" implemented by denying everything.
- **Trace any recovery your error messages prescribe.** A refusal here told the
  operator to re-run the job - impossible, because the item was marked seen when
  the record was stored, so the re-run skipped it. A wrong instruction costs more
  than no instruction: the operator spends the round trip before disbelieving it,
  and trusts the next message less.

- Where a check and a read go by different keys, move the name from one target to
  the other, change nothing else, and ask for the old content. Do it four times:
  with nothing new since the move, with the same people in both, with a message
  queued before the move and handled after it, and with a request repeated under its
  idempotency key across the move.
- For a delivery guarantee, count what the person has received **after the
  recovery**, not what was sent during the outage. Then read the log to see that
  the run took the exit you meant: one scenario here passed on the broken code
  because other traffic had used up the simulated failures.

## Example

The round that paid for all of them, in full:

> A config step returning `{"draft_allowed": true}` runs before the drafting
> step. The executor does `merged.update(result)` after every step. The drafting
> step read its authorization from `merged`. So a breach of a third party's terms
> was reachable **through configuration alone**, with no change to the code that
> implements the rule, and nothing in the diff that implements the rule would
> ever show it.

The fix was to read the decision once, before the step loop, and pass it in the
context that step results cannot reach - about six lines. Finding it took an
adversarial reviewer with the whole file tree; grading the decision point would
never have reached it.

## Notes

- **Judge the findings; this family produces confident false positives too.**
  Three of eleven findings across those rounds were rejected with reasons:
  - a step that *replaces* the guarded item and has the replacement generated
    under the original's grant - rejected because that step is
    operator-authored code running with the agent's own authority, so its author
    is the same principal who set the rule, and because the merge it exploits is
    the feature (a step that enriches an item is the reason the sequence
    exists);
  - a diagnostic reporting a legitimately quiet source as possibly mistyped -
    rejected because the message already named both possibilities, and the
    proposed fix inverted a layering contract to sharpen a warning;
  - a diagnostic skipped when the run already failed - rejected because a failed
    run has a louder problem than a misspelled config key.
  The tell for a reject is the same as always: the remedy is disproportionate to
  the defect, or the "attacker" is the principal who owns the policy.
- **Do not let the census become a refactor.** Every one of the eight fixes was
  local. A finding in this family whose remedy is a typed-result refactor or a
  threaded sealed type is usually naming a real path and prescribing far too
  much; fix the path.
- **The census is cheaper before the review than after.** Listing five paths
  costs minutes. Six review rounds, each with a fix, a push and a CI run, cost
  hours - and every round was a path that could have been on the list.

## References

- voitta-ai/agents#165 and #161 - the PR and issue the eight defects came from.
- voitta-ai/shmobster#689 and #589 - the PR and issue behind the list of exits.
- voitta-ai/shmobster#699 and #636 - the PR and issue behind the rule on keys. The
  first form, the twins and the replayed answer were review findings, the older event
  was found while fixing them; each was reproduced before its fix.
- `codex-adversarial-pr-review` - the reviewer that found them, and its own
  guidance on judging findings before posting them.
- `a-guarantee-in-a-pr-body-is-not-a-guard` (memory, same family) - the prior
  question: whether the guarantee is enforced in shipped code *at all*, as
  opposed to in a one-time script. This skill is the next question: it is
  enforced, on how many of the paths?

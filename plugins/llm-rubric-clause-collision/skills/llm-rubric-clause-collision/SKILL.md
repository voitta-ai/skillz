---
name: llm-rubric-clause-collision
description: |
  Fix an LLM scoring rubric that keeps scoring a whole class of input far below
  a numeric gate even though the prompt already names the right keywords. Use
  when: (1) a scorer with a pass threshold misses items a human calls an obvious
  match, (2) you are about to "just add" a strong-fit or high-score clause to a
  rubric prompt, (3) adding that clause changed the score barely or not at all,
  (4) a rubric contains both a positive rule and a general negative rule that
  describe the same item, (5) you need to show a prompt change is safe before
  deploying it behind a gate. Covers finding the colliding rule, narrowing it
  with an explicit carve-out, and the whole-window A/B that proves the negatives
  did not flatten.
author: Claude Code
version: 1.0.1
date: 2026-12-08
source: https://github.com/voitta-ai/skillz
source_file: skills/llm-rubric-clause-collision/SKILL.md
---

# LLM Rubric Clause Collision

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/llm-rubric-clause-collision/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

## Problem

A rubric prompt scores items 0-100 and a destination gates on `min_score`. A
class of input that a human immediately calls a strong match scores far below
the gate, so it is never surfaced. Reading the prompt, the relevant keywords are
*already there* - the rubric names the technologies, the role, the domain. The
obvious fix is to add a clause saying "score high for this", and the obvious fix
barely moves the number.

The cause is a collision. The rubric also contains a broad negative or
mid-tier rule whose wording covers the same item from another angle: it
describes the item's *shape* (short, hourly, hands-on, support-framed, narrow,
one-off) while the positive clause describes its *subject*. Both rules apply.
Nothing in the prompt says which wins, so the model is free to choose, and a
specific-sounding negative tends to beat a generic positive.

## Context / Trigger conditions

- A scored pipeline where items below a threshold are silently dropped, so the
  miss shows up as absence, not as a wrong answer. Someone finds the item by
  hand.
- The prompt already contains the matching vocabulary. This is the tell: a
  genuine vocabulary gap produces a low score *and* a reason that names nothing
  relevant, whereas a collision produces a low score with a reason that cites
  the negative rule.
- A rubric that grew by appending. Each clause was added for a real case and
  never re-read against its neighbours.
- Scores that cluster bimodally with nothing between, so the gate looks
  well-placed while a whole category sits in the wrong mode.

## Solution

1. **Get the failing item's score and its stated reason** from the production
   log, not from a re-run. The reason names the rule that won. If the rubric
   does not emit reasons, add that before anything else: without it you are
   guessing which clause fired.

2. **Find the colliding rule by shape, not by keyword.** Search the prompt for
   rules that discount or mid-tier an item by its form - duration, seniority,
   hourly-ness, narrowness, "implementation only", "support rather than X". One
   of them describes your item.

3. **Make both edits. Either alone fails.**
   - Add the positive clause, and state explicitly that the shape does not
     lower it: "being hourly, short, hands-on, or framed as support does not
     lower it, because those tools are the subject of the work."
   - **Narrow the colliding rule** so it cannot reach the new class, and say so
     outright: "score medium when the stack fits but the role is a narrow
     implementation contract *in some other technology*; that medium rule does
     not apply to the work just described."

   The second edit is the one that is skipped and the one that matters. A prompt
   that asserts both "high for hands-on work in these tools" and "medium for a
   narrow hands-on contract" has not been fixed; it has been made ambiguous,
   and the old answer survives.

4. **A/B over the entire live window, not the failing item.** Pull every item
   the source saw in a recent window and score them all under both prompts.
   Scoring only the miss tells you the new clause fires; it cannot tell you what
   the clause cost everything else.

5. **Read the result as two margins against the gate**, not as a list of
   deltas:
   - the *floor* of the items that should pass, and
   - the *ceiling* of the items that should fail.

   Both must sit clear of the gate. A change that lifts the target to just over
   the threshold while dragging a negative up to just under it has moved the
   problem, not solved it.

6. **Check the previously-passing items kept their ordering.** A new strong-fit
   clause can crowd the original top category, which shows up as a rank change
   rather than a gate failure and is easy to miss when scanning for pass/fail.

7. **Run several passes per item.** A rubric scorer's run-to-run spread on
   identical input at temperature 0 can be large enough to swallow the entire
   effect you are measuring. One pass per candidate proves nothing; use the
   measured spread as the error bar on every number in the table.

## Verification

Reproduce the baseline first: score the window under the **unchanged** prompt
and check those numbers against the production log for the items already scored
there. If the baseline does not reproduce, the harness differs from production
(different model rung, different item truncation, missing date injection) and no
comparison from it means anything.

Then deploy and wait for one real run. A gate-crossing score from the live
pipeline is the only proof that matters - the harness can differ from production
in ways you did not think to check.

## Example

A rubric scoring job postings for a senior engineering profile,
gate at 60. A posting for hands-on support work in exactly the tools the profile
names scored **22**. The reason cited the rubric's own "narrow implementation
contract" mid-tier rule.

The rubric already named every tool in the posting. Adding a strong-fit clause
for support and rescue work in those tools, *and* narrowing the mid-tier rule to
contracts in other technologies with an explicit carve-out, moved it to **95**.

Nine items in the live window. Three passes each under the new prompt; the
baseline was run once, which is itself a flaw in the measurement and is taken up
below.

| Item | Before | After |
|---|---|---|
| the missed posting | 28 (prod 22) | 95 |
| its regional twin | 22 | 95 |
| audit work, leadership-framed | 78 | 93-94 |
| audit work, implementation-framed | 68 | 88 |
| the original strong-fit category | 95 | 93-94 |
| adjacent domain, wrong specialism | 28 | 25 |
| wrong domain, right buzzwords | 28 | 15 |
| unrelated platform work | 4 | 8 |
| unrelated CMS work | 3 | 5 |

Floor of the passes: 88. Ceiling of the failures: 25. Gate: 60 - headroom on
both sides.

Two things in that table matter more than the headline, and both are cases this
skill tells you to look for.

**The baseline did not reproduce production.** 28 against a logged 22 for the
missed posting. That gap sits inside this scorer's run-to-run spread on
identical input at temperature 0, which is the plausible reading - but it is
only a reading, because the baseline was run once. By the gate in Verification
above, that is a defect in the measurement rather than a detail: repeat the
baseline as many times as the candidate and quote its spread, or the comparison
rests on an assumption about noise instead of a number. The three new-prompt
passes varied by 0-1 points, and that is the only spread here actually measured.

**The original strong-fit category was overtaken**, 95 down to 93-94 while the
newly-lifted items sit at 95. That is precisely the crowding step 6 warns about,
and it happened. It was accepted here because this gate is a threshold and not a
ranking: both categories clear 60 by a wide margin, so both are posted and the
order between them changes nothing. It would not be acceptable for a destination
that takes a top-N, sorts by score, or truncates - there, losing the lead means
the original category quietly stops being seen. Decide which of those you have
before accepting the trade; the table alone looks like a pass either way.

Production gave one independent smoke check of the change, and the dedupe note
below is the reason it could. Each of the two postings was scored exactly once
in production. The missed one was scored before the prompt changed, at 22, and
was already marked seen by then - so it was never rescored, and no production
number for it exists under the new prompt. The regional twin arrived after that
run, so production had not scored it at all when the config was patched: its 22
in the table above is a harness baseline and nothing else. That is precisely
what left it eligible, and the next scheduled run scored it 95 and posted it.
That confirms the target class clears the gate in production. It says nothing
about the original category or the negatives there; for those, the harness A/B
with its single-pass baseline is still the only evidence.

The general shape is worth keeping: once dedupe has marked the item that
exposed the problem, the only production evidence available comes from the next
item of that class to arrive. If none arrives, the harness A/B is all you have
until one does, and saying so is better than implying the deployed change was
confirmed when it was not.

## Notes

- **The dedupe state is why this is urgent.** In most pipelines the missed item
  is already marked seen, so fixing the prompt does not resurface it. The fix
  earns future items only; the one that was missed has to be handled by hand.
- Prefer narrowing a rule to deleting it. Deleting removes a discount that was
  added for a real case and usually re-opens an old false positive.
- If the rubric has `floor`/`ceiling` bounds that reject rather than clamp an
  out-of-range score, a prompt edit that pushes scores past the ceiling turns
  items *unscored*, not high. Check the unscored count in the run line, not only
  the scores.
- Keep the baseline's own numbers in the commit message or PR body. The table is
  the only durable evidence that the change was measured rather than asserted,
  and the next person to touch the rubric needs to see what the margins were.
- A rubric collision is a judgement defect, not a mechanical one: there is no
  lint rule for "these two clauses describe the same item". Re-reading the whole
  prompt after each append is the only guard.

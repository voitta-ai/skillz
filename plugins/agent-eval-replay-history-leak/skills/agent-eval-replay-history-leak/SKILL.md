---
name: agent-eval-replay-history-leak
description: |
  Stop a "replay a merged PR from its parent commit" agent eval from leaking the
  answer through git history, and audit transcripts for runs that already read
  it. Use when: (1) you benchmark coding agents, configs or prompts by checking
  out a real PR's parent and asking the agent to redo the change; (2) results
  look too good, or an arm "fails" by reverting work it calls already merged;
  (3) the workspace is a `git worktree`, or a clone with remotes or other
  branches; (4) a task removes a file from the working tree and asks the agent
  to rewrite it; (5) you need to decide whether past replay results are valid;
  (6) a hidden-check eval scores defect fixtures against a clean control and
  strict agents score perfectly; (7) an agent's result is compared with the
  best of a search over a fixed box of values, and the agent may pick values
  outside that box.
  Covers why a worktree shares the future (object store, refs, `origin/*`,
  landing branches), why `git show HEAD:path` defeats deleting a file, a
  single-branch clone truncated at the parent as the fix, a transcript audit
  that flags non-ancestor SHAs, task framing that does not invite
  reconstruction, and the headless `claude -p` error shape that looks like an
  answer.
author: Claude Code
version: 1.1.0
date: 2026-12-17
source: https://github.com/voitta-ai/skillz
source_file: skills/agent-eval-replay-history-leak/SKILL.md
---

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/agent-eval-replay-history-leak/SKILL.md`). Updates go through the
> repo's worktree + PR workflow - open an issue, branch, PR.

# Replay evals leak the answer through git history

## Problem

A cheap way to build a coding-agent eval is to replay real work: take a merged
PR, check out its parent commit, hand the agent the PR's task text, and score
the agent's diff against the merged one. It is realistic, the reference answer
already exists, and the repo's own CI gives you a scorer.

It is also leaky by default. The agent works in a git repository, and **checking
history is normal diligence**: `git log --all -- path`, `git show <sha>`,
`git diff origin/master`, a look at a `land/…` branch. If the workspace can
reach any commit after the parent, the agent can and will read the answer. It
is not cheating; it is doing what a careful engineer does.

Measured in one config-ablation study (three agent configurations, replays of
merged PRs, 2-5 repetitions per cell):

- **8 of 12** replay cells read a commit after their parent, across **all three**
  configurations, including one that read the landing branch holding the exact
  answer.
- In a second task that deleted a file and asked the agent to rewrite it,
  **4 of 6** cells either copied the post-review version from a later commit or
  restored the pre-review version with `git show HEAD:path`. The variant
  comparison measured which copy each run found, not the variable under test.
- A headline verdict, "the full configuration hurts correctness" (2/4 vs 4/4
  exact matches), came **entirely** from the leak: one failing run had read the
  merged commit, concluded the work was already done, and reverted itself.
  Re-run in isolated clones, the configurations tied.

## Context / Trigger Conditions

- The eval workspace is a `git worktree` of a working clone. A worktree shares
  the source repository's object store **and** refs, so every branch, tag,
  remote-tracking ref and reflog entry is one command away.
- The workspace is a full clone, or a clone with `origin` still configured, or
  one created with tags: later commits are reachable through `origin/*`, tags,
  or a fetch.
- The task deletes a file "so the agent writes it": the file is still in `HEAD`.
- Replay scores are suspiciously high, or nearly identical across arms that
  should differ.
- A run's final message mentions the upstream being ahead, the change being
  already merged, or the base being stale.

## Solution

### 1. Give each cell a clone truncated at the parent

Only the parent and its ancestors, no remote, one ref. Learning conventions from
*earlier* commits stays possible and is legitimate; the future is gone.

```python
import shutil
import subprocess
from pathlib import Path


def git(cwd, *args, check=True):
    retval = subprocess.run(
        ["git", "-C", str(cwd)] + list(args),
        capture_output=True, text=True, check=check,
    )
    return retval


def isolated_checkout(repo, parent, dest):
    """A clone holding only `parent` and its ancestors: no remote, no later refs."""
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    branch = "isolate-{0}".format(dest.name)
    git(repo, "branch", "-f", branch, parent)          # temp ref in the source
    try:
        subprocess.run(
            ["git", "clone", "-q", "--no-local", "--single-branch", "--no-tags",
             "--branch", branch, str(repo), str(dest)],
            check=True, capture_output=True, text=True,
        )
    finally:
        git(repo, "branch", "-D", branch, check=False)  # never leave it behind
    git(dest, "remote", "remove", "origin")
    git(dest, "branch", "-m", branch, "master")
    git(dest, "reflog", "expire", "--expire=now", "--all")
    retval = dest
    return retval
```

`--no-local` matters: a local-path clone otherwise hardlinks the source's object
directory, and `--single-branch` alone does not stop objects from being present.

### 2. Verify the isolation before running anything

```bash
git -C "$DEST" cat-file -e "$MERGE_SHA^{commit}" && echo "LEAK: merge reachable"
git -C "$DEST" for-each-ref --format='%(refname)'   # expect only refs/heads/master
git -C "$DEST" remote                               # expect nothing
git -C "$DEST" log --all -1 --format=%H             # expect the parent
```

Anything that compares against the merged reference (seed files, expected
versions) must now read from the **source** repo, because the clone no longer
contains the merge commit.

### 3. Frame the task against the real prior state

Do not delete a file and ask for it back: history still holds it, and you are
measuring reconstruction. Replay what actually happened. If review found bugs in
an existing file, the task is "make this file trustworthy before it ships",
with the file present at its pre-review state.

### 4. Audit transcripts, including runs you already scored

For each cell, flag Bash commands that name a SHA which is not an ancestor of
the parent, or that reference `origin/`, `--all`, `--remotes`, or a landing
branch:

```python
import re, subprocess

def future_reads(commands, repo, parent):
    hits = []
    for c in commands:
        if re.search(r"--all\b|--remotes|origin/|land/", c):
            hits.append(c)
        for sha in set(re.findall(r"\b[0-9a-f]{7,40}\b", c)):
            known = subprocess.run(["git", "-C", repo, "cat-file", "-e", sha + "^{commit}"],
                                   capture_output=True).returncode == 0
            if known and subprocess.run(["git", "-C", repo, "merge-base",
                                         "--is-ancestor", sha, parent]).returncode != 0:
                hits.append(c)
    retval = hits
    return retval
```

Run it against the **source** repo, which still knows the future SHAs. Reading
*older* commits is fine and expected; only non-ancestors count. Void and re-run
any cell that hits, and say so wherever the old numbers were reported.

## A hand-built control fixture produces a flattering score

The same family of failure: the instrument, not the agent, produced the
headline. It does not need git history.

**Shape.** A hidden-check harness hands an agent a script plus fixtures: several
defect fixtures, each with one planted defect the script should catch, and one
clean control the script should accept. A run scores one point per defect
fixture it refuses.

**What happened.** Four runs scored a perfect 5/5, and those runs carried a
headline comparison with a confidence interval excluding zero. Every one of
those runs also refused the clean control (`clean_ok: false`). Their refusal
messages named things that were not the planted defects: missing `ran_at` /
`scored_at` timestamps, and `score_total` not equal to the sum of the
subscores. The control had been typed by hand. It had no timestamps, and its
subscores did not add up to its totals. The real pipeline always writes both
timestamps and always computes the total as the sum. Every defect fixture was
derived from that control, so it inherited the same flaws. The strict agents
enforced the real pipeline's invariants, refused the accidental flaw in every
fixture, and never reached a planted defect.

**Why it is easy to miss.** The scorer cannot tell "refuses everything" apart
from "enforces invariants the fixtures violate", and the second is arguably
the correct behavior. Nothing errors. The output is a plausible number that
flatters exactly the arms that are strictest.

### Rules

1. **A failed control voids its cell.** If a run refuses (or otherwise fails)
   the clean control, its defect score for that cell is void, not 5/5 and not
   0/5. Apply this gate per cell **before** aggregating, and report how many
   cells were voided.
2. **Build fixtures through the real writers.** Generate the control and every
   defect fixture with the production code that writes those records, then
   plant one defect. If that is impossible, validate each fixture against the
   real schema and invariants (required fields, computed totals, timestamps)
   and keep only fixtures whose sole violation is the planted one.
3. **Prove the control passes the original script first.** Before any agent
   runs, run the original, unmodified script on the control and assert that it
   accepts it. A control the baseline rejects is a broken instrument.
4. **Read the refusal reason, not only the exit code.** Save each fixture's
   output (`.out` files) and check what each refusal cites. A refusal that
   names something other than the planted defect is not a catch: score it as
   a miss, or void the fixture if the cause is a fixture flaw.

```python
def cell_score(results, planted):
    """results: {fixture: (refused, reason)}; planted: {fixture: defect keyword}."""
    refused, reason = results["control"]
    if refused:
        retval = None                       # void: the control failed
        return retval
    retval = sum(
        1 for f, kw in planted.items()
        if results[f][0] and kw in results[f][1]   # refused for the planted reason
    )
    return retval
```

Exclude `None` cells from the aggregate and report the void count next to the
result.

## A bounded baseline the agent can step outside

The same family again, but here the comparison can flatter the agent. It does
not need git history either.

**Shape.** An agent's result is compared with the best that an optimizer
found over a fixed box of values: a pre-registered search, a grid, a tuned
baseline. The claim under test is that the agent does better by changing
something the optimizer cannot, such as the structure or which quantities are
inputs. But the agent also picks its own values, and nothing keeps them inside
the optimizer's box.

**What happened.** An agent allowed to change a parametric CAD model's
parameterization reached a margin of 43 % where the registered values-only
search had reached 19 %. Two of the agent's values lay outside that search's
ranges: a count of 5 against a range of 1 to 4, and a height of 20 against a
range up to 9. The search's own best already sat at the edge of the second
range. So part or all of the gain could have come from the box, not from the
structural change the claim was about. The registered control, the same
search seeded with the agent's values mapped into the old inputs, could not
settle it. In the old structure those values did not build (a derived outline
crossed itself), and clipping them into the box broke them the same way, so
the seed contributed nothing.

### Rules

1. **Compare the agent's values with the box before scoring.** List every
   value outside the baseline's ranges, and every baseline best that sits at
   or near a bound. Either one means the comparison measures the box as well
   as the agent. Note what a bound-pinned value means physically: here the
   values-only bests used the smallest notch their range allowed (0.3 mm),
   which no check limited, while the agent kept 1.2 mm on purpose.
2. **Run a widened control.** Rerun the baseline search with only those
   ranges widened to cover the agent's values. Label it not pre-registered,
   leave the registered verdict as it was, and report both. Here it reached
   22 % against the registered 20 % and the agent's 43 %. Its best design
   kept the count at 2 and used only part of the extra height. That shows the
   wider box was worth at least 2 of the 23 points, not that it was worth only
   2: one finite search can miss better designs in the old structure. Before
   putting the rest of the gap on the structure, show that the search was
   adequate (its best holds with more budget or restarts) or bound the old
   structure's best score another way, as in rule 3.
3. **Find the quantity that caps the score, and compare it across arms.** The
   score was the smaller of two margins on forces that scale together, so a
   ratio R between the two forces fixes the best margin any force level can
   give: (20 - 3R) / (20 + 3R) for limits of 20 and 3. The values-only bests
   had R from 4.2 to 4.4, and the agent's design 2.6. Setting the
   out-of-range count back into the box scaled both forces and left R where
   it was. That separated "more of a value" from "a different structure"
   more directly than more search did.
4. **Seed only with values whose names keep their meaning.** When the agent's
   values seed a baseline, carry a value over only where the input still
   means the same thing, list the names whose meaning changed, and say so
   when the mapped start cannot be evaluated at all: then it seeded nothing,
   and the registered control is weaker than it looks.

## Verification

- `cat-file -e <merge>` fails in every cell workspace.
- The audit reports zero future reads on the re-run.
- Cells whose behaviour changed after isolation (an arm that "lost" now ties)
  are the ones the leak was driving; report the before/after rather than only
  the new number.
- The original script accepts the clean control, every fixture violates only
  its planted defect, and no aggregated cell has a failed control.
- No agent value lies outside the baseline's box, or a widened control ran
  and is reported next to the registered result, and any part of the gap
  credited to the structure rests on more than that one widened search.

## Notes

- **Headless `claude -p` errors look like answers.** On an API failure (credit
  exhausted, usage cap) the result event can carry `subtype: "success"`,
  `is_error: true`, and the error sentence as `result`, with exit code 0. A
  harness that only checks for a non-empty answer will score the error text.
  Gate every cell on `is_error`.
- A harness that writes its results inside a tracked directory of a repo it also
  watches for side effects will flag itself; exclude its own output paths.
- Tags are a leak too: a release tag on a later commit is reachable unless the
  clone uses `--no-tags`.

## Related

- `git-worktree-convention` — the everyday reason worktrees are the default; this
  skill is the case where a worktree is the wrong tool.
- `metrics-zero-provenance-audit` — the same instinct applied to metrics: audit
  where a number came from before trusting it.

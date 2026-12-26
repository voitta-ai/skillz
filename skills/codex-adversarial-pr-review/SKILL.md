---
name: codex-adversarial-pr-review
description: |
  Run an adversarial Codex review against a GitHub PR and post its findings as a
  single batched PR review (inline comments + summary body), instead of letting
  them die in stdout. Use when: (1) you want `/codex:adversarial-review` output to
  land ON a pull request where the author can act on it, (2) you are the reviewer
  role in an agent-team loop (skillz#87) and need the review to close the loop
  with the developer agent, (3) you want a deterministic, scriptable reviewer
  rather than an LLM hand-posting comments, (4) you need to sweep a whole PR
  backlog and post one review per PR. Encodes the codex-companion `--json`
  call, the finding->diff-line mapping, the GitHub gotchas: inline comments
  are rejected (422) on lines not in the PR diff (out-of-diff findings are rolled
  up into the body), self-review forbids APPROVE/REQUEST_CHANGES (default
  COMMENT), low-confidence findings are demoted to a collapsed section, and a
  `--dry-run` payload is byte-for-byte the POST body so it can be saved,
  edited, and posted later without a second Codex pass — plus the recurring
  false-positive shapes (type-strictness on coerced config, "missing
  attribution" demanding a refactor, stale-branch mass-deletion artifacts) and
  degenerate-output shapes (plan-only "zero findings", quiet background-launch
  failure) to judge before posting.
author: Claude Code
version: 1.13.0
date: 2026-12-26
source: https://github.com/voitta-ai/skillz
source_file: skills/codex-adversarial-pr-review/SKILL.md
---

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/codex-adversarial-pr-review/SKILL.md`). Updates go through the repo's
> worktree + PR workflow.

# codex-adversarial-pr-review

## Problem

`/codex:adversarial-review` (from the OpenAI Codex CLI plugin) is **review-only
and stdout-only**. It has no GitHub awareness — it diffs your local git state,
runs the model in a read-only sandbox, and prints a rendered result. In an
async, PR-centric loop (notably the agent-team meta-skill,
[skillz#87](https://github.com/voitta-ai/skillz/issues/87), where the reviewer
role *is* `/codex:adversarial-review`) those findings never reach the PR, so the
developer agent and the human can't see or act on them.

This skill bridges that gap deterministically: it calls the same Codex companion
runtime with `--json`, parses the structured findings, maps each to a commentable
diff line, and posts them as one batched GitHub PR review.

## What it does

```
codex-companion.mjs adversarial-review --json --base origin/<base> --scope branch
   -> { verdict, summary, findings[], next_steps[] }
      -> POST /repos/{owner}/{repo}/pulls/{N}/reviews
         { commit_id, event: COMMENT, body, comments: [ {path, line, side: RIGHT, body} ] }
```

The codex plugin is **not modified**. It is vendored under
`~/.claude/plugins/cache/openai-codex/codex/<version>/` and overwritten on
update, so the script locates the companion by globbing for the latest installed
version and never forks it.

## Usage

Run from (or point `--repo-dir` at) a local checkout whose working tree is the
PR head branch:

```bash
node skills/codex-adversarial-pr-review/scripts/codex-adversarial-pr-review.mjs \
  --pr 123 [--repo owner/repo] [--base origin/main] \
  [--min-confidence 0.6] [--event COMMENT] [--focus "tenant isolation"] \
  [--timeout-minutes 20] [--fetch] [--dry-run] [--json]
```

- `--pr` (required) — PR number.
- `--repo` — `owner/repo`; defaults to the current repo via `gh repo view`.
- `--repo-dir` — local checkout of the PR head (default: cwd).
- `--base` — base ref to diff against; defaults to `origin/<PR baseRefName>`.
- `--min-confidence` — inline only findings at/above this confidence (default
  `0.6`); the rest are demoted to a collapsed `<details>` block in the body.
- `--event` — `COMMENT` (default), `REQUEST_CHANGES`, or `APPROVE`.
- `--focus` — extra adversarial focus text passed through to Codex.
- `--timeout-minutes` — stop a Codex answer that takes longer (default `20`,
  or `CODEX_REVIEW_TIMEOUT_MINUTES`; `0` for no deadline). See gotcha 12.
- `--fetch` — `git fetch origin <base>` before reviewing.
- `--dry-run` — print the review payload as JSON; post nothing.
- `--self-check` — run the built-in cases of the not-a-review rule (gotcha 8),
  of the recovered-answer rule (gotcha 5) and of the deadline (gotcha 12, with
  a stand-in for the companion), and exit non-zero on a mismatch. Needs no PR
  and calls no model.

Always `--dry-run` first to inspect what would be posted.

**The `--dry-run` output is the POST body, verbatim.** It is the exact
`{commit_id, event, body, comments}` object the script would send. So the
inspect-then-post loop is *save the payload, then post the payload* — never
re-run the script without `--dry-run`, which spends a second Codex pass and can
come back with different findings than the ones you approved:

```bash
node .../codex-adversarial-pr-review.mjs --pr 123 --dry-run > pr-123.json
# ... read it, optionally edit it ...
gh api repos/OWNER/REPO/pulls/123/reviews --method POST --input pr-123.json
```

Editing before posting is plain `jq` — this is how you drop a finding you
verified is wrong while keeping the rest of the review:

```bash
jq '.comments |= map(select((.body | test("return_data")) | not))' \
  pr-123.json > tmp && mv tmp pr-123.json
```

## Batch mode

`scripts/batch-review.sh` sweeps a whole PR backlog and `scripts/post-batch.sh`
posts the results:

```bash
# 1. review everything (dry-run; writes OUT/payloads/pr-N.json)
scripts/batch-review.sh --repo owner/name --repo-dir ~/src/name \
  --out /tmp/review --author some-login --workers 3 --min-confidence 0.75

# 2. see what would go out
scripts/post-batch.sh --repo owner/name --out /tmp/review --dry-run

# 3. post it
scripts/post-batch.sh --repo owner/name --out /tmp/review
```

Budget roughly **90s per PR**, divided by `--workers`.

Two more options of `batch-review.sh`:

- `--focus-cmd CMD` gives each PR its own focus text, where `--focus TEXT`
  gives every PR the same one. Before each review the script runs
  `CMD <owner/name> <number>` and appends its stdout to the focus. Use it for
  what differs per PR or per repository: the PR's title and description, as
  the stated intent to compare the diff with, or a repository's review notes.
  The command's stderr goes to `OUT/logs/pr-N.focus.err`. Text taken from the
  PR is the author's text: have the command fence it and label it as data, so
  the reviewer does not follow an instruction that appears in it.
- `--limit N` reviews at most N PRs in this run, highest PR number first, and
  leaves the rest for the next run. It is for a scheduled run that must end
  soon. `OUT/todo.txt` lists what the run started.

How it stays out of its own way:

- **Detached worktrees, one per worker.** Each worker checks out the PR head
  *OID* detached, so it never fights "branch is already checked out", creates no
  local branches, and leaves the operator's own checkout alone.
- **One fetch up front** of every head ref and every base ref, so per-PR
  checkouts are local and `--scope branch` diffs against the current base. A
  stale `origin/<base>` once turned a 7-file PR into a 17,730-file diff.
- **Resumable.** A PR with a non-empty payload at its current head is skipped,
  so a killed run is fixed by re-running. An interrupted review leaves a
  *zero-byte* payload, which is why the emptiness check is `-s` / `-size +0`
  and not mere existence. A payload made at an older head moves to
  `OUT/stale/` and the PR is reviewed again (gotcha 7). So does a payload that
  says `needs-attention` and has no finding, which a version before 1.8.0
  could save (gotcha 8).
- **Round-robin chunking**, not a work queue — the PRs are known up front and
  bash job control is the whole scheduler.

### Queue sweep: everything waiting on you, across hosts

The batch above takes one repo and one author. `scripts/sweep.sh` builds the
queue itself — the PRs *waiting on you* — and runs the batch per repo:

```bash
scripts/sweep.sh list   --out ~/.cache/pr-sweep --author some-bot --author ghe.example.com:some-bot-there
scripts/sweep.sh review --out ~/.cache/pr-sweep --author ... --clone-root ~/src --workers 3
scripts/sweep.sh post   --out ~/.cache/pr-sweep --dry-run --approve-clean
scripts/sweep.sh post   --out ~/.cache/pr-sweep --approve-clean
```

For each `--author [host:]login` it collects two classes of open PR by that
login:

- **pending** — `gh search prs --review-requested=@me`: a review request
  for you that you have not answered.
- **followup** — `gh search prs --reviewed-by=@me`, kept only when the
  author commented on the PR or replied in a review thread *after* your
  last review's `submitted_at`. Those are re-reviewed with a follow-up focus
  line, so round two judges the current diff instead of repeating round one.
  `--followup-on-push` also counts a head that moved past the commit your
  review pinned — off by default because agents rebase everything: in one
  sweep it re-queued 94 of 117 already-reviewed PRs, most with nothing new
  to say.

Why the host is part of the author spec: the same person is `alice` on
github.com and `alice-corp` on an enterprise host, and `@me` resolves per
host too. `sweep.sh` exports `GH_HOST` per repo; the other two scripts need
nothing else to work against an enterprise host — `--repo owner/name` stays
plain.

`--author 'ghe.example.com:*'` (quote the `*`) sweeps a host with **no
author filter** — for an enterprise host where the agent PRs come from every
engineer's own login rather than a few bot accounts, so the interesting set
is "whoever requested me", not a name list. The author column then comes
from each search row, your own PRs are excluded (an agent posting from your
identity must not sweep you into reviewing yourself), and a named spec plus
a wildcard on the same host dedupe cleanly.

`--marker 'ghe.example.com:Generated with [Claude Code](https://claude.com/claude-code)'`
restricts that host's sweep — both classes — to PRs whose **body contains
the string**. That is the general rule for telling agent PRs from human
ones when the author login cannot: agent-opened PRs carry their tool's
attribution line, so match on it. A substring works — leave the leading
emoji out of the spec, code stays ASCII. The trade-offs are explicit: a
human PR that quotes the marker gets swept, an agent PR stripped of its
attribution slips through; the payloads are judged before posting either
way. Pair it with a `host:*` author wildcard to mean "any agent PR on this
host that requests me".

Why it is shaped for bulk: this is not the one-PR review flow. The queue is
routinely dozens of PRs (one sweep found 34 pending plus 114 already-reviewed
candidates), so enumeration spends nothing on a candidate whose `updatedAt`
predates your review — that field comes free with the search — and at most
three calls on one that does not, with probes running eight wide (42s for
151 PRs across two hosts). Budget `list` in seconds and `review` at the
90s-per-PR rate above.

Clones: each `--clone-root DIR` is searched for `<name>`; anything missing
is cloned under `OUT/clones/`.

Keep `OUT` under `~/.cache`, never `/tmp`: the batch is resumable state that
outlives sessions, and `/tmp` loses to reboots and temp cleaning mid-run
(see `parallel-agent-session-collisions`, the orphaned-predecessor section).

### Post: the staleness screen, and approving clean PRs

`post-batch.sh` checks the live PR before every post. Agent-driven authors
rebase, force-push and merge within minutes — in one batch 3 of 6 payloads
were stale ten minutes after review and 2 PRs merged mid-batch — so a payload
whose PR is no longer open, or whose head no longer matches the pinned
`commit_id`, is moved to `OUT/stale/` instead of being posted (GitHub would
422 the stale commit anyway). Re-run the review for those.

`--approve-clean` posts a clean payload as an `APPROVE` review: verdict
`approve`, no inline comments, no out-of-diff findings. Lower-confidence
findings in the collapsed section do not block it — they are below the
threshold you chose. `--dry-run` prints `would post N as APPROVE`, so the
decision is visible before anything goes out. Self-review still cannot
approve (gotcha 3), so leave the flag off when the posting identity is the
author.

`post` routes by the payload directories on disk, not by `queue.tsv`, so
payloads left over from an earlier round stay postable even after a later
enumeration finds an empty queue.

Posted payloads move to `OUT/posted/pr-N.<sha>.json`. That is what lets the
next sweep review the same PR again: `batch-review.sh` skips a PR whose
payload exists, and a follow-up round needs a fresh one.

### Driving a multi-hour sweep from an agent session

A full sweep is hours of wall clock under a harness that restarts, loses
track of background tasks, and sometimes kills them. Rules proven over a
four-round, 158-review run:

- **Post before you resume.** Posting removes you from
  `requested_reviewers` and advances your last-review time, so a fresh
  enumeration subtracts exactly what was posted. Resume first and the new
  queue re-lists PRs whose payloads the posting pass is about to archive -
  the batch would review them twice.
- **A "killed"/"stopped" task notice is a claim about tracking, not about
  processes.** Verify with pgrep scoped to the state dir before acting: the
  tree can survive as orphans (seen twice in one run, once still writing
  payloads at full speed). If it survived, do nothing - a relaunch would
  twin it. Same-dir state makes an undetected twin mostly harmless (the
  non-empty-payload skip), but two trees is still doubled spend.
- **Scope everything to the state dir, never the script name.** Liveness
  checks, kills, and monitors that match on script names read one run's
  fork-subshells and round-robin workers as many runs, keep "watching your
  run" while only a stranger's lives, and kill the survivor along with the
  loser. The argv carries `--out`; match on that. The multi-session half of
  this lives in `parallel-agent-session-collisions`.
- **Empty is not missing.** A drained queue is a zero-byte `queue.tsv`, and
  `[ -s ]` reads that as "no queue at all" - the bug fixed in `post` at
  1.5.2, and the same conflation makes a progress monitor report a stalled
  enumeration when the queue is legitimately empty. Branch on existence and
  on row count separately.
- **Repeated external kills: the latest signal wins.** Resume on an
  explicit instruction; after a kill, hold and report rather than
  relaunching into what may be a deliberate stop.

### Judge the findings before you post them

Adversarial framing produces confident, well-written, wrong findings, and
confidence scores do not separate them. In one 41-PR sweep Codex asserted
*twice*, at 0.92, severity `critical`, that a quoted boolean
(`return_data = "true"`) "will fail Terraform plan/apply" — false, HCL coerces
it, and that exact form was already shipping on `main`. A single `grep` of the
tree refuted it. Type-strictness claims about dynamically-coerced config
languages are a recurring false-positive shape.

A second recurring shape: the **"missing observability / attribution"
finding**. Codex asserts a new code path is indistinguishable from existing ones
at the call site, escalates it to `high` with a "Do not ship yet" verdict, and
prescribes a typed-result refactor (a sealed `Result{Success, NotFound, Timeout,
Error, Shed}` threaded through callers). On one such PR — a P1 fix for a
production outage that had recurred twice that morning — the sibling counters providing
exactly that attribution already existed on the same `MeterRegistry`, and the new
one was added by the PR under review. One `grep` of the metric-name constants
file refuted it.

Before accepting an attribution finding, run two checks:

1. **`grep` the metric-name constants file** (`MetricNames`, `Telemetry`,
   `metrics.py`, whatever the project centralizes on) for sibling counters
   registered against the same registry. Codex reasons from the diff and does not
   reliably see them.
2. **Separate fleet-level from per-request attribution.** Fleet-level (a dedicated
   counter, so the rate is dashboard- and alert-visible) is usually already there
   and is what the finding actually demands. Per-request attribution (this
   specific call knows *why* it degraded) is usually the real gap — and is usually
   minor, often one line, not a refactor.

Both shapes share a tell: the remedy is disproportionate to the defect. Weigh a
blocking verdict against what the PR is for. Parking a P1 outage fix to thread a
sealed type through a money path is the wrong trade, and "needs-attention" on a
correct patch reads to the author as a real defect.

A third shape: the **stale-branch mass-change artifact**. In a 61-PR sweep, a
`critical` 0.86 finding read "1,918 deletions — mass removal of tests and
dashboards". The branch was merely old: the "deleted" files landed on the base
branch *after* this PR's merge-base, and the reviewer's narrative showed it had
reasoned over a two-dot `origin/main..HEAD` range. The PR's real (merge-base,
three-dot) diff was 4 files, +109/−4. Before believing any finding about mass
deletions or sweeping changes, measure the PR's actual diff yourself:

```bash
git fetch origin "refs/pull/N/head:refs/remotes/pr/N"
git diff --stat origin/main...refs/remotes/pr/N   # three dots: merge-base diff
```

If that diffstat and the finding disagree, the finding is describing branch
staleness, not the PR — drop it, and consider telling the author to rebase
instead.

Spot-check at least every `critical` finding against the existing tree before
posting; drop the bad ones with the `jq` filter above. Posting a wrong critical
costs the author more time than the review saves.

A fourth shape: the **subsumed-guard regression**. When a PR replaces a
denylist with an allowlist, Codex reads the deleted denylist as a removed
defence and files a `high` "defense-in-depth regression" that asks for the very
thing the new construction makes unreachable. On a PR that inverted a child
process's environment — from `os.environ.copy()` minus the names some channel
declared, to a fixed floor plus the names this channel declares — it demanded
the deleted subtraction be restored, when under the allowlist those names are
never in the child to subtract. The same finding claimed the cross-channel test
had been dropped; that test was still in the diff it was reading, three lines
below the line it cited, still passing. Two checks settle it: does the new
construction make the deleted guard a no-op, and does the test it says is
missing exist (`git show HEAD:<path> | grep`)? The tell is a recommendation to
re-add code the diff deleted on purpose, argued from a future refactor rather
than a present path.

A fifth shape: **trust-boundary inflation**. A finding treats an
operator-authored config file as attacker-controlled input, and escalates
accordingly — "a malicious policy can exfiltrate credentials" about a key that
only exists in a root-owned or `chmod 600` file the deployment's owner writes.
The question to ask is who can write the input: if it is the same principal who
already controls the process, the finding describes the existing trust model,
not a new hole, and its recommended denylist usually blocks a legitimate use
while the neighbouring key bypasses it anyway. Check the write path (in that
case: the chat-facing setter wrote a fixed key set that did not include the key
under review) before accepting a `critical` that assumes the config is hostile.

A sixth shape: the **inverted hold**. The reviewer takes a call that holds
progress back for the call that advances it, and files a `high` data-loss
finding whose fix would remove the protection. On a stream consumer, one call
registered a record's sequence number as in flight, so that the checkpoint
could not pass it before its file was uploaded. Codex read it as "advance the
checkpoint" and asked for it to run only when every row had been written,
which is the loss the finding described. Read the callee and the function that
computes the safe position before accepting it. The tell is a recommendation
that makes a durability guard conditional.

A seventh shape: the **byte-level claim**. A confident statement about what an
encoding can produce, used to argue that a format check is ambiguous: "a valid
protobuf message can start with 0x7B (field 15, varint)". Compute it rather
than weigh it: 0x7B is field 15 with wire type 3, a group, which proto3 never
writes, and field 15 as a varint is 0x78. Then run it: serialize each
top-level field once and print the first byte. This finding came back in three
of four runs, with a different mechanism each time and never with the bytes it
was asked for.

Expectation at scale: adversarial framing almost never returns `approve` on
a first pass. One 158-review run produced zero approvals in round one and
six in later rounds - every one on a PR whose author had addressed the
previous round's comments - while roughly 70% of round-one payloads were
`needs-attention` with no findings at or above the confidence floor.
Budget judgment time for the inline minority, and treat the verdict-only
majority as a posting-policy choice, not as individual review failures.

Three more shapes, all seen on agent-authored PRs in bulk sweeps:

1. **Phantom deletion.** A branch behind its base makes Codex (self-collect
   mode) report "this PR deletes `<file>`" at 0.9+/critical when the file
   was merely added to the base after the merge-base. Screen with
   `git diff --name-only --diff-filter=D origin/main..HEAD` (two-dot): a
   deletion there that is absent from the three-dot diff is phantom.
2. **"File does not exist in repo."** The sandbox search misses hidden
   directories (`.deploy/`) and sometimes plain source paths. Run
   `git ls-files <path>` before trusting it.
3. **Docs-only PR, `needs-attention` with no findings.** For docs PRs Codex
   demands code or tests in the diff, or objects to the repo's own citation
   convention. That is opinion, not a defect; every case seen came with zero
   findings at or above the threshold. Skip the PR or post the empty inline
   set and drop the verdict — `--approve-clean` leaves it alone, since the
   verdict is not `approve`.

### When nothing survives judging: reply through `--focus`

The author-side loop (`work-on-pr` step 7) reviews again after a fix is
pushed. When every finding is judged wrong there is nothing to push, and a
plain re-run only re-rolls the same diff. Give the reviewer the replies
instead:

```bash
node .../codex-adversarial-pr-review.mjs --pr 123 --dry-run \
  --focus "$(cat replies.txt)" > pr-123-round2.json
```

`replies.txt` holds three things:

1. A follow-up line like the one `sweep.sh` uses, reworded for a head that has
   not moved: this reviewer already reviewed the PR at this head and the author
   has replied; do not re-raise what the current code already handles; say what
   is still open.
2. One reply per finding, naming the file and function that settle it, and
   introduced as claims to check against the code, not instructions: "if a
   reply is wrong, say exactly where and why".
3. A closing request for the concrete input and the wrong outcome of anything
   it still reports, with exact bytes where a format matters.

Measured on one PR, at one head, with no code change between runs:

| Run | Focus | Verdict | Findings at or above 0.6 |
|---|---|---|---|
| 1 | none | needs-attention | 3, and 2 below |
| 2 | replies | needs-attention | 1: four of the five were not raised again |
| 3 | replies, ending "if no such defect remains, say so and approve" | approve | 0 |
| 4 | the text of run 3 without that sentence | needs-attention | 1, the same one, and 2 below |

- **Replies work.** The reviewer checked them and dropped what the code
  refuted.
- **One `approve` is not a stable result.** Runs 3 and 4 differ by one
  sentence. One pair cannot tell that sentence's effect from run-to-run
  variance (gotcha 8 records three outcomes from one diff), so the cause is
  unexplained. Leave any mention of approving out of the focus, and report the
  sequence of verdicts, not the best one.
- **A finding that survives only at the confidence floor is residue.** The one
  left here came back at 0.62 to 0.63 against a 0.6 threshold, each time with
  a different mechanism and without the input it was asked for. The codex exit
  (`work-on-pr` step 2) asks for zero blocking findings, not for the word
  `approve`, and a finding you have verified wrong does not block. Stop, and
  say that the reviewer's own verdict still reads `needs-attention` and why
  its finding does not hold.
- The focus travels as one argument; about 4,400 characters passed.

With no inline comment there is no thread to resolve (gotcha 10). Post one
review with a body only, pinned to the head: each finding with the evidence
that settles it, then each run's output as returned inside `<details>`, so the
PR shows what was raised and why it was dropped.

## Why it works the way it does (the gotchas)

1. **Out-of-diff findings.** GitHub returns **422** for an inline comment on a
   line not in the PR diff. Adversarial review can flag context lines outside the
   diff (especially in Codex's "self-collect" mode on large diffs). The script
   computes the commentable RIGHT-side line set by parsing `gh pr diff`, posts
   in-diff findings inline, and **rolls up out-of-diff findings into the review
   body** so none are lost.
2. **Target alignment.** The review must diff the same range GitHub shows, so it
   runs `--base origin/<baseRefName> --scope branch` (i.e. `merge-base...HEAD`).
   A mismatched base makes line numbers not line up with the diff.
3. **Self-review limits.** If the posting identity is the PR author (the norm
   when an agent opened the PR), GitHub forbids `APPROVE`/`REQUEST_CHANGES` —
   only `COMMENT` works. Default is `COMMENT`; the verdict is surfaced in the
   body. Use a dedicated reviewer-bot token to upgrade the event.
4. **Noise control.** Adversarial framing is deliberately aggressive; without a
   confidence floor the diff gets spammed. Sub-threshold findings go to a
   collapsed section instead of inline.
5. **The companion's own parse of the model output is flaky, and it fails
   *quietly*.** Codex intermittently emits its JSON object followed by trailing
   prose. The companion then reports

   ```
   Codex review returned no findings:
     Unexpected non-whitespace character after JSON at position 183 (line 1 column 184)
   ```

   and leaves `result` empty. Read that message carefully: it is **not** the
   wrapper failing to parse the companion, and it is **not** "Codex found
   nothing" — a complete review was produced and discarded. Observed twice in a
   row on one PR and not at all on the next run of the same diff, so re-running
   is a coin flip rather than a fix.

   The companion does keep the model's untouched output in `rawOutput`, so the
   script now salvages it: decode the first complete JSON value and ignore the
   trailing text (`salvageResult()`). It prints a `note: recovered N finding(s)`
   line to stderr when it does, and still returns null — so the caller still
   fails loudly — when nothing usable is there.

   Since 1.10.0 a recovered answer is taken only when the diff was in the
   prompt. The Codex plugin puts the diff into the prompt only for a change of
   one or two files (and 256 KB); for more, the prompt has one line and tells
   the model to read the diff with git commands. Sometimes the model runs no
   command: it answers in under a minute from the PR's description, says "I
   read the branch diff", and gives every finding an invented range such as
   `:1-400`. On one machine in three days, 6 of 105 reviews of PRs with three
   or more files were like that, and all 6 had given their answer twice in one
   message, which is exactly what the companion cannot parse; none of the other
   99 had. Four of the six were posted before anyone noticed, and a PR author
   who checked one found 4 of its 7 findings false. So for a diff that was not
   in the prompt (`diffInPrompt()`), the script takes a recovered answer as no
   review, whatever its verdict, prints `note: attempt N gave an answer that
   the companion could not parse ... not a review`, and asks again like gotcha
   8. To check one saved review by hand, count the `Running command` lines in
   its Codex job log.

6. **Re-run idempotency.** Re-running on an updated PR posts a fresh review
   (GitHub threads them). The body carries a `<!-- codex-adversarial-review
   sha=<headOid> -->` marker so prior runs are identifiable; dismissing/minimizing
   old reviews is intentionally out of scope for v1.

7. **A saved payload does not expire, but its anchor does.** The payload pins
   `commit_id` to the head SHA at review time. If the author pushes before you
   post, GitHub rejects the stale commit — re-review that PR rather than forcing
   the old payload through.

8. **A "clean pass" can be a degenerate run: zero findings with a body that is
   the model's PLAN.** A run can exit successfully with an empty `findings[]`
   and a summary/body that reads like intent, not conclusion — "Kicking off a
   targeted diff read of ... Next steps: inspect ...". That is not "no issues
   found"; it is a review that never happened. Treat *empty findings + body in
   planning language* as a failed run and re-run it. One diff re-run three
   times produced three different outcomes (plan-only, parse failure, real
   findings), so a single run's shape is evidence about the run, not the diff.

   Since 1.8.0 the script refuses such an answer itself. The Codex prompt
   allows an answer without findings only as `approve`, so an answer counts as
   a review when its verdict is `approve`, or when at least one finding names
   a real file: a file the PR changes (a deleted one counts), or a regular
   file inside the checkout (`isReview()`). Otherwise the script asks again,
   up to three times, and then fails without a payload, so the next run takes
   the PR again. Each refused answer prints `note: attempt N returned ... not
   a review` to stderr.

   Since 1.11.0 it also refuses an answer whose summary announces the work or
   says that it was blocked, whatever its verdict and findings
   (`UNFINISHED`). "Now I'll open each target file with line numbers" came
   back as an `approve`; "Diff opened. Next I'll scan the changes" came with
   findings on real files, each on an invented range such as `1-400`. Of the
   1,212 answers saved on one machine that were an `approve` or had a finding,
   12 match the rule: 3 of the 52 approvals without findings, and 9 answers
   with findings. All 12 were read, and each is such an answer, written after
   at most two commands. Posted with `--approve-clean`, each of the three
   approvals would have approved its PR on GitHub without a review.

   Since 1.12.0 the rule also knows the announcement without an "I": a summary
   that opens with the verb, as in "Preparing to inspect the exact code" or
   "Gathering evidence before issuing findings". Its one finding is then the
   plan ("Plan: inspect diff"), at line 1 of a path that can be real, which is
   how such an answer passed both rules. 70 more saved answers match, 36 of
   them with a finding. All 70 were read, and each only announces the work.

   Since 1.13.0 it knows two more forms: a step that is done with the work still
   to come ("Pulled the diff and will now map all callers"), and what "we" will
   do. That example passed 1.12.0 with three findings on a real file, although it
   had yet to read the callers. 11 more of 1,290 saved answers match, 7 of them
   with a finding, 3 of these on a path that looks like a file. All 11 were read,
   and each only announces the work. The list of openers will never be complete.
   Almost every finished review opens with its verdict ("Do not ship", "No-ship",
   "Ship"), so read the first sentence yourself before you post.

   The 1.8.0 rule also catches a variant that the grep below misses, because it
   is not zero findings: the model's preamble returned as the one "finding", on
   a path that is no file. Among 523 payloads saved by earlier versions, 19
   had a `needs-attention` verdict and no finding at all, and 16 more had
   only such a preamble, with titles like "Plan: inspect diff and tests", on
   the paths `(repo)`, `(planning)`, `n/a`, `TBD`, `global`, `_meta` and `.`.
   In one later day of runs, 4 of 10 answers were of these two kinds.

   A finding on a real file that the PR does not change still counts, so
   gotcha 1 holds: a review whose only finding is on such a file (a caller
   that the change breaks, a probe that the change outgrows) is kept and
   rolled up into the body. Two of 481 saved reviews with findings were of
   that kind, and a rule that asked for a file the PR changes would have
   refused both. A path written as `./a/b`, or as an absolute path inside the
   checkout, is read as `a/b`.

   For payloads saved by a version before 1.8.0, grep for planning tells
   before trusting a batch's "clean" set:

   ```bash
   jq -r 'select((.comments|length)==0) | .body' OUT/payloads/pr-*.json \
     | grep -nE "Kicking off|Next steps:|I will|I('|’)ll|Plan:|Blocked by" && echo "degenerate run(s) present"
   ```

   A second shape of the same failure: **zero findings, and a verdict that
   rests on the review's own setup.** When the Codex config delegates to
   sub-reviewers ("lanes") whose configured models the account cannot reach,
   the run returns `needs-attention` with a summary such as "No substantive
   defect was supported by the diff, but the required independent
   code-reviewer and architect lanes were unavailable ... merge approval is
   therefore not established", and a next step to rerun the lanes. That
   verdict describes the environment, not the PR. Do not post it as a review;
   re-run. On one docs PR the immediate re-run returned a real, valid finding
   at 0.98. If it recurs, fix the lane models in the Codex config rather than
   re-rolling.

   ```bash
   jq -r 'select((.comments|length)==0) | .body' OUT/payloads/pr-*.json \
     | grep -niE "lanes? (were |was )?unavailable|models? (are |is )?inaccessible" \
     && echo "environment-only verdict(s) present"
   ```

9. **Backgrounding the wrapper can fail with no output at all.** Launching the
   `.mjs` as a background job quiet-failed twice — no payload file, no error,
   nothing in the log — and the identical command run in the foreground worked
   first try. Run single-PR reviews in the **foreground** (budget ~90s, large
   diffs several minutes). If you must background (the batch scripts do,
   under their own job control), treat a missing or zero-byte payload with a
   silent log as a launch failure to retry, never as a clean empty review —
   the same `-s` rule batch mode's resume logic applies.

10. **Every inline finding is a review thread, and a conversation-resolution
    branch rule blocks the merge on each one.** Posting the review is not the
    end of its lifecycle. On a repo whose branch protection requires
    conversation resolution, one posted finding left the PR with
    `mergeStateStatus: BLOCKED` and every check green, `gh pr merge` refused
    with `the base branch policy prohibits the merge`, and the UI showed
    `All comments must be resolved` — after the author had already fixed and
    replied. A reply does not resolve a thread; only the GraphQL
    `resolveReviewThread` mutation (or the Resolve button) does. The author
    side's `work-on-pr` step 6g does that for each finding it addresses;
    if you post from a reviewer identity, resolve the threads you accept as
    addressed, or the review you wrote is what stops the merge.

11. **Run under a host sandbox, Codex's own sandbox degenerates the review.** When the
    calling tool already runs inside a sandbox (for example a Claude Code Bash tool
    with its sandbox on), Codex's nested read-only sandbox can be denied the repository:
    stderr shows `child setpgid (...): Operation not permitted`, and the payload body
    says the diff was "not locally inspectable ... (git and filesystem access denied)".
    The result is one generic, inference-only finding below the confidence floor and a
    "Do not ship" verdict that rests on nothing. This is gotcha 8's degenerate run with
    a known cause. Re-run with the host's sandbox disabled for this one command (the
    review itself stays read-only), and expect concrete `path:line` findings that quote
    the diff.

12. **A Codex turn can go on without end, so one answer has a deadline.** The model
    has been seen to give its final answer again and again while the companion waited:
    241 times in 78 minutes on one PR, with the job log past 1 MB. The batch behind it
    waited too, and under launchd no later run started, because launchd starts no second
    run of a job beside a running one. Since 1.10.0 one answer may take 20 minutes
    (`--timeout-minutes N`, or `CODEX_REVIEW_TIMEOUT_MINUTES`; 0 for no deadline; a
    variable that is set but empty gives the default, not 0). When the deadline passes,
    the script cancels the job that this review started through the companion's own
    `cancel`, which interrupts the Codex turn. On the usual path the turn runs in the
    broker, where it would go on and spend tokens after the companion is gone. When the
    broker answers busy or cannot be reached, the plugin runs the turn on an app-server
    of the companion's own (`withAppServer` in its `lib/codex.mjs`); the interrupt goes
    to the broker and does not reach that turn, and whether that app-server ends with
    the killed companion was not checked. The script finds the job by asking the
    companion for its running jobs before the review starts and again at the deadline,
    and it cancels only an id that is new. A job that something else starts in the same
    checkout meanwhile is new too, so give each review its own checkout, as the batch
    worktrees do. A job that was listed before is left alone: it is the
    leftover of an earlier run that died, and `cancel` signals the process group of the
    pid in its record, which another process may hold by now. When the companion gives
    no list, nothing is cancelled and the message says that the turn may still run. Then
    the script fails with `Codex review did not end within N minute(s). Stopped: ...`
    and writes no payload, so the next run takes the PR again. It does not ask a second
    time after a deadline. To see what a review is doing
    while it runs, read its job log: under `~/.claude/plugins/data/codex-openai-codex/state/`
    for a job that a Claude Code session started, and under `$TMPDIR/codex-companion/`
    for one that launchd or a plain shell started (no `CLAUDE_PLUGIN_DATA` there).

## Requirements

- `node`, `git`, `jq`, and an authenticated `gh`. (`gh` has no `--no-pager`
  flag; that convention is git-only.)
- The OpenAI Codex CLI plugin installed (provides the companion runtime), and
  `codex` logged in (`/codex:setup`).

## Related

- [skillz#87](https://github.com/voitta-ai/skillz/issues/87) — agent-team
  meta-skill; this is the reviewer role's posting mechanism.
- `agent-team-orchestration` — the team skill that consumes this.
- `review-pr-loop` — reviewer-side iteration loop (Claude/Codex hosted).

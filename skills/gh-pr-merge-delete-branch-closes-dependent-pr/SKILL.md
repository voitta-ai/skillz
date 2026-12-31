---
name: gh-pr-merge-delete-branch-closes-dependent-pr
description: |
  Fix the surprising auto-close of stacked / dependent PRs when their
  base branch gets deleted on GitHub. Use when: (1) you ran
  `gh pr merge --delete-branch` (or any branch-deleting merge action) on
  PR A, and PR B which was based on PR A is now CLOSED with no warning —
  not retargeted to the repo's default branch as you might expect,
  (2) a stacked-PR workflow where each PR in the chain has its base set
  to the previous PR's head, and you'd like to land them in sequence
  without losing the dependent PRs' review history, (3) you want to
  reopen a PR closed by the base-branch-delete cascade, (4) `gh pr merge`
  or `gh pr edit --base` is refused with "part of a stack" because the
  chain was linked as a native GitHub stack, (5) after the parent's
  squash merge the retargeted dependent PR is CONFLICTING / DIRTY
  although its branch already contains the parent's head: check that
  main's squash tree equals that head, then resolve every conflict to
  the dependent branch's side. Root cause of the close:
  GitHub auto-closes (does not retarget) dependent PRs when their base
  ref is deleted from outside (`--delete-branch`, `git push --delete`);
  the repository's "Automatically delete head branches" setting and a
  native stack merge retarget instead. `gh pr reopen` then fails with
  "GraphQL: Could not open the pull request" because the base ref no
  longer exists. Fix: recreate the deleted ref via
  `gh api repos/OWNER/REPO/git/refs -f ref='refs/heads/<deleted>' -f sha='<some-sha>'`,
  reopen the PR, retarget its base to your real target (usually main),
  optionally delete the recreated ref again. Hit twice in one session
  on a 3-PR stack (#82 → #71 → #84) because the gh-merge of each PR's
  predecessor cascaded the close to the next.
author: Claude Code
version: 1.5.0
date: 2026-12-22
---

# `gh pr merge --delete-branch` closes (not retargets) dependent PRs

## Problem

You have a stacked PR chain on GitHub:

```
main ←— PR A (base=main,        head=feature/A)
        PR B (base=feature/A,   head=feature/B)
        PR C (base=feature/B,   head=feature/C)
```

You squash-merge PR A with `gh pr merge --delete-branch`. Two things
happen at the GitHub API level:

1. A squash commit lands on `main`.
2. The `feature/A` branch ref is **deleted** on the remote.

You'd expect GitHub to auto-retarget PR B's base to the repo's default
branch (`main`). It does not. Instead:

- **PR B is auto-CLOSED** (state goes to `CLOSED`, not `OPEN`).
- The review history, comments, approvals, and check results stay
  attached to PR B, but it's closed.
- `gh pr reopen B` fails with `GraphQL: Could not open the pull
  request. (reopenPullRequest)` because GitHub can't reopen a PR whose
  `baseRefName` points at a ref that no longer exists on the remote.

The cascade can chain: if you then merge PR B (after reopening), the
same thing happens to PR C, etc.

Still true when re-run on a scratch repository on 2026-12-07
(gh 2.101.0): PR B's timeline shows `base_ref_deleted` and `closed` in
the same second, and no retarget. The PRs were an ordinary chain: no
native stack had been created for them. Upstream tracks it as a
platform bug in cli/cli#14223 (open, blocked on the platform).

## Symptoms

- After `gh pr merge --delete-branch N`, querying a downstream PR M
  whose base was that branch shows:
  ```
  gh pr view M --json state,baseRefName,closed,closedAt
  → {"baseRefName":"feature/A","closed":true,"closedAt":"...","state":"CLOSED"}
  ```
- `gh pr reopen M` returns:
  ```
  GraphQL: Could not open the pull request. (reopenPullRequest)
  ```
- `gh pr edit M --base main` on the closed PR returns:
  ```
  GraphQL: Cannot change the base branch of a closed pull request. (updatePullRequest)
  ```

## Fix

Recreate the deleted base ref temporarily so the PR can be reopened
and retargeted:

```bash
# 1. Get a sensible SHA to point the resurrected branch at. main's tip
#    is fine — the PR's base ref just needs to *exist* for reopen to
#    succeed.
SHA=$(gh api repos/OWNER/REPO/branches/main --jq '.commit.sha')

# 2. Recreate the deleted branch ref at that SHA.
gh api repos/OWNER/REPO/git/refs \
  -f ref="refs/heads/<deleted-branch>" \
  -f sha="$SHA"

# 3. Reopen the dependent PR + retarget to your real base.
gh pr reopen M --repo OWNER/REPO
gh pr edit   M --repo OWNER/REPO --base main

# 4. Verify the PR is back open and pointed at main.
gh pr view M --repo OWNER/REPO --json state,baseRefName,mergeStateStatus,mergeable
# → state=OPEN, baseRefName=main

# 5. (Optional) clean up the resurrected branch — once PR M's base is
#    no longer pointed at it, it can be deleted again safely.
gh api -X DELETE repos/OWNER/REPO/git/refs/heads/<deleted-branch>
```

## Verification

After step 4:

- `state` is `OPEN`.
- `baseRefName` is `main` (or whichever real base you set).
- `mergeStateStatus` is `CLEAN` / `MERGEABLE` only if the dependent PR
  changed no lines that the upstream PR also changed. The upstream PR's
  commits are now in main as one squash commit, which is not an ancestor
  of the dependent branch, so the PR keeps listing those commits and
  their files until you rebase it (2 commits and 2 files, for a
  one-commit PR on a one-commit parent, in the 2026-12-07 re-run). Where
  both PRs edited the same lines, the PR is `CONFLICTING` / `DIRTY`
  instead: see the next section. A version bump in every PR makes that
  certain.
- The PR's review history, comments, and approvals are unchanged from
  before the close.

## The dependent PR is CONFLICTING after the parent's squash merge

However PR B got `main` as its base (the recovery above, retarget-first,
or the repository setting), GitHub can show it `mergeable: CONFLICTING`,
`mergeStateStatus: DIRTY`, although B's branch already contains A's
commits. Main holds A only as one squash commit, which is not an
ancestor of B's branch. The merge base of B and main is therefore the
old main, and each file both PRs touched is merged as "old main to A's
version" against "old main to A's version plus B's edits". Every hunk
where B edited lines that A had also edited conflicts. In a repository
that requires a version bump in every PR, the version line always does:
A set N+1, B set N+2.

When B's branch already contains A's final head (B was stacked on it, or
merged it in), the conflicts need no hand-merging. First check that HEAD
is B's head (a PR stacked on B passes the other checks too), that main
gained nothing but A's squash, and that the squash's tree is A's head:

```bash
git fetch origin
[ "$(git rev-parse HEAD)" = "$(gh pr view <B> --json headRefOid -q .headRefOid)" ] && echo "HEAD is B's head"
git log --oneline "$(git merge-base HEAD origin/main)"..origin/main   # only A's squash commit
git diff --quiet <A-head> origin/main && echo "squash tree is A's head"
git merge-base --is-ancestor <A-head> HEAD && echo "B contains A's head"
```

If the first fails, check out B's head and start again. If any of the
other three fails, stop: main has something B's side lacks, and
taking B's side would drop it. Merge normally and resolve each hunk.
Otherwise take B's side in every conflicted file (where B deleted the
file, that means staging the deletion), and let the tree decide whether
to commit:

```bash
OLD=$(git rev-parse HEAD)
git merge --no-ff --no-commit origin/main
git diff --name-only --diff-filter=U | while read -r f; do
  if git cat-file -e ":2:$f" 2>/dev/null; then
    git checkout --ours -- "$f" && git add -- "$f"
  else
    git rm -q -- "$f"
  fi
done
if git diff --cached --quiet "$OLD"; then
  git commit    # say in the message why every conflict went to this side
  git push origin HEAD:<B-branch>   # not forced: the merge commit goes on top
else
  git merge --abort    # the result is not B's old tree: resolve by hand
fi
```

The merge commit's tree is B's old tree. B keeps its own version, which
is still above main's, and its diff against main is the same, byte for
byte, as its old diff against A. Whoever merges B can check that
independently:

```bash
[ "$(git diff <A-head> <B-old-head> | shasum)" = "$(git diff origin/main <B-new-head> | shasum)" ] && echo "same diff"
```

Seen 2026-12-22 on a two-PR stack in a repository that requires a
version bump in every PR. After A's squash merge and B's retarget, B
showed `CONFLICTING`, and a local merge conflicted in four files: the
version manifest, a catalog that records per-item versions, and two
files both PRs had edited. The three checks held, the merge kept B's
tree, the diff hashes matched, and B's CI checks, including its version
check, passed before it merged.

## Alternative recovery: rebase and reopen as a new PR

The ref-recreation recovery above preserves the PR number, its review
history, comments and approvals. That is the right choice when any of
those exist.

When the closed PR has **no** review state worth keeping — nobody had
reviewed or commented yet — it is simpler to rebase onto the real base
and open a fresh PR:

```bash
cd <worktree-on-the-dependent-branch>
git fetch origin
git rebase origin/main        # parent's commits are recognised as
                              # already applied and skipped, because the
                              # parent was squash-merged into main
git diff origin/main --stat   # verify only YOUR change remains
git push --force-with-lease
gh pr create --base main --head <branch> --title ... --body ...
```

The rebase prints `warning: skipped previously applied commit <sha>` for
the parent's commits. That is expected and correct — squash-merging the
parent put an equivalent change in `main`, and git recognises it.

**Verify the diff before opening the PR.** If the rebase did *not* skip
the parent's commits, the new PR will re-propose changes already in
`main`.

Trade-off: you lose the original PR number, so any Jira ticket, commit
message or comment referencing it now points at a closed PR. Update those
references, or use the ref-recreation path instead.

## Which deletions close, and which retarget

Observed on a scratch repository on 2026-12-07 (gh 2.101.0, squash
merges, PR B based on PR A's branch):

| How PR A's branch goes away | PR B |
|---|---|
| `gh pr merge A --delete-branch` | closed |
| `gh pr merge A`, then `git push origin --delete <A's branch>` | closed |
| `gh pr merge A` with the repository setting "Automatically delete head branches" on | retargeted, stays open (timeline: `automatic_base_change_succeeded`) |
| A and B linked as a native GitHub stack, A merged through the stack merge | retargeted and rebased, stays open; deleting A's branch later changes nothing |

In these runs the close came whenever the ref was deleted from outside,
by `gh` or by `git push`. When GitHub deleted the branch itself as part
of the merge, it retargeted. Two things were not tried: the web UI's
**Delete branch** button on a merged PR, and row three with A based on
a branch other than the default one (the new base was the default
branch, which was also A's base).

## Prevention

Three ways. The first is the least work.

**1. Let GitHub delete the branch.** Turn the repository setting on once
(it needs admin rights and applies to every PR in the repository), and
stop passing `--delete-branch`:

```bash
gh api -X PATCH repos/OWNER/REPO -F delete_branch_on_merge=true
gh pr merge A --repo OWNER/REPO --squash
```

PR B is retargeted and stays open. After a squash merge it still lists
A's commits until you rebase it.

**2. Link the chain as a native GitHub stack.** GitHub then retargets
*and rebases* the next PR when the one below it merges. The price is
that the ordinary commands stop working on those PRs: see "If the chain
is a native GitHub stack" below.

**3. Retarget first.** Where neither is available, pre-emptively
retarget downstream PRs **before** merging the upstream PR with
`--delete-branch`:

```bash
# Before merging PR A:
gh pr edit B --repo OWNER/REPO --base main
gh pr edit C --repo OWNER/REPO --base main  # if C exists too

# Then safe to:
gh pr merge A --repo OWNER/REPO --squash --delete-branch
```

This way the dependent PRs are already pointed at `main` when their
old base disappears, GitHub has nothing to close them over, and the
review state continues seamlessly.

For long chains, retarget the *whole* downstream chain to `main` up
front, then squash-merge the top of the stack normally. Downstream
PRs may need to be rebased onto the new base before they're clean,
which is usually expected on a stacked workflow anyway.

## If the chain is a native GitHub stack

PRs linked through GitHub's stacked pull requests feature (the "Create
stack" offer in the UI, `gh stack`, or the Stacks REST API) refuse both
commands of the retarget-first recipe. Observed 2026-12-07, gh 2.101.0:

```
$ gh pr edit B --base main
GraphQL: Cannot change the base branch because the pull request is part of a stack. (updatePullRequest)

$ gh pr merge A --squash --delete-branch
GraphQL: This pull request is part of a stack and must be merged using the asynchronous merge REST API. For more information, see https://docs.github.com/rest/pulls/pulls#merge-a-pull-request-asynchronously (mergePullRequest)
```

The legacy REST merge (`PUT .../pulls/N/merge`) answers 403 with
`Merging stacked PRs via this endpoint is not supported.`

To tell whether a PR is in a stack (the `stack` key is absent on an
ordinary PR):

```bash
gh api repos/OWNER/REPO/pulls/N --jq '.stack // "not in a stack"'
```

Then do one of two things.

- **Merge it as a stack.** Nothing needs retargeting and nothing closes:

  ```bash
  gh api -X PUT repos/OWNER/REPO/pulls/N/merge-async \
      -f merge_method=squash -f merge_action=direct_merge
  # 202 with .details.uuid. Poll until .status is no longer "pending":
  gh api repos/OWNER/REPO/pulls/N/merge-async/<uuid>
  ```

  PR N **and every unmerged PR below it** land on the stack's trunk, and
  the next PR up is retargeted and rebased. Merging an upper PR
  therefore merges the ones under it too. Use squash;
  `multi-phase-feature-pr-worktrees` has the merge-commit caveat.
- **Or dissolve the stack** and use the ordinary commands again:

  ```bash
  gh api -X POST repos/OWNER/REPO/stacks/<stack-number>/unstack
  ```

  `<stack-number>` is `.stack.number` from the query above. The PRs keep
  their bases. This was run on a stack with nothing merged; the
  documentation says merged or queued PRs stay in the stack.

## Why this is non-obvious

- The `gh` CLI gives no warning that the merge will cascade-close
  downstream PRs.
- GitHub's web UI shows a small banner on the closed PR pointing at
  the original base branch, but it doesn't link to a recovery path.
- Many people expect "auto-retarget to default branch" because that's
  the behavior some other forges (GitLab, Bitbucket) implement.
- The error from `gh pr reopen` (`Could not open the pull request`)
  doesn't explain the root cause — you have to know to check whether
  the base ref still exists on the remote.

## Notes

- The exact same cascade applies to manual branch deletion via
  `gh api -X DELETE repos/OWNER/REPO/git/refs/heads/X` or
  `git push origin --delete X`. It does not apply when GitHub removes
  the branch itself through the "Automatically delete head branches"
  setting: that retargets (table above).
- It also applies to PRs from forks if the upstream fork branch is
  deleted, though those rarely sit in a stacked configuration.
- The resurrected ref doesn't have to point at the original SHA; any
  reachable commit works for `gh pr reopen` to succeed. We use
  `main`'s tip because it's stable and won't break anything.
- If you don't care about the dependent PR's review history (no
  approvals, no inline comments worth preserving), it's cleaner to
  let it stay closed and open a fresh PR from the same head branch
  against the correct base. The recovery procedure above is for when
  you *do* want the history.

## References

- cli/cli#14223, "gh pr merge --squash --delete-branch: dependent PR
  closed instead of auto-retargeted to merged PR's base":
  https://github.com/cli/cli/issues/14223
- Stacks REST API: https://docs.github.com/en/rest/pulls/stacks
- Asynchronous merge:
  https://docs.github.com/en/rest/pulls/pulls#merge-a-pull-request-asynchronously

## Related

- `multi-phase-feature-pr-worktrees` — the stack this failure happens to: each
  phase is a PR based on the previous one's branch, which is what makes a
  `--delete-branch` merge cascade. It also says when a native GitHub stack
  fits that workflow and when it does not.
- `git-simulate-sequential-merges` — deciding the merge order of a queue before
  merging any of it, which is how you find out a stack exists in the first
  place.
- `git-pr-merge-unblock` — the other half of "the PR will not merge": states
  with no error message, as opposed to this skill's state where the merge
  succeeded and closed something else.

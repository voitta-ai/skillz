---
name: gh-pr-edit-projects-classic-rest-fallback
description: |
  Get past `gh pr edit` failing with "GraphQL: Projects (classic) is being
  deprecated in favor of the new Projects experience ...
  (repository.pullRequest.projectCards)". Use when: (1) `gh pr edit --base`,
  `--body`, `--body-file` or `--title` exits non-zero with that error and the
  PR is unchanged, (2) a chained `gh pr edit ... && gh pr merge ...` stops at
  the edit, (3) you are retargeting stacked PRs to the default branch after
  merging the bottom one and the retarget fails. Cause: older gh releases
  query the removed `projectCards` field on the edit path. Fix: upgrade gh,
  or make the same change through the REST API with `gh api -X PATCH
  repos/<owner>/<repo>/pulls/<n>`, which never touches `projectCards`.
author: Claude Code
version: 1.0.0
date: 2026-12-09
source: https://github.com/voitta-ai/skillz
source_file: skills/gh-pr-edit-projects-classic-rest-fallback/SKILL.md
---

# `gh pr edit` fails on the Projects (classic) deprecation: use REST

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/gh-pr-edit-projects-classic-rest-fallback/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

## Problem

GitHub removed the Projects (classic) GraphQL fields. Older `gh` builds
still ask for `projectCards` when they load a PR for editing, so the query
fails before any mutation is sent:

```
$ gh pr edit 12 --base main
GraphQL: Projects (classic) is being deprecated in favor of the new Projects experience, see: https://github.blog/changelog/2024-05-23-sunset-notice-projects-classic/. (repository.pullRequest.projectCards)
$ echo $?
1
```

The PR is not changed. The error names projects, so it reads as if you passed
a project flag; you did not, and the base, body or title you asked for is
simply not applied.

Observed 2026-12-09 with gh 2.72.0 on github.com, on `gh pr edit --base`.
In the same session `gh pr create` and `gh pr merge` worked. Upstream
reports show the same error on `gh pr edit --body`/`--body-file` and on a
bare interactive `gh pr edit` (field path
`repository.pullRequests.nodes.0.projectCards`), and on `gh issue view`
(`repository.issue.projectCards`) for older versions; those were not
reproduced here.

## Context / Trigger conditions

- Any `gh pr edit` invocation printing the message above, with
  `(repository.pullRequest.projectCards)` or
  `(repository.pullRequests.nodes.0.projectCards)` at the end.
- A chain such as `gh pr edit B --base main && gh pr merge B` where the
  merge "also fails": it never ran, because `&&` stopped at the edit. Do not
  conclude that `gh pr merge` is broken; run it on its own.
- Stacked PRs: after the bottom PR merges, the next one must be retargeted
  to the default branch before it can merge, and `gh pr edit --base` is the
  natural command for that.

## Solution

**1. Check the version.** `gh --version`. Per the gh release notes (not
re-tested here):

- v2.73.0 (2025-05-19) added feature detection for Projects (classic) on
  `pr view` and `pr edit` (cli/cli#10821, cli/cli#10942), so it stops
  requesting `projectCards` on hosts that no longer support it.
- v2.82.0 was still reported failing on `pr edit` (cli/cli#11983); v2.82.1
  (2025-10-22) says it fixes `gh pr edit` not detecting the deprecation
  (cli/cli#11987).

So upgrading to **2.82.1 or later** is likely to fix it. Distribution
packages (Debian, Ubuntu) can lag far behind; use gh's own package source
or Homebrew. Later reports of the same error (cli/cli#14598, Oct 2026) were
closed without a version, so a recurrence on a current build is
unconfirmed either way.

**2. If you cannot upgrade now, make the change through REST.** `gh api`
uses the REST endpoint, which has no `projectCards` in it:

```bash
# Retarget the base branch
gh api -X PATCH repos/<owner>/<repo>/pulls/<n> -f base=<branch>

# Replace the body; reading it from a file avoids shell quoting
gh api -X PATCH repos/<owner>/<repo>/pulls/<n> -F body=@<file>

# Change the title
gh api -X PATCH repos/<owner>/<repo>/pulls/<n> -f title='<title>'
```

`-F key=@file` reads the value from the file. `-f` sends the literal string.

`gh pr merge` was not affected in the observed session, so keep using it.
Do not swap it for the REST merge endpoint: that endpoint cannot add a PR to
a merge queue, which `gh pr merge` can.

## Verification

```bash
gh api repos/<owner>/<repo>/pulls/<n> --jq '{base: .base.ref, title, state}'
```

`base` should be the branch you set. For a body edit, compare
`--jq .body` against the file. The PATCH itself returns the updated PR
object, so a non-error response with the new `base.ref` is already the
confirmation.

## Example

Stacked PRs A (base `main`) and B (base A's branch). A has merged.

```bash
gh pr edit B --base main && gh pr merge B --merge
# GraphQL: Projects (classic) is being deprecated ... (repository.pullRequest.projectCards)
# exit 1; B still based on A's branch; merge never ran

[ "$(gh api -X PATCH repos/<owner>/<repo>/pulls/B -f base=main --jq .base.ref)" = main ] \
  && gh pr merge B --repo <owner>/<repo> --merge
```

Keep the merge gated on the retarget, as the failing `&&` line was. Run
as two separate commands, a rejected PATCH leaves B on A's branch and the
merge still goes ahead, into A's branch instead of `main`.

## Notes

- The REST PATCH changes only the fields you send. Leave out `body` and the
  body is untouched.
- `gh api` needs `repos/<owner>/<repo>`; it does not infer the repository
  from the current directory the way `gh pr edit` does.
- Retargeting a stacked PR whose old base was deleted is a different
  failure (the PR is already closed); see
  `gh-pr-merge-delete-branch-closes-dependent-pr`.

## References

- Sunset notice: https://github.blog/changelog/2024-05-23-sunset-notice-projects-classic/
- gh v2.73.0 release notes: https://github.com/cli/cli/releases/tag/v2.73.0
- gh v2.82.1 release notes: https://github.com/cli/cli/releases/tag/v2.82.1
- cli/cli#11983, `gh pr edit` failing without project flags:
  https://github.com/cli/cli/issues/11983
- Update a pull request (REST):
  https://docs.github.com/en/rest/pulls/pulls#update-a-pull-request

## Related

- `gh-pr-merge-delete-branch-closes-dependent-pr` - the stacked-PR workflow
  where the retarget is needed, and what happens if the bottom PR's branch
  is deleted before the retarget.

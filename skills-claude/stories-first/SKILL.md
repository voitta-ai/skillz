---
name: stories-first
description: |
  Agree with the product owner on numbered, plain-language examples of what should happen before building, put each number in the name of its test, and list the examples that no test mentions. Ships a story template, a text for the agent's instructions, a guide for people, and a check script for Playwright. Use when:
  (1) someone asks to set up "stories first" or user stories with acceptance examples in a repository;
  (2) a project has a `stories/` folder with numbered examples (`LN2.2`) and you are about to change what a person can do in the product;
  (3) all tests pass, but nobody can say which agreed rules they cover;
  (4) a person who is not a developer must approve what an agent will build.
  Not for refactoring, or for fixes that change no rule.
author: Claude Code
version: 1.0.0
date: 2026-12-29
source: https://github.com/voitta-ai/skillz
source_file: skills/stories-first/SKILL.md
---

# Stories first

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/stories-first/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

For people, there is a [guide](./GUIDE.md) with an example story, the roles and the setup.
Point them to it instead of explaining the method yourself.

## Problem

An agent can write a feature and its tests in one go, and all of them pass. That shows that
the code does what the agent thought was meant. In a
[measured comparison](https://github.com/voitta-ai/skillz/blob/master/.out-of-scope/agent-written-tests.md),
checks that an agent wrote before its own implementation only confirmed its reading of the
task, and let through as many hidden defects as no checks.

The missing part is an expected result that a person agreed to beforehand, and a way to see
which of those have no test. This skill supplies both. It does not replace independent review.

## Set it up in a repository

Only when the user asks for it. It changes how the team works.

1. Copy [`TEMPLATE.md`](./TEMPLATE.md) to `stories/TEMPLATE.md`, and
   [`scripts/story-check.mjs`](./scripts/story-check.mjs) to the repository's root.
2. Add the text of [`agent-instructions.md`](./agent-instructions.md) to the file that the
   project's agents read (`CLAUDE.md`, `AGENTS.md`). Leave other rules there as they are, and
   tell the user when one contradicts it.
3. Ask which feature they are about to change, and write that one page. Don't write pages for
   the whole product.

Without Playwright, replace the part of the script that asks for its list. The rest stays.

## Change a feature

1. **Write the story first.** Find the feature's page or start one from the template. Take the
   next free number. A number never changes and is never used again, even when its story is
   dropped. Write each rule in one place, and link to it from elsewhere.
2. **Look for situations that nobody wrote down.** For anything with turns, deadlines or two
   people after the same thing, list the situations and check that each one has an example.
3. **Compare it with every other story,** also on open branches. Two stories conflict when both
   can't be true for the same person at the same moment. Object to each step that asks for an
   account, information, money or time too early. Put both under "Questions". Never pick a side
   yourself.
4. **Get the wording approved.** Show the product owner only what changed, in plain words, with
   the conflicts. Build nothing before they say yes. Then put the date after "Confirmed:". An
   answer to one question is not an approval of the page.
5. **Build it with its tests,** in the same pull request. The number goes in the test's name:
   `test("LN2.2 a book someone waits for can't be renewed", ...)`. Take the expected result from
   the story, never from the code.
6. **Break the important rules on purpose.** For money, privacy and who may do what: break the
   rule in a throwaway copy and run its test. One test must fail, and because of that rule. If
   the code runs in the browser, build again after the change, or nothing is broken and
   everything passes. Never commit the broken version.
7. **List the gaps:** commit, then `git fetch && node story-check.mjs`. Put what is left in the
   pull request.
8. **Leave "Done" to the product owner.** Set it only after they have tried it by hand.

Mark an example "(by hand)" only when no test can show it, such as a real card or a real email.
A test that is hard to write is still a missing test.

## Read the script's output

| Line | Meaning | Do |
|---|---|---|
| `No test:` | An example of a story that is built or done is in no test's name. Skipped tests don't count. | Write the test, or report the gap |
| `No example:` | A test names a number that is on no page | Fix the test's name, or find out who removed the example |
| `Used twice:` | One number stands for two examples | Give the newer one the next free number |
| `Two stories:` | A branch uses the same story number under another name | Renumber the one that isn't merged. If it was only renamed, ignore it |

It is a list of gaps and never a score. Don't make it block merges: a target invites tests with
the right number and nothing in them. It exits with 0 also when there are gaps.

## Page format

The recorder of the [Voitta browser extension](https://github.com/voitta-ai/voitta-bookmarklet)
reads the same pages, so that a person can pick an example and record a test by hand. The format
it needs is described in
[its plugin's documentation](https://github.com/voitta-ai/voitta-bookmarklet/blob/master/plugins/test-stories/docs/test-stories.md#page-format).
Keep to it when you change the template.

## Verification

The setup works when `node story-check.mjs` prints `No test:` for an example that you know has
none, and stops printing it once a test carries its number.

## Notes

- Not measured: whether approved examples catch more defects than an agent's own. The method is
  days old, has been used on one project, and no story there has gone through all the steps yet.
- The template and the script were tried only on a small made-up library.
- The idea is not new. [Cucumber](https://github.com/cucumber/cucumber) ties tests to written
  examples, and [OpenFastTrace](https://github.com/itsallcode/openfasttrace) links numbered
  requirements to code and tests. Prefer them where a team already uses one.

## Related

- `codex-adversarial-pr-review` - an independent review of the change, which this does not replace.
- `work-on-pr` - the loop for the pull request, once the story is approved and built.

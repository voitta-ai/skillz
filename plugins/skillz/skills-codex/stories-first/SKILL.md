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
version: 1.1.1
date: 2026-12-30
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

1. Copy [`TEMPLATE.md`](./TEMPLATE.md) to `stories/TEMPLATE.md`. Don't copy the rest of this skill:
   see "Use it by reference".
2. Add the text of [`agent-instructions.md`](./agent-instructions.md) to the file that the
   project's agents read (`CLAUDE.md`, `AGENTS.md`). Leave other rules there as they are, and
   tell the user when one contradicts it.
3. Add what only this project knows: who the product owner is, where findings are sent, and the
   folder, if it isn't `stories`.
4. Ask which feature they are about to change, and write that one page. Don't write pages for
   the whole product.
5. Offer [`pull-request-check.yml`](./pull-request-check.yml). It fails when a pull request names
   no story and doesn't say why. Add it only when they want it.

Without Playwright, replace the part of the script that asks for its list. The rest stays.

### Use it by reference

The project keeps its own stories, names and places. The method and the scripts stay here, and the
project points to one release of them:

- The link in its instructions and the address in its workflow name a release, such as `v1.292.1`,
  never `master`. Its rules then change only when someone changes that number in a pull request.
- When the project has an older copy of a script, ask to remove it, or agents will run that one.
- To have the skill itself at that release, run this in the project and commit
  `.claude/settings.json`:

  ```bash
  claude plugin marketplace add voitta-ai/skillz@v1.292.1 --scope project
  claude plugin install stories-first@skillz --scope project
  ```

  Claude Code's cloud sessions
  [don't add a marketplace](https://code.claude.com/docs/en/cloud-environments.md#what-carries-over-from-your-setup)
  that a repository declares. There the link does the work.

## Change a feature

This is for a new story and for every change to one.

1. **Write the story first.** Find the feature's page or start one from the template. Take the
   next free number. A number never changes and is never used again, even when its story is
   dropped. Write each rule in one place, and link to it from elsewhere.
2. **Look for situations that nobody wrote down.** For anything with turns, deadlines or two
   people after the same thing, list the situations and check that each one has an example. Then
   run [Alloy](./ALLOY.md) on it. When something on the page goes through three or more states,
   draw its map, or update it (see "Maps"), and run the script of step 7 for its arrows. A
   situation without a rule goes under "Questions".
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
7. **List the gaps:** commit, then `git fetch` and run
   [`scripts/story-check.mjs`](./scripts/story-check.mjs) in the project's folder, with the
   stories' folder if it isn't `stories`. Put what is left in the pull request, and a line that
   names the stories: `Stories: LN2`, or `Stories: none, only moves files`.
8. **Leave "Done" to the product owner.** Set it only after they have tried it by hand.

Mark an example "(by hand)" only when no test can show it, such as a real card or a real email.
A test that is hard to write is still a missing test.

## Maps

A map is a Mermaid state diagram on the story's page. GitHub draws it, so there is no picture to
keep up to date. Put the example's number on every arrow:

````md
```mermaid
stateDiagram-v2
  [*] --> Shelf
  Shelf --> Promised: HD1.1 promised to a member
  Promised --> Counts: HD1.2 card checked
  Counts --> Taken: HD1.4 taken
  Taken --> Shelf: brought back
```
````

The arrow from the start needs none. Draw what the product does or will do, also where no example
says it. Here that is the last arrow. An arrow without a number is a question for the product
owner, not a reason to leave it out. When nobody knows where it leads, let it end in "Unclear".

## Read the script's output

| Line | Meaning | Do |
|---|---|---|
| `No test:` | An example of a story that is built or done is in no test's name. Skipped tests don't count. | Write the test, or report the gap |
| `No example:` | A test names a number that is on no page | Fix the test's name, or find out who removed the example |
| `Arrow:` | A map has an arrow without an example, or with a number that is on no page | Ask what should happen there, and write the example |
| `Used twice:` | One number stands for two examples | Give the newer one the next free number |
| `Two stories:` | A branch uses the same story number under another name | Renumber the one that isn't merged. If it was only renamed, ignore it |

It is a list of gaps and never a score. Don't make it block merges: a target invites tests with
the right number and nothing in them. It exits with 0 also when there are gaps. The check from
`pull-request-check.yml` is different: it can block, but only asks for a story's number or a reason.

## Page format

The recorder of the [Voitta browser extension](https://github.com/voitta-ai/voitta-bookmarklet)
reads the same pages, so that a person can pick an example and record a test by hand. The format
it needs is described in
[its plugin's documentation](https://github.com/voitta-ai/voitta-bookmarklet/blob/master/plugins/test-stories/docs/test-stories.md#page-format).
Keep to it when you change the template.

## Verification

The setup works when `story-check.mjs` prints `No test:` for an example that you know has
none, and stops printing it once a test carries its number.

## Notes

- Not measured: whether approved examples catch more defects than an agent's own. The method is
  days old, has been used on one project, and no story there has gone through all the steps yet.
- The template, the scripts and the maps were tried only on a small made-up library. The pull
  request check was tried on the descriptions of one project's last 40 pull requests, not yet on
  a live one.
- Alloy adds to careful reading and doesn't replace it. How often it pays is not measured.
- The idea is not new. [Cucumber](https://github.com/cucumber/cucumber) ties tests to written
  examples, and [OpenFastTrace](https://github.com/itsallcode/openfasttrace) links numbered
  requirements to code and tests. Prefer them where a team already uses one.

## Related

- `codex-adversarial-pr-review` - an independent review of the change, which this does not replace.
- `work-on-pr` - the loop for the pull request, once the story is approved and built.

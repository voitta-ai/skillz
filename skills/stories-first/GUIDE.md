# Stories first: a guide

A way to work with coding agents so that "done" means something you can check. You
write down what should happen, in plain words and with numbers. The agent builds from
that, and puts the numbers into its tests. A small program shows what has no test yet.

You need a project in a Git repository, a coding agent, and one person who decides what
the product does. The program needs Node and Playwright. The method doesn't.

## What a story looks like

A made-up one, for a library:

```md
### LN2. Renew a loan

**As a** member, **I can** renew a book I have, **so that** I can finish it.

*Status: Built. Confirmed: 2026-12-20.*

*Asks for:* nothing. The member is already signed in.

What should happen
- **LN2.1** When nobody is waiting for the book, then it is due 14 days later.
- **LN2.2** When someone is waiting for the book, then it can't be renewed, and the page
  says why.
- **LN2.3** When the loan is already late, then it can't be renewed.
- **LN2.4** (by hand) When it is renewed, then the member gets an email.
```

## Who does what

| Who | Does |
| --- | --- |
| The product owner | Says what they want, approves the wording, tries the result |
| The agent | Writes the story, looks for conflicts, builds it, tests it |
| The technical lead | Answers technical questions, so that the product owner never has to |

In a small team, the first and the last can be the same person.

## The seven steps

1. **Say what you want.** Speaking is fine.
2. **The agent writes the story,** on the page of that feature, from the
   [template](./TEMPLATE.md). When there are turns, time limits or people after the same
   thing, it also looks for situations that nobody wrote down, [with Alloy](./ALLOY.md), and
   shows you the steps to each problem as a picture.
3. **The agent compares it with every other story,** also on branches that aren't merged.
   Two stories conflict when both can't be true for the same person at the same moment. It
   also objects to every step that asks for an account, information, money or time too early.
4. **The product owner approves the wording.** They see only what changed, with the
   conflicts and objections. Nothing is built before that.
5. **The agent builds it,** with tests that have the example's number in their name.
6. **The agent breaks each important rule on purpose,** and checks that a test notices.
7. **The product owner tries it by hand.** Then it is done.

Small fixes that change no rule need none of this. When something is on fire, put it out
first, and write the story right after.

## Set it up

With this skill installed, tell your agent: "Set up stories first in this project." Or do it
yourself:

1. Make a folder `stories` in your project, and save the [template](./TEMPLATE.md) there.
2. To run the program yourself, get [`story-check.mjs`](./scripts/story-check.mjs) and start it
   in the project's main folder. Your agent takes it from this skill, so it needs no copy.
3. Add [this text](./agent-instructions.md) to your agent's instructions, such as `CLAUDE.md`
   or `AGENTS.md`. Its last line points to one release of this guide, so your rules change only
   when you change that number.
4. Begin with one feature that you are about to change anyway. Don't write pages for
   everything.

In the template, `XX` stands for one to three letters of your choice for each feature, such
as `LN` for loans. The status is one of:

- **Planned:** not built. It needs no tests yet.
- **Built:** in the product, but not done.
- **Done:** approved, every example has a test, and tried by hand.
- **Dropped:** kept for the record. Its numbers stay taken.

## What the program tells you

On the made-up library it prints:

```
No test:     LN2.3 When the loan is already late, then it can't be renewed.
Two stories: LN4 is "Report a lost book" (HEAD) and "Pay a fine" (origin/fines)
```

Treat this as a list of gaps, not as a grade. It shows that a test exists, not that the test
is good. Step 6 is for that.

It compares what is committed on other branches with what is committed on yours, so commit
first. A story that was only renamed shows up as two stories too. If you test with something
other than Playwright, replace the part that asks for its list. The rest stays.

## A map of what can happen

When something goes through three or more states, the agent draws a map on the story's page:

```mermaid
stateDiagram-v2
  [*] --> Shelf
  Shelf --> Promised: HD1.1 promised to a member
  Promised --> Counts: HD1.2 card checked
  Counts --> Taken: HD1.4 taken
  Taken --> Shelf: brought back
```

Look for the arrow without a number. Nobody said what should happen when the book comes back while
someone else waits. The program lists it:

```
Arrow:       Taken --> Shelf: brought back has no example (holds.md)
```

## Trying it by hand, with a recorder

The [Voitta browser extension](https://github.com/voitta-ai/voitta-bookmarklet) can record
step 7. It notes the steps, takes pictures, and lets you mark what passed. With a running
Voitta backend it also reads your stories from GitHub, so you pick `LN2.2` from a list, and
it drafts a comment with the result for the story's issue. Enter `stories` as the folder.
[Its guide](https://github.com/voitta-ai/voitta-bookmarklet/blob/master/docs/10-test-recorder.md)
has the setup, with pictures.

Use demo accounts, and look at the pictures before you share them. It paints over filled-in
fields, but not yet the ones inside web components.

## What is not proven yet

The method is days old and has been used on one project. No story there has gone through all
seven steps yet. The template and the program were made for this guide, and tried only on the
made-up library, and so were the maps and the Alloy step. If something in it gets in your way, please say so in the
[Discussions](https://github.com/orgs/voitta-ai/discussions).

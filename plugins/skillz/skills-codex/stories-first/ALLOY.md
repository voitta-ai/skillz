# Find the situations that nobody wrote down

[Alloy](https://alloytools.org/) is a free tool. It gets the rules as a small model, tries every
combination up to a size you choose, and shows the steps that lead to trouble. The page stays the
source, never the model.

## When

| The rules are about | Use |
|---|---|
| Turns, time limits, or several people after the same thing | Read first, then Alloy, before the wording is approved |
| Who may see or do what | A table: a row for each situation, a column for each kind of person |
| Wording, friction, the law, somebody else's service | A person |

Run it for a story of the first kind when it is new or its rules change. Not on every pull request.

## How

1. Read the page, and every other page that changes the same thing. List the contradictions and
   gaps you see before you model anything. Most of them show up here.
2. Write the rules in Alloy 6, with the example's number beside each line. Mark what you had to
   assume. Keep the model out of the repository, unless the user wants it there.
3. First let `run` show that the normal case can happen. A model that allows nothing also finds
   nothing. Then let `check` look for what must never happen: a state that nobody can leave, or
   someone who never gets the turn that a rule promises. It only looks for what you ask. Keep the
   model small: with `for 3 but 7 steps` it answers in seconds, with more it can take minutes.
4. For each problem, go back to the text. It is real, already handled on a page, or a mistake in
   the model. Report only the real ones.
5. Draw the steps, and put each real problem under "Questions" with a suggested rule. Don't decide it.
6. Change the model to the suggested rule and run it again, every `run` too. A rule can also pass
   because the normal case can't happen any more. Say so when the rule doesn't help.

Finding nothing proves nothing.

## An example

A made-up library. Read it twice; it looks fine:

- **HD1.1** The librarian can promise a book to a member, as long as nobody else's promise counts.
- **HD1.2** A promise counts once the member's card has been checked. That can take days.
- **HD1.3** While a promise counts, everyone else has to wait.
- **HD1.4** A member whose promise counts takes the book, unless they have to wait.

[`examples/hold.als`](./examples/hold.als) holds these rules. It needs Java and
[one file](https://github.com/AlloyTools/org.alloytools.alloy/releases/tag/v6.2.0). From the
folder of this skill:

```bash
java -jar org.alloytools.alloy.dist.jar exec -f -t text -o /tmp/hold examples/hold.als
node scripts/alloy-steps.mjs /tmp/hold/someoneCanTakeIt-solution-0.txt examples/hold.names.json > /tmp/hold.mmd
```

| | `SAT` | `UNSAT` |
|---|---|---|
| `run` | The case can happen. Good | It can't happen. The model or a rule is too strict |
| `check` | Alloy found a way to break it | It found none, up to this size |

The second command turns the way it found into a picture:

```mermaid
flowchart TB
  s0["1. The book is on the shelf"]
  s1["2. The librarian promises it to Ann (HD1.1)"]
  s0 --> s1
  s2["3. Ben's card is checked (HD1.2)"]
  s1 --> s2
  s3["4. The librarian promises it to Ben (HD1.1)"]
  s2 --> s3
  s4["5. Ann's card is checked (HD1.2)"]
  s3 --> s4
  s4 --> stuck["Both promises count, so each has to wait for the other (HD1.3). Nobody can take the book."]
  style stuck fill:#fde8e6,stroke:#c9342a,color:#9c1c12
```

[`examples/hold.names.json`](./examples/hold.names.json) has the words. `"Member$0"` is the name of
one thing in the model. `"+Promised"` is what to say when something enters that set, and
`"-Promised"` when it leaves; `{0}` is who. For a field of a signature write `"+Loan.due"`, where
`{0}` is the loan and `{1}` the value. An empty text hides a change. One without words is shown raw.
In a step, the changes come in the order of this file.

- **Write the names again for each solution.** Alloy numbers things anew every time, so an old file
  can tell a wrong story without an error. Compare the picture with the solution before you show it.
- What never changes is not in the picture. When the reader needs it, put it into the words.

## Tell the product owner

Plain words, no Alloy, and only what they have to decide:

> **HD1 can get stuck. Nothing is built until you decide.**
> Ann is promised the book. Before her card is checked, Ben is promised it too. Once both cards are
> checked, each has to wait for the other, and nobody can take it (HD1.1 to HD1.4).
> *Suggested:* the last member who was promised the book gets it.

For a new or changed story this comes after what changed. Add the picture to the message, not to
the page. For a place that doesn't draw Mermaid, such as Slack, make a file of it:

```bash
npx -y -p @mermaid-js/mermaid-cli mmdc -i /tmp/hold.mmd -o /tmp/hold.png -s 2
```

Send it only where the project's instructions say. When they name no place, show it to the user.

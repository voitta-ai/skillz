---
name: leaked-api-key-post-exposure-triage
description: |
  Decide what a publicly exposed API key still needs, after the fact: is it
  still live, from when to when could a stranger use it, and did anyone but
  its owner use it. Use when: (1) a secret scanning alert or scanner hit names
  a provider key in a public repository and someone asks "do we really need to
  rotate"; (2) a validity probe returns 401 and you must tell "revoked" from
  "my probe cannot pass"; (3) the provider shows usage after the commit and
  you must say whose it was; (4) you are closing the alert and need the
  resolution and the evidence. Covers probe controls, matching a key to its
  dashboard row without printing it, the exposure window from the repository
  activity list and events, provider-side revocation, usage attribution for
  LLM keys by input-token continuity and cached prompt tokens, and
  aggregate-versus-log cross-checks.
author: Claude Code
version: 1.0.0
date: 2026-12-26
source: https://github.com/voitta-ai/skillz
source_file: skills/leaked-api-key-post-exposure-triage/SKILL.md
---

# Leaked API key: post-exposure triage

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/leaked-api-key-post-exposure-triage/SKILL.md`).
> Updates go through the repo's worktree + PR workflow.

## Problem

A key was committed to a public repository. While the key may be live, the
answer is fixed: disable it first, then investigate. But the question often
arrives late, for example when an old alert surfaces weeks after the push.
Then three facts decide what is left to do, and the alert carries none of them:

1. Is the key still live? The alert's `validity` is often `unknown`.
2. From when to when could a stranger use it? The commit date and the alert's
   `created_at` are both wrong answers.
3. Did anyone but the owner use it in that window?

## Context / Trigger Conditions

- An open secret scanning alert for a provider key, `publicly_leaked: true`,
  and the owner doubts that rotation is still needed.
- A probe with the key returns 401 and you are about to write "the key is dead".
- The provider's usage page shows requests after the commit date.
- Only the owner's own keys, and only at the owner's request. A probe is a use
  of the credential.

## Solution

### 0. A key that may be live is disabled first

Disabling is reversible at most providers. Do not spend an hour on the steps
below with a working key in public history.

### 1. Handle the key without printing it

Keep it in a shell variable, compare hashes, print only verdicts. Steps 1 to 3
need `k` in one shell. An agent's next tool call is a new shell, so repeat the
extraction at the top of each call that uses `k`.

```bash
fp() { printf '%s' "$1" | shasum -a 256 | cut -c1-12; }
same() { [ -n "$1" ] && [ -n "$2" ] && [ "$(fp "$1")" = "$(fp "$2")" ]; }
k=$(gh api "repos/$OWNER/$REPO/contents/$FILE?ref=$SHA" --jq .content \
      | base64 -d | jq -r "$JQ_PATH_TO_KEY // empty")
[ -n "$k" ] || echo "nothing extracted: fix the fetch before any comparison"
same "$k" "${SOME_ENV_VAR:-}" && echo "same key as SOME_ENV_VAR"
```

A failed fetch and an unset variable both give an empty string, and two empty
strings hash alike. `same` therefore gives no verdict when either side is
empty. `jq -r` prints the string `null` for a missing path; `// empty` turns
that into nothing.

The same comparison over the profile files tells you which local settings hold
the leaked key. `secrets-in-agent-sessions` has the fuller treatment.

### 2. Probe validity, with controls

Send the key to the provider's cheapest read endpoint, as a header read from
stdin so that it is never on a command line. Keep each body and compare the
error messages. The status alone can be the same in every case.

```bash
probe() { printf 'Authorization: Bearer %s\n' "$1" \
  | curl -sS -m 30 -o "$2" -w '%{http_code}\n' -H @- "$URL"; }
if [ -z "$k" ] || [ -z "$MADE_UP_KEY" ]; then echo "k or MADE_UP_KEY is empty: no probe"
elif d=$(mktemp -d); then
  curl -sS -m 30 -o "$d/none" -w '%{http_code}\n' "$URL"   # control: no header
  probe "$MADE_UP_KEY" "$d/fake"                           # control: right shape, cannot exist
  probe "$k" "$d/leaked"
  probe "$KNOWN_GOOD_KEY" "$d/good"                        # positive control
  jq -r '.error.message // "no error"' "$d/none" "$d/fake" "$d/leaked" "$d/good"
  rm -rf "$d"
fi
```

The four statuses print first, then the four messages, in the order of the
calls.

`probe ""` is not the no-header control. It still sends the header and gets an
answer of its own. In a new shell `k` and `MADE_UP_KEY` are both empty, both
get that answer, and that reads as the first row below. So the snippet refuses
to probe without them.

| The leaked key's message | Meaning |
|---|---|
| equals the made-up key's, differs from "no header" | the provider treats the key as nonexistent: revoked, deleted or never valid. A disabled key may answer the same way. The API cannot say which. |
| differs from both controls | go back to step 1 first: what you extracted may not be a key (empty, the string `null`, the wrong field). If it is the key, the provider reports its state separately: read the message. |

Either way, if the known-good key does not return 200, the probe is unproven.
"Every key gets this answer from here" is still possible. Go to step 3. The
positive control is the one that gets skipped, and it can fail: in the run
behind this skill the second key chosen as the control was dead too.

The `jq` line prints messages only, and the bodies are deleted with the
temporary directory. The 200 body of a key-info endpoint can carry a label of
the key, so look at its fields before you print one.

OpenRouter: `GET https://openrouter.ai/api/v1/key`. Every failing case is a
401, and only the message tells them apart:

| Request | `.error.message` |
|---|---|
| no header | `No cookie auth credentials found` |
| header with an empty value, or the word `null` or `undefined` | begins `No API key in the Authorization header` |
| a value that starts with `sk-` without the provider's prefix | begins `Invalid API key: this is not an OpenRouter API key` |
| another value that is not key-shaped, such as `hello-world` | `Missing Authentication header` |
| a made-up key, and a revoked key | `User not found.` |

`printf 'sk-or-v1-%064d' 0` builds a made-up key of the right shape. The
provider's write-up says a disabled key answers 401 as well and does not show
its body, so a disabled key was not placed in this table. Its limits page
documents the 200 body, which has a `label` field.

### 3. Read the provider's own record of the key

Open the provider's key list and find the row. Dashboards show a short suffix
of each key, so match without printing:

```bash
suffix="$SUFFIX_SHOWN_IN_DASHBOARD"
if [ -z "$k" ] || [ -z "$suffix" ]; then echo "key or suffix is empty: no verdict"
else case "$k" in *"$suffix") echo "this row is the leaked key";; *) echo "not this row";; esac
fi
```

An empty suffix matches every key, so the snippet refuses to answer without
both values.

Read three things from the row: a revocation marker with its reason and time,
the last-used time, and the key's lifetime spend.

Providers in GitHub's secret scanning partner program are told about their
keys in public repositories and may revoke them. OpenRouter strikes the row
through and marks it "Revoked key"; the marker's tooltip gives the reason and
the time. In the observed case that time equalled the alert's `created_at` to
the minute, and both were 15 days after the push. That delay is unexplained.
Do not assume revocation at push time: read the timestamp.

### 4. Establish the exposure window

The window starts when the commit became reachable in a public repository.
Two endpoints give the two halves.

When the commit was pushed, from the repository's activity list:

```bash
gh api "repos/$OWNER/$REPO/activity?per_page=100" --paginate \
  --jq '.[] | [.timestamp, .activity_type, .ref,
               (.before // "-")[0:9], (.after // "-")[0:9]] | @tsv' | sort
```

Take the earliest row whose `after` is the leaked commit or a descendant of it
(`git merge-base --is-ancestor "$SHA" "$AFTER"`). This list is not limited to
recent weeks: on a repository seven months old it went back to the first push.

When the repository became public, from its events:

```bash
gh api "repos/$OWNER/$REPO/events?per_page=100" --paginate \
  --jq '.[] | select(.type == "PublicEvent") | .created_at'
```

The events API returns at most 300 events from the past 30 days, and its rows
can lag by 30 seconds to 6 hours. Read it early, and do not take push times
from it: its `CreateEvent` row for a new branch carries no commit.

The start is the later of the two times. For a repository made public more
than 30 days ago the `PublicEvent` row is gone. Then use the push time alone
and say so: the true start cannot be earlier. That case was not exercised
here.

The window ends at the provider's revocation time, or now if the key is live.
Removing the file from the default branch does not end it.

### 5. Attribute the usage inside the window

Pull the provider's request log for the window. Then:

1. **Completeness.** Sum the tokens over the rows you loaded and compare with
   the provider's aggregate for the same window. Log pages load on scroll, so
   a short list looks complete when it is not.
2. **Last use.** Read the last request time. Usage that stops and never
   resumes, while the key stays valid for days, does not look like abuse.
3. **Continuity across the start.** For an LLM key, follow the conversation in
   flight. In an agent loop each request sends the previous request's input
   again, plus what came after it: the reply, a tool result, a user turn. So
   the input count grows in steps of about the previous output plus what was
   appended, and a new conversation shows as a drop to a small count. A series
   that keeps growing this way across the start is one conversation, and it
   began before the key was public. Size alone shows nothing: a stranger can
   send 100K tokens in one request. The steps are approximate: one observed
   step was 649 tokens after an output of 1,065, which was not explained.

   Where the log shows cached prompt tokens, read them for the first request
   after the start. Cache reads repeat a prefix that was sent before. When
   they are far larger than the opening prompt of a fresh conversation, that
   prefix is conversation text, which a stranger does not have.
4. **Fresh conversations after the start.** Compare their opening prompt size
   with the owner's fresh conversations on the same key before the start. An
   agent harness opens with its system prompt and tool definitions, which gives
   a characteristic size. Look for short first prompts as well: none was found
   in the observed case.
5. **Country, app label, model mix** against the pattern before the start.
6. **The owner's other activity** in the same hours, for example pushes.

Points 2 to 6 are consistency, not proof. Dashboards show a country at best,
not an address. Requests that failed before generating tokens are not in token
totals. Say both when you report.

OpenRouter: Activity, Explore takes `from` and `to` in the URL to the minute,
with `dimension=api_key_id`, `subgroup=country|origin|model` and
`granularity=total|day`. Totals with `subgroup=country` honour the minute, and
so does the daily rollup. With `granularity=total`, the view with no subgroup
and the `subgroup=model` view did not: for one key and one URL window they gave
20.6M tokens where the country view and the logs gave 15.1M, and 20.6M is what
the country view returns when the window starts at 00:00 UTC of the same day.
Use the logs or the country view for a window that does not start on a UTC day
boundary. The Logs page takes the same `from` and `to`, and loads 100 rows at
a time. A row opens a detail panel; its `Cached` badge has a tooltip with the
number of cached prompt tokens.

### 6. Close out

- A dead key needs no rotation for safety. Replace it only where something
  still needs a working key, and remove the dead copies that step 1 found.
- A key you disabled yourself in step 0 can be enabled again. Finish step 5,
  then delete or archive it. OpenRouter's write-up says to export the key's
  activity before that, and that both are permanent.
- Resolve the alert with the evidence:

  ```bash
  gh api -X PATCH "repos/$OWNER/$REPO/secret-scanning/alerts/$N" \
    -f state=resolved -f resolution=revoked \
    -f resolution_comment='Revoked by the provider on <UTC time>. The API answers 401. Last use: <UTC time>.'
  ```

  `resolution_comment` cannot be edited or deleted afterwards. Write who
  revoked the key, when, and the last use. Never the key or part of it.
- A dead key in history needs no rewrite.

## Verification

- The made-up key and the leaked key get the same message, "no header" gets a
  different one, and the known-good key gets 200, or the report says that no
  passing control was available.
- The dashboard row matched by suffix shows the revocation and its time.
- The token sum of the loaded log rows equals the aggregate for the window.
- A fresh GET of the alert reads `resolved` and `revoked`.

## Example

One LLM router key, in two commits of a public repository. The alert appeared
15 days after the push, with `validity: unknown`.

- Probe: 401 for the key with the message a made-up key gets, another message
  with no header. The positive control also returned 401, so the probe proved
  nothing.
- Dashboard: the row matched by suffix was marked revoked by the provider for
  exposure on GitHub, at the minute the alert was created.
- Window: from the `branch_creation` row whose `after` was the first leaked
  commit to the revocation, 15 days.
- Usage in the window: 134 requests, all within five hours of the push, none in
  the 14.9 days after. Token sum of the 134 rows equalled the aggregate.
- Attribution: the last request before the push had 137,292 input tokens and
  returned 11,562. The first one after, two minutes after the push, had
  148,912: that sum plus 58. Of those, 135,829 were cached prompt tokens. Two
  fresh conversations opened later at 11K and 14K tokens; the smallest prompt
  on that key earlier in the day was 10K. One country, one app label, and the
  owner was pushing to the repository in the same hours.
- Outcome: no rotation, alert resolved as `revoked`, and two dead keys found in
  a shell profile, one of them the leaked key.

## Notes

- Do not send the key to a third-party "is this key valid" service.
- Build the made-up key when you run the probe, from the provider's prefix and
  a run of zeros. Do not write a key-shaped literal into a file: it has the
  shape that secret scanners look for.
- The dashboard shows local time and the alert shows UTC. Convert before you
  compare.
- A provider that revokes on detection also breaks whatever still used the
  key. Dead copies in profiles and launch environments are the usual leftover.

## References

- [OpenRouter: LLM API Key Leaked? What to Do Now](https://openrouter.ai/blog/tutorials/llm-api-key-leaked/)
- [OpenRouter: Limits](https://openrouter.ai/docs/api_reference/limits)
- [GitHub Docs: Secret scanning for partners](https://docs.github.com/en/code-security/concepts/secret-security/secret-scanning-for-partners)
- [GitHub Docs: List repository activities](https://docs.github.com/en/rest/repos/repos#list-repository-activities)
- [GitHub Docs: REST API endpoints for events](https://docs.github.com/en/rest/activity/events)
- [GitHub Docs: Update a secret scanning alert](https://docs.github.com/en/rest/secret-scanning/secret-scanning#update-a-secret-scanning-alert)

## Related

- `secrets-in-agent-sessions` - working with a credential without writing it
  into the transcript.
- `agent-credential-leak-surfaces` - where copies of a key accumulate locally.
- `git-rewrite-does-not-unpublish-orphaned-commits` - when a live secret in
  history does need more than a rewrite.
- `github-org-security-baseline-rollout` - why old alerts surface when
  scanning is turned on.
- `prevent-committing-secrets` - stopping the commit in the first place.

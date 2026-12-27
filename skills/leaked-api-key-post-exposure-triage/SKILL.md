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
  dashboard row without printing it, the exposure window from repository
  events (30-day limit), provider-side revocation, usage attribution by
  context continuity for LLM keys, and aggregate-versus-log cross-checks.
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

Keep it in a shell variable, compare hashes, print only verdicts.

```bash
fp() { printf '%s' "$1" | shasum -a 256 | cut -c1-12; }
k=$(gh api "repos/$OWNER/$REPO/contents/$FILE?ref=$SHA" --jq .content \
      | base64 -d | jq -r "$JQ_PATH_TO_KEY")
[ "$(fp "$k")" = "$(fp "$SOME_ENV_VAR")" ] && echo "same key as SOME_ENV_VAR"
```

The same comparison over the profile files tells you which local settings hold
the leaked key. `secrets-in-agent-sessions` has the fuller treatment.

### 2. Probe validity, with controls

Send the key to the provider's cheapest read endpoint, as a header read from
stdin so that it is never on a command line.

```bash
probe() { printf 'Authorization: Bearer %s\n' "$1" \
  | curl -sS -m 30 -o "$2" -w '%{http_code}' -H @- "$URL"; }
```

Run it four times: with no header, with a well-formed key that cannot exist,
with the leaked key, and with a key known to work.

| Result | Meaning |
|---|---|
| leaked key answers like the made-up key, and unlike "no header" | the provider treats it as nonexistent: revoked, deleted or never valid. The API cannot say which. |
| the known-good key does not return 200 | the probe is unproven. "Every key gets 401 from here" is still possible. Go to step 3. |

The positive control is the one that gets skipped, and it can fail: in the run
behind this skill the second key chosen as the control was dead too.

OpenRouter: `GET https://openrouter.ai/api/v1/key`. No header gives 401
`No cookie auth credentials found`. A revoked key and a made-up key both give
401 `User not found.`. The provider's write-up shows 200 with limit and usage
for a valid key.

### 3. Read the provider's own record of the key

Open the provider's key list and find the row. Dashboards show a short suffix
of each key, so match without printing:

```bash
case "$k" in *"$SUFFIX_SHOWN_IN_DASHBOARD") echo "this row is the leaked key";; esac
```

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
Repository events give that, to the second:

```bash
gh api "repos/$OWNER/$REPO/events?per_page=100" --paginate \
  --jq '.[] | [.created_at, .type, (.payload.ref // "-"),
               (.payload.before // "-")[0:9], (.payload.head // "-")[0:9]] | @tsv' | sort
```

`PublicEvent` is the repository becoming public, `CreateEvent` the first push
of a branch, `PushEvent` each later push with its `before` and `head`.

The events API returns at most 300 events and only those from the past 30
days. Read it early. After 30 days the start is bounded only by the commit's
committer date (the earliest possible) and whatever you know about when the
repository became public; say so. That fallback was not exercised here.

The window ends at the provider's revocation time, or now if the key is live.
Removing the file from the default branch does not end it.

### 5. Attribute the usage inside the window

Pull the provider's request log for the window. Then:

1. **Completeness.** Sum the tokens over the rows you loaded and compare with
   the provider's aggregate for the same window. Log pages load on scroll, so
   a short list looks complete when it is not.
2. **Last use.** Read the last request time. Usage that stops and never
   resumes, while the key stays valid for days, does not look like abuse.
3. **Continuity across the start.** For an LLM key, take the conversation in
   flight: the input token count of the last request before the start and of
   the first one after. A context of 100K tokens cannot have been built in the
   minutes after publication, so that session is the owner's, continuing.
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
boundary. The Logs page takes the same `from` and `to`, and
loads 100 rows at a time.

### 6. Close out

- A dead key needs no rotation for safety. Replace it only where something
  still needs a working key, and remove the dead copies that step 1 found.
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

- The made-up key and the leaked key get the same answer, "no header" gets a
  different one, and the known-good key gets 200, or the report says that no
  passing control was available.
- The dashboard row matched by suffix shows the revocation and its time.
- The token sum of the loaded log rows equals the aggregate for the window.
- A fresh GET of the alert reads `resolved` and `revoked`.

## Example

One LLM router key, in two commits of a public repository. The alert appeared
15 days after the push, with `validity: unknown`.

- Probe: 401 for the key, the same 401 for a made-up key, another message with
  no header. The positive control also returned 401, so the probe proved nothing.
- Dashboard: the row matched by suffix was marked revoked by the provider for
  exposure on GitHub, at the minute the alert was created.
- Window: first public push to revocation, 15 days.
- Usage in the window: 134 requests, all within five hours of the push, none in
  the 14.9 days after. Token sum of the 134 rows equalled the aggregate.
- Attribution: the session in flight had a 137K-token context one minute before
  the push and 149K two minutes after. Two fresh conversations opened at 11K
  and 14K tokens; the smallest prompt on that key earlier in the day was 10K.
  One country, one app label, and the owner was pushing to the repository in
  the same hours.
- Outcome: no rotation, alert resolved as `revoked`, and two dead keys found in
  a shell profile, one of them the leaked key.

## Notes

- Do not send the key to a third-party "is this key valid" service.
- The dashboard shows local time and the alert shows UTC. Convert before you
  compare.
- A provider that revokes on detection also breaks whatever still used the
  key. Dead copies in profiles and launch environments are the usual leftover.

## References

- [OpenRouter: LLM API Key Leaked? What to Do Now](https://openrouter.ai/blog/tutorials/llm-api-key-leaked/)
- [GitHub Docs: Secret scanning for partners](https://docs.github.com/en/code-security/concepts/secret-security/secret-scanning-for-partners)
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

---
name: prompt-cache-first-call-miss
description: |
  Find and fix the prompt-cache miss on the FIRST model call of every turn in
  a multi-step agent loop, which aggregate cache figures hide. Use when:
  (1) an agent sends Anthropic cache_control markers (directly or via
  litellm's cache_control_injection_points) and the cache-hit share looks
  healthy (70-90%) yet spend is higher than expected; (2) usage records show
  cached tokens, but a turn's first call reads 0 from the cache; (3) the system
  prompt mixes stable text (rules, tool guidance, identity) with per-turn text
  (today's date, who asked, thread history) in one message; (4) you are about to
  "fix caching" and need a before/after measure that would show the fix worked.
  Covers the split-by-step diagnosis, the stable/per-turn system-message split,
  why litellm's role-based injection point is the wrong marker for it, how to
  see the actual request body offline, and what else silently varies the
  "stable" prefix (per-user blocks, tool order).
---

# Prompt cache: the first call of every turn misses

## Problem

An agent loop re-sends the whole prompt on every model call: system prompt,
history, then each tool result. Prompt caching (Anthropic `cache_control`)
makes the repeated prefix cheap. The usual setup marks the system prompt and
the last message, and the aggregate cache-hit share then looks fine.

It hides one miss that repeats on every turn. If the system prompt *starts*
with, or *contains*, anything that changes per turn, the first call of a new
turn matches nothing the previous turn cached. Only calls 2..n within a turn
hit. In one deployment this was 0 of 5.04M first-call prompt tokens, against
92% on later steps. The daily total still read "75-90% cached".

## Trigger conditions

- The cache-hit share per day varies a lot (30% to 93%) with no config change.
  Days with many short (1-2 step) turns score low; days with long tool loops
  score high.
- The system prompt is assembled per turn and begins with a date line, an
  "asked by X" line, or a version/build stamp that changes, or it embeds the
  conversation history.
- Cache markers are injected by role (`{"location": "message", "role":
  "system"}`).

## Diagnosis: split by step index, not by day

Aggregate cached/prompt tokens per call position within a turn. You need
per-call usage records (prompt_tokens, cached tokens, and which turn they
belong to). For litellm, `usage.prompt_tokens_details.cached_tokens` holds
the Anthropic cache read.

```python
first, later = [0, 0], [0, 0]           # [prompt, cached], measured calls only
unknown = [0, 0]                         # calls with no cache figure: [first, later]
for turn in turns:                       # each turn: its calls in order
    for i, call in enumerate(turn.calls):
        if call.cached_tokens is None:   # not reported: unknown, not a miss
            unknown[0 if i == 0 else 1] += 1
            continue
        t = first if i == 0 else later
        t[0] += call.prompt_tokens or 0
        t[1] += call.cached_tokens       # an explicit 0 is a real miss
print("first", first, "later", later, "unknown calls", unknown)
```

A first-call share near 0 while later steps sit near 90% is this miss. Keep
step indices from the whole turn when you skip a call, as above, so a later
call is never promoted to "first". A subscription or non-Anthropic rung may
report no cache figure; counting it as 0 would fake exactly this pattern, so
the snippet leaves it out of both rows and counts it. If a row has no measured
calls, its share is unknown.

## Cause

Anthropic caches a prefix up to each marked breakpoint, in the order
**tools -> system -> messages**. A read needs a byte-identical prefix up to a
breakpoint that an earlier request wrote. Consider a system message like this:

```
You are running X 1.2.3. Today is Monday 2026-12-21. This turn was asked by @alice.
<rules ... skills ... memory>
## Conversation so far
<thread>
```

It differs from turn to turn in its first line, so the breakpoint on it never
matches. Only the tools block is shared, and it is not a breakpoint by itself.

## Fix

1. **Split the system prompt into two system messages.**
   - The first holds everything that is the same on every turn in a scope
     (channel, user, tenant): identity, rules, tool guidance, skills, standing
     memory, project docs.
   - The second holds this turn's text: date, asker, location, thread history,
     late overrides ("images are attached").
   - Keep order-sensitive overrides at the end of the second message, as before.
2. **Mark by index, not by role.** litellm's `{"location": "message", "role":
   "system"}` marks *every* system message, so the per-turn one gets a
   breakpoint that no later call can match. It costs a cache write each turn
   and spends one of Anthropic's 4 breakpoint slots. Use:

   ```python
   params["cache_control_injection_points"] = [
       {"location": "message", "index": 0},    # stable system message
       {"location": "message", "index": -1},   # last message: next step's prefix
   ]
   ```

   Set this per deployment (only on `anthropic/` rungs) so fallbacks to other
   vendors get an unchanged request.
3. **Check every reader of `messages[0]`.** Tests or code that treated the first
   message as "the system prompt" now see half of it. An OpenAI Responses-style
   adapter that joins all system messages into `instructions` keeps working.

## Verify the request before deploying

The usage numbers only move after deploy. Check the wire shape first with
`scripts/capture_request.py`. It runs `litellm.completion` against a local
stub that answers as the Messages API and prints the body litellm sent, with
no key and no network. Expected output:

```
system:   [{"text": "STABLE...", "cache_control": {"type": "ephemeral"}}, {"text": "TURN..."}]
messages: [... last block has cache_control ...]
```

litellm sends two system messages as two `system` text blocks, so the split
survives into the Anthropic request.

After deploy, re-run the split-by-step query. The first-call cached share
should move from ~0 to roughly the stable prefix's share of the prompt.

## What else silently varies the "stable" part

- **Per-user content.** A block that appears only for some askers, such as
  tool guidance gated on whether the asker's resolved credentials include a
  token, makes one prefix per asker. Move it to the per-turn message.
- **Tool definitions** come first in the cached prefix. Tool lists built from
  dicts, sets or live server listings must come out in a stable order.
  Per-asker tool lists split the cache the same way per-user blocks do.
- **Minimum cacheable length.** Anthropic caches only prefixes over a model's
  minimum, which differs by model; see the table in
  [Cache limitations](https://platform.claude.com/docs/en/build-with-claude/prompt-caching#cache-limitations).
  A short stable part with no tools never caches.
- **TTL.** The default cache lives about 5 minutes. A quiet channel's next turn
  misses regardless; judge the fix on busy periods.

## Notes

- Moving the date or asker from the top of the prompt to the second message is
  a behavioural change, though usually harmless. Say so in the PR.
- A per-turn history that sits in the system prompt is still re-sent and billed
  at full rate on each first call. Only the stable part gets cheaper. If history
  is large, capping it is the other lever.

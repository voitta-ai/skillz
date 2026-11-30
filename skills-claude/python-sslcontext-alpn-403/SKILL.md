---
name: python-sslcontext-alpn-403
description: |
  Diagnose an HTTP 403 that Python code gets from a site while curl and a
  browser get 200, when the cause is the TLS ClientHello rather than the
  request. Use when: (1) a fetch through urllib / http.client returns 403 on
  some sites only (seen on WordPress.com-hosted pages) and changing the
  User-Agent does not help, (2) the code passes its own ssl.SSLContext to
  HTTPSHandler / HTTPSConnection (DNS pinning, custom CA, connect-to-IP), (3)
  someone is about to blame the site's bot-blocking or reach for a browser
  User-Agent. Covers the A/B that isolates the TLS layer and the one-line fix:
  set_alpn_protocols(["http/1.1"]) on the context you pass.
author: Claude Code
version: 1.0.0
date: 2026-11-30
source: https://github.com/voitta-ai/skillz
source_file: skills/python-sslcontext-alpn-403/SKILL.md
---

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/python-sslcontext-alpn-403/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

# Python custom SSLContext drops ALPN, and bot edges answer 403

## Problem

A Python HTTP client returns `403 Forbidden` from a site that curl, a browser,
and even a bare `urllib.request.urlopen` with the same headers all fetch fine.
The obvious suspects -- the User-Agent, rate limiting, the site "blocking bots"
-- are wrong. The request never gets judged on its headers: the CDN edge has
already classified the TLS handshake as a bot.

The cause is in the standard library. `http.client` adds the ALPN extension
(`http/1.1`) only to a context **it builds itself**:

```python
# http.client
def _create_https_context(http_version):
    context = ssl._create_default_https_context()
    if http_version == 11:
        context.set_alpn_protocols(['http/1.1'])
    ...

# HTTPSConnection.__init__
if context is None:
    context = _create_https_context(self._http_vsn)
```

Pass any context of your own -- `ssl.create_default_context()`, a context with
a custom CA bundle, one used by a DNS-pinning connection class -- and the
ClientHello goes out with **no ALPN at all**. Every browser and curl sends
ALPN, so its absence is a cheap, reliable bot fingerprint for edges that score
TLS (JA3/JA4-style). The result is a site-specific 403 that looks like content
policy.

## Context / Trigger Conditions

- 403 from Python, 200 from curl/browser, same URL, same moment.
- Setting a browser User-Agent in the Python client does not change it.
- The client code constructs `HTTPSHandler(context=...)`,
  `HTTPSConnection(..., context=...)`, or wraps sockets itself with
  `ctx.wrap_socket(sock, server_hostname=...)`.
- Typical reasons that code exists: DNS pinning / SSRF protection (resolve
  once, connect to the checked address), a private CA, client certs, proxies
  disabled, connect-to-IP tricks.
- Often a regression: the fetch worked until somebody introduced the custom
  context for an unrelated (usually security) reason.

## Solution

1. **A/B with the User-Agent held constant.** Run the same URL through three
   clients with an identical UA string:

   ```bash
   UA='myclient/1.0'
   curl -s -o /dev/null -w '%{http_code}\n' -A "$UA" "$URL"
   python3 -c 'import sys,urllib.request as u
   r=u.Request(sys.argv[1],headers={"User-Agent":sys.argv[2]})
   print(u.urlopen(r,timeout=20).status)' "$URL" "$UA"
   # ...and the real code path (call the project's fetch function directly)
   ```

   curl 200 + plain urllib 200 + project code 403 means the headers are not
   the problem; the difference is in how the project code connects.

2. **Isolate ALPN.** Patch the context the project code uses and re-run only
   that path:

   ```python
   import ssl
   orig = ssl.create_default_context
   def with_alpn(*a, **k):
       c = orig(*a, **k); c.set_alpn_protocols(["http/1.1"]); return c
   ssl.create_default_context = with_alpn
   # call the project's fetch again
   ```

   403 -> 200 confirms it.

3. **Fix at the place the context is built**, not with a monkeypatch:

   ```python
   context = ssl.create_default_context()
   context.set_alpn_protocols(["http/1.1"])
   handler = urllib.request.HTTPSHandler(context=context)
   ```

   Advertise only `http/1.1`: `http.client` speaks nothing else, and offering
   `h2` would let a server pick a protocol the client cannot read.

4. **Keep the honest User-Agent.** It was never the cause; spoofing a browser
   UA papers over nothing and misattributes your traffic.

## Verification

- The failing URL returns 200 through the project code.
- A couple of unrelated HTTPS sites still return 200 (the change must not
  break ordinary fetches).
- Optional: `openssl s_client -alpn http/1.1 -connect host:443` shows the
  server selecting `http/1.1`, matching what the fixed client now offers.

## Example

An agent's URL-fetch tool resolved the hostname, refused private addresses,
then connected to the checked address through a custom `HTTPSConnection`
subclass with its own `ssl.create_default_context()`. A WordPress.com-hosted
blog post returned 403 on every attempt; the agent told users the site was
bot-blocking it. A curl with the tool's exact User-Agent got 200, as did plain
urllib. Adding `set_alpn_protocols(["http/1.1"])` to the handler's context
turned the tool's own fetch to 200 with no other change.

## Notes

- A 403 that a *different* agent "fixed" with `curl -A "Mozilla/5.0"` is
  misleading evidence: curl sends ALPN anyway, so the UA change got the credit
  for the TLS difference.
- This is one TLS-fingerprint difference, not all of them. If ALPN does not
  flip it, the edge may be scoring cipher order or extensions too; at that
  point the honest options are an allow-listed API, or accepting the 403 --
  not impersonating a browser's TLS stack.
- `requests`/urllib3 build their own contexts and set ALPN themselves; the trap
  is specific to code that hands `http.client` or `urllib` a context directly.
- Related: `chrome-not-secure-tls-interception` (another case where the CLI and
  the client disagree about the same host, for a different TLS reason).

## References

- CPython `Lib/http/client.py`, `_create_https_context` and
  `HTTPSConnection.__init__`: https://github.com/python/cpython/blob/main/Lib/http/client.py
- `ssl.SSLContext.set_alpn_protocols`: https://docs.python.org/3/library/ssl.html#ssl.SSLContext.set_alpn_protocols
- RFC 7301, TLS Application-Layer Protocol Negotiation: https://www.rfc-editor.org/rfc/rfc7301

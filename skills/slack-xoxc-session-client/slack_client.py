"""
slack_client.py -- programmatic Slack access via a live browser session
(xoxc web token + d session cookie). No Slack app, no admin, no OAuth.
Acts as the logged-in browser user.

Both auth secrets are auto-extracted from the local browser profile:

  - `d` (+ `d-s`) session cookie  -> decrypted from the browser cookie store via
                                     pycookiecheat (beats the httpOnly barrier that
                                     document.cookie / JS extraction cannot cross)
  - `xoxc-` web token             -> scraped from the authenticated workspace HTML
                                     (key "api_token" in the bootstrap payload)

Then POST to https://<subdomain>.slack.com/api/<method> with
data={"token": xoxc, ...} and cookies={"d":..., "d-s":...}.

Personal use only. Undocumented Slack internals; ToS-gray. Do not scale, share,
or run on behalf of others. Secrets rotate on logout / password change / session
expiry -> the client re-extracts automatically when a call returns invalid_auth.

SECURITY: tokens are held in memory only. This script never writes them to disk.
Do not print, log, or commit the xoxc token or the d / d-s cookies.

Agent self-labeling (good-faith convention):
  Because this client posts AS the logged-in human, Slack cannot tell an
  agent-authored message from one the human typed. The only thing that can mark
  a post as agentic is a voluntary convention -- a "robots.txt for agents":
  no enforcement, just good faith. So by default every outgoing post is
  prefixed with a visible, greppable marker:

      🤖 [agent]                -> no label given
      🤖 [agent: openclaw]      -> agent_label="openclaw"

  Readers (human or machine) detect agent posts by the leading "🤖 [agent"
  (see AGENT_MARKER_RE). Pass agent_label to identify which agent; pass
  label_posts=False / --no-label to opt out. We ship it on-by-default so the
  honest behavior is the path of least resistance.

Requires: pycookiecheat, requests  (install in a .venv).

Cross-platform / cross-browser:
  pycookiecheat decrypts the cookie store for the named browser. Pass --browser
  to target Firefox or a Chromium variant. Supported names depend on the installed
  pycookiecheat version; common values: chrome, chromium, brave, edge, firefox,
  slack, arc, opera. macOS unlocks the Keychain (may prompt); Linux uses the
  Secret Service / libsecret; Windows uses DPAPI.

Usage (library):
    from slack_client import SlackSessionClient
    sc = SlackSessionClient("<workspace-subdomain>")          # e.g. acme-corp
    print(sc.call("auth.test"))
    print(sc.call("conversations.history", channel="C0123ABCD", limit=50))

    # Firefox instead of Chrome:
    sc = SlackSessionClient("<workspace-subdomain>", browser="firefox")

CLI:
    python3 slack_client.py [--browser NAME] [--agent-label NAME] [--no-label] \
        <subdomain> <method> [k=v ...]
    python3 slack_client.py <workspace-subdomain> auth.test
    python3 slack_client.py <workspace-subdomain> conversations.history channel=C0123 limit=20
    # Posts are self-labeled by default:
    python3 slack_client.py --agent-label openclaw <sub> chat.postMessage channel=C0123 text='hi'
    # -> posts: "🤖 [agent: openclaw] hi"
    python3 slack_client.py --no-label <sub> chat.postMessage channel=C0123 text='hi'

    # Wait for a tagged Slack agent to finish answering message <ts>
    # (exit 0 done, 3 waiting on a human, 4 timeout):
    python3 slack_client.py <sub> wait channel=C0123 ts=1764400000.123456 \
        bot=U0BOTUSER [done=white_check_mark] [blocked=raised_hand] \
        [quiet=90] [timeout=1800] [interval=15] [thread=<parent ts>]
"""
import re
import sys
import json

import requests
import pycookiecheat

_UA = "Mozilla/5.0"

# --- Agent self-labeling (good-faith "robots.txt for agents") ---------------
# Web-API methods that create/edit a visible message and therefore get labeled.
_LABELED_METHODS = frozenset(
    {"chat.postMessage", "chat.update", "chat.scheduleMessage", "chat.meMessage"}
)
# A post is agent-authored iff its text begins with this pattern. Keep the regex
# and the marker emitted by _agent_marker() in sync -- this is the whole protocol.
AGENT_MARKER_RE = re.compile(r"^\U0001F916 \[agent\b")


def _agent_marker(agent_label=None):
    """Return the visible marker that prefixes an agent-authored post."""
    if agent_label:
        retval = f"\U0001F916 [agent: {agent_label}]"
    else:
        retval = "\U0001F916 [agent]"
    return retval


def apply_agent_label(method, params, agent_label=None):
    """Return params with the agent marker prepended to `text`, when applicable.

    Pure/idempotent: only touches labeled methods that carry a `text`, and never
    double-marks an already-labeled message. Returns a new dict; input untouched.
    """
    text = params.get("text")
    if method not in _LABELED_METHODS or not text:
        retval = params
    elif AGENT_MARKER_RE.match(text):
        retval = params
    else:
        retval = {**params, "text": f"{_agent_marker(agent_label)} {text}"}
    return retval


class SlackSessionClient:
    """Slack web-API client authenticated by a live browser session."""

    def __init__(self, subdomain, browser="chrome", agent_label=None,
                 label_posts=True, request_timeout=30):
        self.subdomain = subdomain
        # Seconds per HTTP request. Without one a stalled connection hangs the
        # caller forever, which no deadline above it can then enforce.
        self.request_timeout = request_timeout
        # BASE must be the team subdomain host. A generic slack.com host
        # silently fails auth for these session-token calls.
        self.base = f"https://{subdomain}.slack.com/api"
        self._browser = browser
        # Good-faith agent self-labeling: on by default so the honest behavior
        # is the path of least resistance. See apply_agent_label / module docs.
        self.agent_label = agent_label
        self.label_posts = label_posts
        self._cookies = None
        self._token = None

    def _extract_cookies(self):
        """Decrypt the d / d-s session cookies from the local browser store."""
        raw = pycookiecheat.chrome_cookies(
            f"https://{self.subdomain}.slack.com", browser=self._browser
        )
        d = raw.get("d", "")
        if not d.startswith("xoxd-"):
            raise RuntimeError(
                f"No valid 'd' cookie for {self.subdomain}.slack.com "
                f"(not logged in to this workspace in {self._browser}?)"
            )
        # d-s is needed by some workspaces; include it when present.
        retval = {"d": d, "d-s": raw.get("d-s", "")}
        return retval

    def _extract_token(self):
        """Scrape the xoxc- web token from the authenticated workspace HTML."""
        html = requests.get(
            f"https://{self.subdomain}.slack.com/",
            cookies=self._cookies,
            headers={"User-Agent": _UA},
            timeout=self.request_timeout,
        ).text
        m = re.search(r'"api_token":"(xoxc-[^"]+)"', html)
        if not m:
            raise RuntimeError(
                "Could not find xoxc- token in workspace HTML "
                "(session may be expired; re-login in the browser)"
            )
        retval = m.group(1)
        return retval

    def _ensure_auth(self):
        if self._cookies is None:
            self._cookies = self._extract_cookies()
        if self._token is None:
            self._token = self._extract_token()

    def _reset_auth(self):
        """Force re-extraction on the next call (after invalid_auth)."""
        self._cookies = None
        self._token = None

    def call(self, method, **params):
        """POST to a Slack web-API method, return parsed JSON dict.

        On invalid_auth (rotated/expired secrets), re-extract once and retry.
        Outgoing posts are self-labeled per the good-faith agent convention
        unless label_posts is False.
        """
        if self.label_posts:
            params = apply_agent_label(method, params, self.agent_label)
        self._ensure_auth()
        result = self._post(method, params)
        if result.get("error") == "invalid_auth":
            self._reset_auth()
            self._ensure_auth()
            result = self._post(method, params)
        return result

    def _post(self, method, params):
        resp = requests.post(
            f"{self.base}/{method}",
            data={"token": self._token, **params},
            cookies=self._cookies,
            timeout=self.request_timeout,
        )
        if resp.status_code == 429:
            # Slack's rate limit is an HTTP status with a Retry-After header,
            # not always a JSON body; surface it the way the API names it.
            try:
                after = float(resp.headers.get("Retry-After", "1"))
            except ValueError:
                after = 1.0
            retval = {"ok": False, "error": "ratelimited", "retry_after": after}
        else:
            retval = resp.json()   # ValueError on a non-JSON gateway reply
        return retval


# --- Waiting for another agent's answer ------------------------------------
# A session that tags a Slack agent can post, but nothing tells it when the
# agent has answered. wait_for_agent() polls the thread until the agent's turn
# is over, so a caller can run it in the background and be woken when it exits.
# Exit codes for the `wait` CLI form; a caller branches on these.
WAIT_DONE = 0
WAIT_BLOCKED = 3
WAIT_TIMEOUT = 4
WAIT_ERROR = 5

# Slack errors that say "try again", as opposed to "this will never work".
_TRANSIENT_ERRORS = frozenset({"ratelimited", "internal_error", "fatal_error",
                               "service_unavailable", "request_timeout"})


# reactions.get reports an emoji by its canonical name, not the alias it was
# added with: an agent that adds `raised_hand` shows up as `hand` (seen live,
# 2026-11-30). Asked-for names are mapped the same way before comparing.
_REACTION_ALIASES = {"raised_hand": "hand", "thumbsup": "+1", "thumbsdown": "-1"}


def _canonical(names):
    retval = {_REACTION_ALIASES.get(n, n) for n in names}
    return retval


class _Deadline(Exception):
    """The wait's own timeout passed between two requests of one poll."""


class _Transient(Exception):
    def __init__(self, reason, retry_after=None):
        super().__init__(reason)
        self.retry_after = retry_after


def _has_buttons(msg):
    """True when a message carries a button a human must click (an approval
    card). A link button (one with a `url`) only opens a page; it waits on
    nobody."""
    retval = any(
        el.get("type") == "button" and not el.get("url")
        for b in msg.get("blocks") or [] if b.get("type") == "actions"
        for el in b.get("elements") or []
    )
    return retval


def _checked(r, method):
    """`r` if ok; _Transient for a retryable Slack error; RuntimeError else."""
    if r.get("ok"):
        return r
    err = r.get("error")
    if err in _TRANSIENT_ERRORS:
        raise _Transient(f"{method}: {err}", r.get("retry_after"))
    raise RuntimeError(f"{method}: {err}")


def _activity_ts(msg):
    """When a message last changed: its edit time if it was rewritten."""
    retval = float((msg.get("edited") or {}).get("ts") or msg["ts"])
    return retval


def wait_for_agent(client, channel, ts, thread_ts=None, bot_user=None,
                   done_reactions=("white_check_mark",),
                   blocked_reactions=(), quiet=0, timeout=1800, interval=15,
                   clock=None, monotonic=None, sleep=None):
    """Poll until the agent's turn on message `ts` is over.

    Over means, checked in this order on each poll:
      - a `done_reactions` mark on `ts`                 -> "done"
      - a `blocked_reactions` mark on `ts`              -> "blocked"
      - a reply from the agent with a non-link button   -> "blocked"
      - `quiet` seconds with no new or edited reply
        from the agent after it has replied at least once -> "done" (quiet)
      - `timeout` seconds in total                       -> "timeout"
    The agent's own done mark wins: a reply that still shows a button does
    not override it. With `bot_user` set, only that user's reactions and
    replies count; without it, anyone's do, so a human's check mark would end
    the wait.

    A transient failure (rate limit, Slack 5xx, a non-JSON gateway reply, a
    transport error) is retried within the deadline, honouring Retry-After;
    any other Slack error ends the wait with "error". Each request is bounded
    by the time left, so a stalled connection cannot outlast `timeout`.

    Returns {"status", "reason", "replies"}: replies are every thread message
    after `ts`, oldest first, as {ts, user, text, buttons}.
    """
    import time
    clock = clock or time.time            # wall time, to compare with Slack ts
    monotonic = monotonic or time.monotonic   # the deadline
    sleep = sleep or time.sleep
    thread_ts = thread_ts or ts
    deadline = monotonic() + timeout
    replies, last_problem = [], None
    while True:
        left = deadline - monotonic()
        if left <= 0:
            why = f"nothing conclusive in {timeout}s"
            if last_problem:
                why += f" (last error: {last_problem})"
            retval = {"status": "timeout", "reason": why, "replies": replies}
            return retval
        def budget():
            """Before every request: the time left bounds it, and none is
            started once the deadline has passed (#443 review round 2: a
            long thread's pages each used to get the budget computed once)."""
            now_left = deadline - monotonic()
            if now_left <= 0:
                raise _Deadline()
            if hasattr(client, "request_timeout"):
                client.request_timeout = max(1.0, min(30.0, now_left))
        try:
            marks, msgs, complete = _poll(client, channel, ts, thread_ts, bot_user, budget)
        except _Deadline:
            continue          # the top of the loop reports the timeout
        except _Transient as exc:
            last_problem = str(exc)
            sleep(min(max(exc.retry_after or interval, 1), max(deadline - monotonic(), 0)))
            continue
        except (requests.RequestException, ValueError) as exc:
            last_problem = f"{type(exc).__name__}: {exc}"
            sleep(min(interval, max(deadline - monotonic(), 0)))
            continue
        except RuntimeError as exc:
            retval = {"status": "error", "reason": str(exc), "replies": replies}
            return retval
        last_problem = None
        after = [m for m in msgs if float(m["ts"]) > float(ts)]
        theirs = [m for m in after if bot_user is None or m.get("user") == bot_user]
        replies = [
            {"ts": m["ts"], "user": m.get("user") or m.get("bot_id"),
             "text": m.get("text", ""), "buttons": _has_buttons(m)}
            for m in after
        ]
        status = reason = None
        done_hit = marks & _canonical(done_reactions)
        blocked_hit = marks & _canonical(blocked_reactions)
        if done_hit:
            status, reason = "done", f"reaction {sorted(done_hit)[0]}"
        elif blocked_hit:
            status, reason = "blocked", f"reaction {sorted(blocked_hit)[0]}"
        elif not complete:
            # The deadline cut the reply pages short. A mark above stands on
            # its own (#444 review: it must not be thrown away for that), but
            # buttons and quiet need the whole thread; the loop reports timeout.
            continue
        elif any(_has_buttons(m) for m in theirs):
            status, reason = "blocked", "a reply is waiting on a button click"
        elif quiet and theirs and clock() - max(_activity_ts(m) for m in theirs) >= quiet:
            status, reason = "done", f"no new reply for {quiet}s"
        if status:
            retval = {"status": status, "reason": reason, "replies": replies}
            return retval
        sleep(min(interval, max(deadline - monotonic(), 0)))


def _poll(client, channel, ts, thread_ts, bot_user, budget):
    """One look at the thread: (marks on `ts`, reply messages, complete).
    `budget()` runs before each request and raises _Deadline when time is up.
    A deadline before the reactions propagates; one between reply pages
    returns what was read with complete=False, so the marks still count."""
    budget()
    r = _checked(client.call("reactions.get", channel=channel, timestamp=ts,
                             full="true"), "reactions.get")
    marks = {
        x["name"] for x in r.get("message", {}).get("reactions", [])
        if bot_user is None or bot_user in x.get("users", [])
    }
    # Every page: the newest replies are the ones that decide, and a long
    # thread puts them past the first page.
    msgs, cursor = [], None
    while True:
        page = {"cursor": cursor} if cursor else {}
        try:
            budget()
        except _Deadline:
            retval = (marks, msgs, False)
            return retval
        h = _checked(client.call("conversations.replies", channel=channel,
                                 ts=thread_ts, oldest=ts, inclusive="false",
                                 limit="200", **page), "conversations.replies")
        msgs += h.get("messages", [])
        cursor = (h.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break
    retval = (marks, msgs, True)
    return retval


def _wait_main(client, params):
    """CLI form: `<subdomain> wait channel=C.. ts=.. [k=v ...]`."""
    def names(key, default):
        raw = params.get(key, default)
        return tuple(n.strip(":") for n in raw.split(",") if n)
    result = wait_for_agent(
        client, params["channel"], params["ts"],
        thread_ts=params.get("thread"),
        bot_user=params.get("bot"),
        done_reactions=names("done", "white_check_mark"),
        blocked_reactions=names("blocked", ""),
        quiet=int(params.get("quiet", "0")),
        timeout=int(params.get("timeout", "1800")),
        interval=int(params.get("interval", "15")),
    )
    print(json.dumps(result, indent=2))
    retval = {"done": WAIT_DONE, "blocked": WAIT_BLOCKED,
              "timeout": WAIT_TIMEOUT, "error": WAIT_ERROR}[result["status"]]
    return retval


def _main(argv):
    args = argv[1:]
    browser = "chrome"
    agent_label = None
    label_posts = True
    # Leading option flags, in any order, before the positional args.
    while args and args[0].startswith("--"):
        flag = args[0]
        if flag == "--no-label":
            label_posts = False
            args = args[1:]
        elif flag in ("--browser", "--agent-label"):
            if len(args) < 2:
                print(__doc__)
                retval = 2
                return retval
            if flag == "--browser":
                browser = args[1]
            else:
                agent_label = args[1]
            args = args[2:]
        else:
            print(__doc__)
            retval = 2
            return retval
    if len(args) < 2:
        print(__doc__)
        retval = 2
        return retval
    subdomain = args[0]
    method = args[1]
    params = {}
    for kv in args[2:]:
        k, _, v = kv.partition("=")
        params[k] = v
    client = SlackSessionClient(
        subdomain, browser=browser, agent_label=agent_label,
        label_posts=label_posts,
    )
    if method == "wait":
        if "channel" not in params or "ts" not in params:
            print(__doc__)
            retval = 2
            return retval
        retval = _wait_main(client, params)
        return retval
    result = client.call(method, **params)
    print(json.dumps(result, indent=2))
    retval = 0 if result.get("ok") else 1
    return retval


if __name__ == "__main__":
    sys.exit(_main(sys.argv))

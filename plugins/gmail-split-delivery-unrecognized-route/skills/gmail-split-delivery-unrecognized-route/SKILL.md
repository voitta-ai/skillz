---
name: gmail-split-delivery-unrecognized-route
description: |
  Share one domain between Google Workspace and a third-party inbound mail
  service (AgentMail, an SES-receiving app, a ticketing or agent inbox) so
  that addresses with no Google account go to the other service and real
  Gmail users keep their mail. Use when: (1) a provider's docs say to add a
  Gmail "route" plus a routing rule for "unrecognized accounts", (2) adding
  the provider's MX next to Google's MX in DNS, (3) the provider shows an
  "MX conflict / Google Workspace detected" banner, (4) mail to real users
  started disappearing into the third-party service after such a setup -
  the Add setting dialog ticks "Active user accounts" by default.
author: Claude Code
version: 1.0.0
date: 2026-12-07
source: https://github.com/voitta-ai/skillz
source_file: skills/gmail-split-delivery-unrecognized-route/SKILL.md
---

# Gmail split delivery to a third-party inbound service

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/gmail-split-delivery-unrecognized-route/SKILL.md`).

## Problem

A domain already on Google Workspace needs some addresses delivered to
another service. The provider's guide boils down to "add our MX, add a Gmail
route, add a routing rule for unrecognized accounts". Two of those steps
have defaults that silently do the wrong thing:

- The Gmail **Add setting** (routing rule) dialog opens with **Active user
  accounts already ticked**. Leaving it ticked while adding "All inactive
  and unrecognized accounts" plus "Change route" sends **every real user's
  inbound mail** to the third-party host. Provider docs list what to tick
  and never mention what to untick.
- DNS tools that replace a record set (Route 53 `UPSERT`, most Terraform
  resources) replace **all** MX values on the name. Adding the provider's
  MX as a lone value deletes Google's MX.

## Context / Trigger Conditions

- Provider docs for "Google Workspace" or "split delivery" coexistence.
- The provider registered the domain but verification fails, or shows a
  conflict banner because Google MX was detected (some APIs reject the
  registration with 422 unless a flag such as
  `allow_conflicting_provider: true` is set).
- After setup, real users report missing mail.

## Solution

1. **Read the provider's expected records** from its console or registration
   response, not from the docs page. The docs often omit DKIM and the
   bounce-subdomain values, which are per-domain.
2. **DNS** (record-set semantics):
   - Root MX: write the full set - every existing Google value unchanged
     plus the provider host at a priority higher (numerically) than Google's
     primary. Google stays preferred, so only routing decides what reaches
     the provider.
   - Add the provider's DKIM TXT and its custom MAIL FROM subdomain records
     (`MX` + `TXT spf`) under that subdomain, not at the root. Leave the
     root SPF alone.
   - DMARC: if a record exists and already has `rua=`, keep it. Never add a
     second `_dmarc` record.
   - Use create-only actions for the new names so an existing record is not
     overwritten; read the zone first and confirm against authoritative
     nameservers (`dig @<ns> ...`) after the change syncs.
3. **Gmail Hosts** (Admin > Apps > Google Workspace > Gmail > Hosts > Add
   route): single host = the provider's inbound host, port 25, keep the TLS
   options ticked. Save.
4. **Gmail Routing** (Admin > ... > Gmail > Routing > Add another rule):
   - Tick Inbound and Internal inbound messages.
   - Action "Modify message".
   - **Untick "Active user accounts"** (ticked by default).
   - Tick "All inactive and unrecognized accounts" ("Archived accounts with
     assigned delegate" ticks itself, greyed out; leave it).
   - Route > Change route > pick the route from step 3 (the dropdown can
     render clipped; the option still exists).
   - Save.
5. **Check for conflicting existing rules.** A Workspace often has a
   "Default delegation rule" with action Reject on inbound mail. Open it
   (view, then Cancel) and confirm it applies only to archived accounts with
   a delegate. If it covers unrecognized accounts, it rejects mail before
   the new rule can route it.
6. **Create the destination inbox in the provider first.** The routing rule
   forwards; it is not a catch-all. An address with no inbox on the provider
   side bounces there. The inbox must be **on the shared domain**
   (`name@<domain>`): an inbox of the same local part on the provider's
   default domain (`name@<provider-domain>`) does not match, because Gmail
   forwards the original recipient address unchanged. Easy to miss when an
   account already has a same-named inbox from before the custom domain.

## Verification

- Routing table shows the new rule Enabled with Messages = Inbound +
  Internal inbound and Consequences = Modify message / Change route.
- Open the rule again and confirm "Active user accounts" is unticked.
- Provider console marks all DNS records valid.
- Send from an outside account to (a) a real Gmail user and (b) an address
  that exists only on the provider. Both must arrive in the right place.
  Gmail routing changes take a few minutes to apply. In that window a message
  can bounce with "The user or domain that you are sending to (or from) has
  a policy that prohibited the mail that you sent" while Email Log Search
  shows it **matched the new rule**; a message 16 seconds later from the same
  sender was delivered. Retry before debugging the rule. If it still bounces
  later, the rule or route itself is wrong.

## Notes

- **Browser automation:** the Admin console's dialogs are not readable by
  `document.querySelectorAll('input')` from the top frame - values come
  back empty. Use the accessibility tree (element refs) and set fields with
  a form-input action; its "previous value" echo confirms what is in the
  field. The host field is narrow and visually truncates long hostnames.
- **Wrong account:** with several Google accounts signed in,
  `admin.google.com` may pick a consumer account and demand its password.
  Navigate to `https://admin.google.com/u/1/<path>?authuser=<admin email>`
  instead; Google redirects to the right `/u/N/`. Never type the password.
- Provider docs give priority 10 for the provider MX; that ties with
  Google's alt3/alt4. Senders only reach it when Google's higher-preference
  hosts fail, but then the provider can receive mail addressed to real users. A
  larger number avoids that if the provider's verification tolerates it.

## References

- https://docs.agentmail.to/google-workspace
- https://support.google.com/a/answer/2614757 (Gmail mail routes)

---
name: github-org-security-baseline-rollout
description: |
  Turn on one security baseline (Dependabot alerts and security updates,
  secret scanning with push protection, private vulnerability reporting,
  CodeQL default setup, a default SECURITY.md) across many repositories of a
  GitHub organization from the CLI, and verify what actually changed. Use
  when: (1) asked to enable the features on a repo's Security tab "for all
  repos" or "for the active repos" of an org, (2) choosing between an org
  security configuration and per-repo REST calls on an org with private
  repos and no paid security licence, (3) code scanning default setup reads
  `configured` with `languages: []`, or a language is missing after setup,
  (4) secret scanning alerts with old `created_at` dates appear right after
  enabling.
author: Claude Code
version: 1.0.0
date: 2026-12-26
source: https://github.com/voitta-ai/skillz
source_file: skills/github-org-security-baseline-rollout/SKILL.md
---

# GitHub org security baseline rollout from the CLI

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/github-org-security-baseline-rollout/SKILL.md`).

## Problem

A repository's Security tab lists six things: security policy, security
advisories, private vulnerability reporting, Dependabot alerts, code scanning
alerts and secret scanning alerts. The owner wants the same answer on every
active repository of an organization, without clicking through each one.

All of it can be set through the REST API with a classic token that has the
`repo` scope, by someone with the admin role on the repositories. Three things
go wrong on the way:

- The org-level security configuration looks like the right tool. On an org
  with private repositories and no paid security licence it does not attach to
  the private ones.
- Several reads answer "off" when they mean "I cannot see".
- Several writes answer "ok" while part of the request did not happen.

## Context / Trigger Conditions

- "Enable Dependabot / secret scanning / code scanning on all our repos."
- "Can we change the security settings from here, the same way for every repo?"
- An org security configuration is proposed for an org that has private
  repositories and no paid security licence.
- `GET .../code-scanning/default-setup` returns `"state": "configured"` with
  `"languages": []` and `"updated_at": null`.
- Secret scanning alerts show up minutes after enabling, with `created_at`
  months in the past.

## Solution

### 1. Know what exists where

| Feature | Read | Turn on | Private repo without a paid licence |
| --- | --- | --- | --- |
| Dependabot alerts | `GET /repos/{o}/{r}/vulnerability-alerts`: 204 is on; 404 with `Vulnerability alerts are disabled.` is off | `PUT`, same path | available |
| Dependabot security updates | `GET /repos/{o}/{r}/automated-security-fixes` returns `{"enabled": ...}` | `PUT`, same path, after alerts | available |
| Secret scanning, push protection | `GET /repos/{o}/{r}`, field `security_and_analysis` | `PATCH /repos/{o}/{r}` | not available; the field is `null` even for an admin |
| Private vulnerability reporting | `GET /repos/{o}/{r}/private-vulnerability-reporting` | `PUT`, same path | not available; 404 |
| Code scanning, CodeQL default setup | `GET /repos/{o}/{r}/code-scanning/default-setup` | `PATCH`, same path, body `{"state":"configured"}` | not available; 403 `Advanced Security must be enabled for this repository to use code scanning.` |
| Security policy | GraphQL `repository.isSecurityPolicyEnabled` | a `SECURITY.md` file | available |

Security advisories are always on. Every "turn on" above has an inverse
(`DELETE` on the same path, `"status":"disabled"`, `"state":"not-configured"`).

The security policy is a file, not a switch. Per the GitHub docs, one
`SECURITY.md` in the org's public `.github` repository (root, `.github/` or
`docs/`) is the default for every repository of the org that has none of its
own, whatever that repository's visibility. That makes it one pull request for
the whole org. It shows up only once the file is on the default branch.

### 2. Choose the mechanism

The org security configuration (`/orgs/{org}/code-security/configurations`) is
GitHub's own "one policy, many repositories" object. Reads work with the
`read:org` scope. Observed with a token that had `read:org` and not
`write:org`: the list, one configuration by id, its `/repositories` and
`/defaults` each returned 200 with the response header
`X-Accepted-OAuth-Scopes: admin:org, read:org, write:org`. When a scope is in
doubt, read that header (`gh api -i`) rather than trusting a reference page.
Attaching a configuration to repositories needs `write:org` per the GitHub
docs, which a default `gh auth login` token does not carry.

Per the GitHub docs, when a configuration includes paid features and the org
has no licence for them, private repositories get the free features only and
the configuration is **not attached** to any of them. So:

- Every target public, or the org licensed for the private ones: use a
  configuration. It also gives a default for new repositories.
- Private repositories and no licence: loop over the repositories with the
  per-repo calls from the table. One script, the same calls for every
  repository, and the features the plan does not offer are skipped by rule.

The session this skill comes from took the second branch. It read the
configuration endpoints but did not create or attach a configuration, so the
attachment behaviour above is the documentation's statement, not an
observation.

### 3. Audit before deciding

```bash
scripts/audit.sh ORG 2026-01-01T00:00:00Z /tmp/audit.jsonl
```

It makes only GET requests, keeps every raw response and exit code in the
JSONL file, and prints a table. Before believing an "off":

- The `admin` column must be `true`. Without admin, `security_and_analysis`
  is `null` and several endpoints answer 404 for "you may not look".
- Dependabot alerts count as off only when the 404 carries the message
  `Vulnerability alerts are disabled.` The table prints `?` for any other
  failure. GraphQL `hasVulnerabilityAlertsEnabled` is a second source.
- The script refuses to run when the repository list fills its page limit,
  because a truncated list looks like a complete one.

Before turning on default setup, list each repository's workflows and look for
an existing CodeQL workflow. Default setup and a hand-written CodeQL workflow
are two different setups of the same feature.

### 4. Agree the baseline with the owner

Each switch starts producing something for people, so the choice is the
owner's:

- Dependabot alerts: notifications for vulnerabilities that already exist.
- Security updates: pull requests opened by the Dependabot bot.
- Push protection: a push that contains a detected secret is rejected until
  the pusher bypasses it with a reason.
- CodeQL default setup: a check on every pull request to the default branch,
  plus a weekly run.
- Private vulnerability reporting: a "Report a vulnerability" button for
  anyone who can see the repository.

### 5. Apply

```bash
scripts/apply.sh ORG 2026-01-01T00:00:00Z            # dry run, changes nothing
scripts/apply.sh ORG 2026-01-01T00:00:00Z --apply
```

The script carries one baseline; delete the calls the owner did not agree to.
What it takes care of:

- Dependabot alerts go on before security updates, which depend on them.
- One second between mutating calls, for the secondary rate limit.
- Archived repositories are skipped; they are read-only.
- Temporary private forks of security advisories
  (`<repo>-ghsa-xxxx-xxxx-xxxx`) are skipped. They appear in the repository
  list as ordinary private repositories, and reads of the Dependabot endpoints
  answer a bare 404 `Not Found` there.
- Default setup is requested only where GitHub lists a CodeQL-supported
  language and the state is not already `configured`.

### 6. Verify what "ok" did not tell you

Run `scripts/audit.sh` again and compare with the target. Then check three
things the table cannot show.

**Code scanning languages.** Right after the `PATCH`, the read returns
`"state": "configured"` with `"languages": []` and `"updated_at": null`. That
lasts until the first run of the workflow at path
`dynamic/github-code-scanning/codeql` (named "CodeQL Setup") finishes. Once it
has, compare `languages` with the list from before the change. Observed once:
a repository listed `python,swift` before, the "Analyze (swift)" job failed, a
job named "Adjust Configuration" then ran, the run concluded `success`, and
the setup ended `configured` with `python` alone. In a repository where every
analysis job passed, "Adjust Configuration" was skipped and the list was
unchanged. So `configured` plus a successful run does not mean every language
is scanned.

```bash
gh api "repos/$ORG/$REPO/actions/runs?per_page=50" --jq '
  .workflow_runs[] | select(.path == "dynamic/github-code-scanning/codeql")
  | [.name, .status, (.conclusion // "-"), .id] | @tsv'
gh api "repos/$ORG/$REPO/actions/runs/$RUN_ID/jobs" --jq '
  .jobs[] | [.name, .status, (.conclusion // "-")] | @tsv'
```

**Secret scanning alerts that were already there.** Enabling secret scanning
on a public repository surfaces alerts whose `created_at` predates the change
by months: the detections existed, and only now can the owner see them. Read
them at once, and never print the `secret` field:

```bash
gh api "repos/$ORG/$REPO/secret-scanning/alerts?state=open&per_page=100" --jq '
  .[] | [(.number | tostring), .secret_type_display_name, .created_at,
         (.validity // "-"), .html_url] | @tsv'
gh api "repos/$ORG/$REPO/secret-scanning/alerts/$N/locations" --jq '
  .[] | [.type, (.details.path // .details.html_url // "-")] | @tsv'
```

A count of zero is provisional. On a public repository without a paid licence,
`GET .../secret-scanning/scan-history` answers 404 `Advanced Security is
disabled on this repository.`, so there is no way to tell from the API whether
the scan of the history has finished.

**The security policy.** `isSecurityPolicyEnabled` stays `false` on every
repository without a policy of its own until the default `SECURITY.md` is
merged. A repository that has its own file reads `true` throughout.

## Verification

- The second audit shows every target column at its target on every
  repository in scope, and the archived repositories unchanged.
- Every repository with default setup has a completed "CodeQL Setup" run, and
  its `languages` list has been compared with the list from before.
- Open secret scanning alerts have been listed for every repository where
  scanning was just turned on, and reported to the owner.

## Example

An org on the Free plan with 36 active, non-archived repositories, half of
them private. The work was done by earlier versions of the two scripts, which
had the org and the cutoff written into them and made the same calls: 122
calls, no failures. The second audit showed Dependabot alerts and security
updates on all 36; secret scanning, push protection and private vulnerability
reporting on the 18 public ones; default setup on the 14 public ones with a
supported language. One of those 14 lost a compiled language as described
above. The scripts shipped here were then run on the same org, the audit as it
is and the apply as a dry run, and both agreed with that state.

## Notes

- `gh api --jq` takes a jq expression only. It has no `--arg`; put the value
  in with the shell.
- `gh api ... | tr ...` reports the exit status of `tr`. Take the status
  before piping when a failure must be seen.
- A per-repo loop sets no default for repositories created later. Run the
  audit again when new ones appear.
- Turning a switch off again does not take back the alerts, pull requests and
  notifications it produced.

## Related

- `prevent-committing-secrets` - push protection in depth, and how to check
  that an org configuration is attached to anything.
- `pre-open-source-credential-audit` - what to do about a secret that is
  already in the history.

## References

- [REST API: code security configurations](https://docs.github.com/en/rest/code-security/configurations)
- [Not enough GitHub Advanced Security licenses](https://docs.github.com/en/code-security/reference/security-at-scale/troubleshoot-security-configurations/not-enough-ghas-licenses)
- [Applying a custom security configuration](https://docs.github.com/en/code-security/how-tos/secure-at-scale/configure-organization-security/establish-complete-coverage/apply-custom-configuration)
- [Creating a default community health file](https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions/creating-a-default-community-health-file)

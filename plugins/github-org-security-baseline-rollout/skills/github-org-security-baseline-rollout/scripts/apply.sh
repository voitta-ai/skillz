#!/bin/bash
# Applies one security baseline to an org's recently pushed, non-archived repos.
# Usage: apply.sh ORG CUTOFF_ISO [--apply]
#   ORG         organization login
#   CUTOFF_ISO  keep repos pushed at or after this time, e.g. 2026-01-01T00:00:00Z
#   --apply     make the calls; without it this is a dry run that changes nothing.
#               Any other third argument is refused.
# Baseline. Delete the calls the owner did not agree to before running:
#   all repos:    Dependabot alerts, then Dependabot security updates
#   public repos: secret scanning + push protection, private vulnerability reporting,
#                 CodeQL default setup when the repo has a CodeQL-supported language
# Archived repos are skipped: they are read-only. So are the temporary private
# forks of security advisories (<repo>-ghsa-xxxx-xxxx-xxxx).
# An "ok" line means the API accepted the call. Run audit.sh afterwards to see
# what the repos actually report.
set -u
if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
  echo "usage: apply.sh ORG CUTOFF_ISO [--apply]" >&2
  exit 2
fi
ORG=$1
CUTOFF=$2
APPLY=no
if [ "$#" -eq 3 ]; then
  # A mistyped flag must not pass for a dry run.
  if [ "$3" != "--apply" ]; then
    echo "usage: apply.sh ORG CUTOFF_ISO [--apply]" >&2
    exit 2
  fi
  APPLY=yes
fi
LIMIT=1000
export GH_PAGER=cat
FAILS=0
CALLS=0
SECRET_BODY='{"security_and_analysis":{"secret_scanning":{"status":"enabled"},"secret_scanning_push_protection":{"status":"enabled"}}}'

list=$(gh repo list "$ORG" --limit "$LIMIT" --json name,pushedAt,isArchived,visibility) || { echo "repo list failed" >&2; exit 2; }
total=$(printf '%s' "$list" | jq 'length')
# A full page means the list may be cut short: refuse rather than apply to a partial set.
if [ "$total" -ge "$LIMIT" ]; then
  echo "repo list hit the limit ($LIMIT); raise LIMIT" >&2
  exit 2
fi
rows=$(printf '%s' "$list" | jq -r --arg c "$CUTOFF" \
  '.[] | select(.pushedAt >= $c and (.isArchived | not)) | .name + ":" + .visibility' | sort)

call() {
  # call METHOD PATH [JSON_BODY]
  method=$1; path=$2; body=${3:-}
  rc=0
  CALLS=$((CALLS + 1))
  if [ "$APPLY" != yes ]; then
    echo "  would: $method $path $body"
    return "$rc"
  fi
  if [ -n "$body" ]; then
    out=$(printf '%s' "$body" | gh api -X "$method" "$path" --input - 2>&1)
    rc=$?
  else
    out=$(gh api -X "$method" "$path" 2>&1)
    rc=$?
  fi
  if [ "$rc" -eq 0 ]; then
    echo "  ok:    $method $path"
  else
    FAILS=$((FAILS + 1))
    echo "  FAIL:  $method $path -> $(printf '%s' "$out" | tr '\n' ' ')"
  fi
  # GitHub asks for a pause between mutating requests (secondary rate limit).
  sleep 1
  return "$rc"
}

n=0
for row in $rows; do
  r=${row%%:*}
  vis=${row##*:}
  case "$r" in
    # A security advisory's temporary private fork: the Dependabot endpoints answer 404 there.
    *-ghsa-????-????-????) echo "$r ($vis)"; echo "  skip:  advisory temporary fork"; continue ;;
  esac
  n=$((n + 1))
  echo "$r ($vis)"
  # Security updates need alerts on first.
  call PUT "repos/$ORG/$r/vulnerability-alerts" && call PUT "repos/$ORG/$r/automated-security-fixes"
  if [ "$vis" = PUBLIC ]; then
    call PATCH "repos/$ORG/$r" "$SECRET_BODY"
    call PUT "repos/$ORG/$r/private-vulnerability-reporting"
    cs=$(gh api "repos/$ORG/$r/code-scanning/default-setup" 2>&1)
    cs_rc=$?
    if [ "$cs_rc" -ne 0 ]; then
      FAILS=$((FAILS + 1))
      echo "  FAIL:  read code-scanning/default-setup -> $(printf '%s' "$cs" | tr '\n' ' ')"
    else
      state=$(printf '%s' "$cs" | jq -r '.state')
      langs=$(printf '%s' "$cs" | jq -r '.languages | join(",")')
      if [ "$state" = configured ]; then
        echo "  skip:  code scanning already configured [$langs]"
      elif [ -z "$langs" ]; then
        echo "  skip:  code scanning, no CodeQL-supported language"
      else
        call PATCH "repos/$ORG/$r/code-scanning/default-setup" '{"state":"configured"}'
      fi
    fi
  fi
done
echo "mode: apply=$APPLY, repos: $n, calls: $CALLS, failures: $FAILS"
[ "$FAILS" -eq 0 ]

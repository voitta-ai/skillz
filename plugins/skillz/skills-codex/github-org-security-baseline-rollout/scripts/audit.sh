#!/bin/bash
# Read-only audit of the GitHub security settings of an org's recently pushed repos.
# Usage: audit.sh ORG CUTOFF_ISO OUT_JSONL
#   ORG         organization login
#   CUTOFF_ISO  keep repos pushed at or after this time, e.g. 2026-01-01T00:00:00Z
#   OUT_JSONL   file to write: one JSON object per repo (raw responses and gh exit codes)
# Makes GET requests and read-only GraphQL queries only, then prints a table.
# In the table "?" and "n/a" mean "could not read", not "off". Trust an "off"
# only on a row whose admin column is true.
set -u
if [ "$#" -ne 3 ]; then
  echo "usage: audit.sh ORG CUTOFF_ISO OUT_JSONL" >&2
  exit 2
fi
ORG=$1
CUTOFF=$2
OUT=$3
LIMIT=1000
export GH_PAGER=cat

list=$(gh repo list "$ORG" --limit "$LIMIT" --json name,pushedAt) || { echo "repo list failed" >&2; exit 2; }
total=$(printf '%s' "$list" | jq 'length')
# A full page means the list may be cut short: refuse rather than audit a partial set.
if [ "$total" -ge "$LIMIT" ]; then
  echo "repo list hit the limit ($LIMIT); raise LIMIT" >&2
  exit 2
fi
repos=$(printf '%s' "$list" | jq -r --arg c "$CUTOFF" '.[] | select(.pushedAt >= $c) | .name' | sort)

get() {
  # Sets BODY (raw response body) and RC (gh exit status) for one GET.
  BODY=$(gh api "$1" 2>/dev/null)
  RC=$?
}

: > "$OUT"
for r in $repos; do
  get "repos/$ORG/$r";                                 repo_b=$BODY; repo_rc=$RC
  get "repos/$ORG/$r/vulnerability-alerts";            va_b=$BODY;   va_rc=$RC
  get "repos/$ORG/$r/automated-security-fixes";        asf_b=$BODY;  asf_rc=$RC
  get "repos/$ORG/$r/private-vulnerability-reporting"; pvr_b=$BODY;  pvr_rc=$RC
  get "repos/$ORG/$r/code-scanning/default-setup";     cs_b=$BODY;   cs_rc=$RC
  gq_b=$(gh api graphql \
    -f query='query($o:String!,$n:String!){repository(owner:$o,name:$n){isSecurityPolicyEnabled securityPolicyUrl hasVulnerabilityAlertsEnabled viewerPermission}}' \
    -f o="$ORG" -f n="$r" 2>/dev/null)
  gq_rc=$?
  jq -cn \
    --arg name "$r" \
    --arg repo_b "$repo_b" --arg repo_rc "$repo_rc" \
    --arg va_b "$va_b" --arg va_rc "$va_rc" \
    --arg asf_b "$asf_b" --arg asf_rc "$asf_rc" \
    --arg pvr_b "$pvr_b" --arg pvr_rc "$pvr_rc" \
    --arg cs_b "$cs_b" --arg cs_rc "$cs_rc" \
    --arg gq_b "$gq_b" --arg gq_rc "$gq_rc" \
    '{name: $name,
      repo_rc: $repo_rc, repo: ($repo_b | fromjson? // $repo_b),
      va_rc: $va_rc, va: ($va_b | fromjson? // $va_b),
      asf_rc: $asf_rc, asf: ($asf_b | fromjson? // $asf_b),
      pvr_rc: $pvr_rc, pvr: ($pvr_b | fromjson? // $pvr_b),
      cs_rc: $cs_rc, cs: ($cs_b | fromjson? // $cs_b),
      gq_rc: $gq_rc, gq: ($gq_b | fromjson? // $gq_b)}' >> "$OUT"
done

printf 'repo\tvisibility\tarchived\tadmin\tsecret_scan\tpush_prot\tdep_alerts\tdep_fix_prs\tpvr\tcode_scan\tcode_scan_langs\tsec_policy\n'
jq -r '[.name,
  (if .repo_rc != "0" then "?" elif .repo.private then "private" else "public" end),
  (if .repo_rc != "0" then "?" else (.repo.archived | tostring) end),
  (if .repo_rc != "0" then "?" else (.repo.permissions.admin | tostring) end),
  (if .repo_rc != "0" then "?" else (.repo.security_and_analysis.secret_scanning.status // "n/a") end),
  (if .repo_rc != "0" then "?" else (.repo.security_and_analysis.secret_scanning_push_protection.status // "n/a") end),
  (if .va_rc == "0" then "on"
   elif ((.va | objects | .message) // "") == "Vulnerability alerts are disabled." then "off"
   else "?" end),
  (if .asf_rc == "0" then (if .asf.enabled then "on" else "off" end) else "?" end),
  (if .pvr_rc == "0" then (if .pvr.enabled then "on" else "off" end) else "n/a" end),
  (if .cs_rc == "0" then .cs.state else "n/a" end),
  (if .cs_rc == "0" then (.cs.languages | join(",")) else "" end),
  (if .gq_rc == "0" then (.gq.data.repository.isSecurityPolicyEnabled | tostring) else "?" end)
 ] | @tsv' "$OUT"

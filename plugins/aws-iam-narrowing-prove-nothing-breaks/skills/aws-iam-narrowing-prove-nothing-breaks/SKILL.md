---
name: aws-iam-narrowing-prove-nothing-breaks
description: |
  Prove from usage records that an IAM narrowing breaks no real caller
  before it reaches prod: a new Deny, or a Condition (such as `ec2:Vpc`)
  added to an Allow. Use when: (1) a security fix narrows a role's
  permissions and you must show what the role really calls, and on what,
  (2) the narrowing already runs in another environment and you must decide
  whether that soak proves anything, (3) the policy goes onto a role that
  another party owns, (4) you are about to quote a CloudTrail count or an
  Access Advisor "never" as the evidence. Read-only.
author: Claude Code
version: 1.0.0
date: 2026-12-17
source: https://github.com/voitta-ai/skillz
source_file: skills/aws-iam-narrowing-prove-nothing-breaks/SKILL.md
---

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/aws-iam-narrowing-prove-nothing-breaks/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

# Prove that an IAM narrowing breaks nothing

## Problem

A security fix narrows what a role may do: a Deny on some actions, or a
Condition that limits an Allow to some resources. The policy diff is easy to
review. Whether the change breaks a real caller is not in the diff. It is in
what the role calls, on which resources, and what it will call next.

Each source of that evidence answers less than it seems to:

- CloudTrail Event History keeps 90 days and filters on one attribute. A count
  from a run that stopped part way looks like any other count.
- In an assumed-role event, the `Username` lookup attribute is the session
  name, not the role name.
- A resource deleted since the call cannot be described, so its VPC, tags or
  other condition values cannot be looked up the usual way.
- Access Advisor reaches back at least 400 days, but gives only the last use
  of an action: no count, no resource.
- A soak with no errors proves nothing if no call went through the narrowed
  path.

## Context / Trigger Conditions

- A change adds `"Effect": "Deny"` for some actions to a role, or adds a
  `Condition` (for example `ArnEquals` on `ec2:Vpc`, or
  `aws:ResourceTag/...`) to an Allow that exists.
- The narrowing is live in a lower environment, and the next step is to
  promote it because "no errors were seen".
- The role belongs to another party, such as a vendor's read-only role, so a
  break would be reported late or not at all.

## Solution

### 1. Write the narrowing down as the question

For each role: the actions that change, and the new bound (the condition key
and its allowed values, or "denied everywhere"). Each later step answers one
question: did this role call these actions on anything outside the bound, and
will it?

### 2. CloudTrail Event History, per action, paged to the end

```bash
aws --no-cli-pager --region <region> cloudtrail lookup-events \
  --lookup-attributes AttributeKey=EventName,AttributeValue=<Action> \
  --start-time <start> --output json
```

- `--lookup-attributes` takes only one attribute. Look up by `EventName`, then
  keep the events whose `CloudTrailEvent` JSON has
  `userIdentity.sessionContext.sessionIssuer.userName` equal to the role name.
- Page to the end, and make the run show that it did. Without `--max-items`,
  the CLI pages by itself: check its exit code. If it is not zero, the count is
  incomplete, whatever was printed. If you page by hand
  (`--max-items N --starting-token T`), loop until no `NextToken` comes back,
  and print that fact next to the count.
- Event History is per Region. Query each Region where the role can act.
- LookupEvents allows two requests per second per account and Region. For a
  read action with thousands of calls a day, time one hour of events first.
  Then take the longest window that you can page to the end, and state it. A
  complete 7-day window is better evidence than a 90-day window that stopped
  part way.
- Count by role, action and `errorCode`. Errors that already happen today,
  such as a not-found for a resource that was just deleted, are not denials. A
  denial shows up as `AccessDenied`, or as `UnauthorizedOperation` with a
  prefix that depends on the service, so match both loosely.

### 3. Resolve each resource to the value the condition tests

A Condition is decided per resource. Take the resource id from each event's
`requestParameters` (for example `groupId` for a security-group rule), and look
up the value that the condition tests. For `ec2:Vpc`:

```bash
aws ec2 describe-security-groups --group-ids <sg-id> \
  --query 'SecurityGroups[0].VpcId' --output text
```

A resource deleted since the call cannot be described. Event History indexes
resource ids, so ask it for the history of the resource itself:

```bash
aws cloudtrail lookup-events \
  --lookup-attributes AttributeKey=ResourceName,AttributeValue=<sg-id>
```

The create event (`CreateSecurityGroup`) carries the VPC id and the group
name. If the create event is older than 90 days, Event History cannot give the
value. Report the resource as unexplained. Do not guess the value from the
name.

### 4. For a controller, also read what it will do next

A controller or operator acts from its configuration. The history shows what
it did. The configuration shows what it will act on at its next reconcile.
List each input that names a resource, and resolve those resources as in step
3. For the AWS Load Balancer Controller and security groups, these inputs are:

- the Ingress annotation `alb.ingress.kubernetes.io/security-groups`
- the Service annotation `service.beta.kubernetes.io/aws-load-balancer-security-groups`
- TargetGroupBinding `spec.networking` (the security groups in `ingress[].from`)

A scanner or another third-party caller has no configuration that you can
read. The history is the only evidence. Say so in the report.

### 5. Access Advisor as the second, longer source

```bash
aws iam generate-service-last-accessed-details \
  --arn <role-arn> --granularity ACTION_LEVEL --query JobId --output text
aws iam get-service-last-accessed-details --job-id <job-id>   # repeat until JobStatus is not IN_PROGRESS
```

- Use the result only if `JobStatus` is `COMPLETED`.
- In the entry for the service, find the action in
  `TrackedActionsLastAccessed`:
  - listed with `LastAccessedTime`: the time and the Region of the last use;
  - listed without `LastAccessedTime`: no use in the tracking period (at least
    400 days, or less if the Region began to support the feature within the
    last year);
  - not listed, or the list is null: no information. IAM tracks only some
    actions of some services, and its documentation also allows a null list
    for a role that used none of them.
- Access Advisor does not see resources, so it cannot clear a Condition. It
  can show that a role never used an action at all, and that clears a Deny on
  that action.

### 6. A soak in another environment counts only if the path ran

- Start the count when the narrowing took effect, not the merge time. For a
  managed policy, that is the later of two times: when the version became the
  default version, and when the policy was attached to the role. The
  version's `CreateDate` (`aws iam list-policy-versions --policy-arn <arn>`)
  is the first time only if the version was created as the default. A version
  made the default later took effect at its `SetDefaultPolicyVersion` call.
  Take the times from the CloudTrail events `CreatePolicyVersion` (with
  `setAsDefault` true), `SetDefaultPolicyVersion` and `AttachRolePolicy`, or
  `PutRolePolicy` for an inline policy. IAM records these in `us-east-1`. If
  the time cannot be established, the soak is inconclusive.
- Require at least one successful call of each narrowed action after that
  time, and zero denials. Zero calls with zero errors proves nothing.

### 7. Attaching a policy to a role that another party owns

- Check the room under the quota: compare
  `aws iam get-account-summary --query 'SummaryMap.AttachedPoliciesPerRoleQuota'`
  with the count from `aws iam list-attached-role-policies --role-name <role>`.
  An attachment past the quota fails at apply time. Inline policies do not
  count toward this quota.
- `aws iam simulate-principal-policy --policy-source-arn <role-arn>
  --action-names <action>` shows the decision of the identity policies today.
  It does not see SCPs or RCPs.

### 8. Report the trade, not "nothing breaks"

For each role and action, give: the window and the Regions, that paging
ended, the counts by `errorCode`, each resource outside the bound and how its
value was found, the Access Advisor last use, and the configuration check.
When a caller loses something on purpose (a scanner loses a read that it uses
today), name it as the trade that the change makes.

## Verification

The evidence is complete when, for every role and action:

1. each CloudTrail query ended with exit code 0, or with no `NextToken`;
2. each touched resource resolved to a value, or is listed as unexplained;
3. a soak, if one is quoted, has at least one successful call of each narrowed
   action after the policy took effect.

After the apply, run step 2 again from the apply time: no denials, and at
least one successful call of each narrowed action. For a controller, cause a
reconcile if none happens on its own.

## Example

Two narrowings, checked on the same day:

| Narrowing | Evidence | Outcome |
|---|---|---|
| `ArnEquals ec2:Vpc` on a cluster load-balancer controller's `AuthorizeSecurityGroupIngress` and `RevokeSecurityGroupIngress` | 90 days in each Region, paging complete. Every group that the production controllers changed was in their own cluster VPC. One group had been deleted: its `CreateSecurityGroup` event, found by `ResourceName`, gave the VPC. The same fence in the development cluster, counted from when its policy version became the default: 7 successful calls, 0 errors. The current Ingress, Service and TargetGroupBinding inputs named only groups in the cluster VPC. | Safe to promote. |
| Deny `elasticloadbalancing:DescribeRules` for several third-party read-only roles | The action had thousands of calls a week from all callers, so the window was 7 days per Region, paging complete. Access Advisor at action level was the second source. | Two roles call it regularly and lose that data. The others never called it. The change states this as its trade. |

Seen in the second check: roles that never used the action still listed all of
the service's tracked actions, that action included, without
`LastAccessedTime`.

## Notes

- Event History has management events only. Data events (S3 object reads,
  Lambda invokes and others) appear only in a trail that records them.
- If the account sends CloudTrail to S3 or to CloudTrail Lake, query that for a
  window longer than 90 days.
- The same standard of evidence, for removing a secret:
  `secretsmanager-prove-no-consumer-before-destroy`.

## References

- [LookupEvents - AWS CloudTrail API Reference](https://docs.aws.amazon.com/awscloudtrail/latest/APIReference/API_LookupEvents.html)
- [GenerateServiceLastAccessedDetails - AWS IAM API Reference](https://docs.aws.amazon.com/IAM/latest/APIReference/API_GenerateServiceLastAccessedDetails.html)
- [Refine permissions in AWS using last accessed information](https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies_last-accessed.html)
- [IAM and AWS STS quotas](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_iam-quotas.html)

---
name: terraform-noninteractive-prod-apply
description: |
  Apply terraform to production from a non-interactive context (an agent, a
  script, CI) when the repo's `apply.sh` / `deploy.sh` wrapper calls
  `terraform apply` WITHOUT `-auto-approve` and therefore blocks on the
  "Enter a value:" prompt. Use when: (1) a wrapper script hangs or dies at
  the approval prompt, (2) you are about to reach for `echo yes | ./apply.sh`,
  (3) you reviewed a plan and want the apply to be that plan rather than a
  freshly recomputed one, (4) a wrapper auto-detects variables (image tag,
  version) from `terraform output` and you need to reproduce them, (5) you
  want an apply that fails loudly if state moved under you. Covers the
  approve-the-wrong-plan race that `yes |` creates, the saved-plan-file
  alternative, reproducing a wrapper's computed variables, and why a plan
  file is a secret.
author: Claude Code
version: 1.4.0
date: 2026-12-15
---

# Non-interactive terraform prod apply: use a saved plan file, not `yes |`

## Problem

You need to apply terraform to prod, but the repo's wrapper prompts:

```bash
$ ./apply.sh prod
...
Do you want to perform these actions?
  Terraform will perform the actions described above.
  Only 'yes' will be accepted to approve.

  Enter a value:      # <- hangs forever with no TTY
```

Because the wrapper ends in a bare `terraform apply`, with no `-auto-approve`:

```bash
terraform apply -var-file=env/$ENV.tfvars -var="service_version=$VERSION"
```

This is common and deliberate: CI applies **dev** with `-auto-approve`, while
**prod** is applied by a human through the wrapper, and the prompt *is* the
gate. An agent driving the same wrapper hits the gate too.

## The tempting fix, and why not for prod

```bash
echo yes | ./apply.sh prod          # works. do not do this for prod.
```

It runs. The problem is not that it fails — it is **what it approves.**

`terraform apply` with no plan file **recomputes the plan at apply time**. So
`yes` approves whatever terraform decides *at that moment*, which is not
necessarily what you read and agreed to. Between your review and the apply:

- CI may have applied on a merge,
- someone else may have applied,
- a `data` source may now read differently (a rotated secret, a new AMI, a
  changed SG),
- drift may have appeared.

You typed `yes` to a plan you never saw. On dev that is a bad day; on prod it
is an outage with your approval attached to it.

It also destroys the audit story. "I reviewed the plan and approved it" and
"I piped `yes` into a command that computed its own plan" are different
claims, and only one of them is true.

## Solution — plan to a file, apply the file

```bash
# 1. Plan, saving it
terraform plan -lock-timeout=5m -var-file=env/prod.tfvars -out=/tmp/x.tfplan

# 2. READ IT. This is the whole point.

# 3. Apply exactly that plan -- no prompt, because there is nothing left to approve
terraform apply -lock-timeout=5m /tmp/x.tfplan

# 4. Delete it (see "A plan file is a secret")
rm -f /tmp/x.tfplan
```

`terraform apply <planfile>` **does not prompt** — the approval already
happened when you chose to apply that file. So this is non-interactive
*without* bypassing any gate; it moves the gate to where a human actually is.

And it fails closed. If state moved between plan and apply:

```
Error: Saved plan is stale
The given plan file can no longer be applied because the state was changed
by another operation after the plan was created.
```

That error is the feature. `yes |` would have silently applied the new plan.

If the repo lets only the wrapper run and the wrapper takes no plan file, use
"When only the wrapper may run" below.

## Reproducing what the wrapper computes

Do not just run `terraform plan -out` and assume it matches. Wrappers usually
compute variables first, and getting them wrong plans a *different change*:

```bash
# typical wrapper body
VERSION="$(terraform output -raw service_version)"          # auto-detect!
CANARY_VERSION="$(terraform output -raw canary_version)"
terraform apply -var-file=env/$ENV.tfvars \
  -var="service_version=$VERSION" -var="canary_version=$CANARY_VERSION"
```

Read the wrapper and mirror it exactly, including any `init` it performs
(`-backend-config=env/$ENV-backend.tfvars -reconfigure` is common, and
skipping it plans against the *wrong state file* — often silently, if the
previous init left a different backend configured).

**Check whether the wrapper forwards extra args before assuming
`--auto-approve` passes through.** Some do (`terraform apply "$@"`), most do
not. Passing a flag a wrapper ignores looks like it worked and does not.

## A plan file is a secret

A saved plan contains the **cleartext values** of everything in the diff,
including data-source reads — secrets, tokens, connection strings. It is not
a summary; it is a snapshot.

- Write it **outside the repo** (`/tmp`, not the working tree) so no
  `git add -A` can catch it. Add `*.tfplan` to `.gitignore` regardless.
- Delete it after applying.
- Never attach one to a PR, an issue, or a chat message.
- A plan file also **freezes secret values at plan time**. If a secret rotates
  between plan and apply, the apply writes the stale one. Keep the window
  short, and re-plan rather than reusing a plan file from yesterday.
- **`terraform show -json <planfile>` is as secret as the plan.** It prints
  sensitive values in clear text, so the JSON is a second copy of everything the
  plan holds - and it is the copy people keep, because it looks like analysis
  output rather than a credential.

  Measured 2026-10-01: every saved-plan JSON rendered from a config whose
  provider auth came from a secrets-manager data source contained the provider
  token - 18 files across two sessions, 5 of them holding a token still live for
  another 4 hours.

  Write it to scratch and delete it together with the plan. If a record is
  needed, keep only addresses and actions:

  ```bash
  terraform show -json "$PLAN" | jq '[.resource_changes[] | {address, actions: .change.actions}]'
  ```

  And grep for token shapes before sharing anything derived from it.

## Guarding a saved plan, and two ways the guard lies

A saved plan is only as safe as the guard that reads it. Both traps below
produced FALSE POSITIVES that refused a correct apply - the right direction for
a guard to fail, but each cost a cycle, and the second is a plain bash bug.

**Terraform's own continuation line shares the action-line prefix.** A guard
that whitelists resource addresses by grepping `^  # ` also matches the
explanation terraform prints underneath:

```
  # aws_lb_target_group.example[0] will be destroyed
  # (because index [0] is out of range for count)
```

So "is every action line one I expect?" answers NO on a plan containing only
expected actions. Exclude the continuation:

```bash
grep -E '^ {1,2}# ' plan.txt | grep -v '^  # (because' | grep -v '<expected address>'
```

**`grep | head` returns head's status, which is always 0.** This always sets
FAIL:

```bash
grep -E 'image .*->' plan.txt | head -3 && FAIL=1     # WRONG
```

Use `grep -q` in an `if`, with no pipe:

```bash
if grep -qE 'image .*->' plan.txt; then echo "GUARD: image change"; FAIL=1; fi
```

A guard that held, for an expected 0 add / 0 change / 1 destroy:

```bash
FAIL=0
grep -qE '^Plan: 0 to add, 0 to change, 1 to destroy\.$' plan.txt || FAIL=1
U=$(grep -E '^ {1,2}# ' plan.txt | grep -v '^  # (because' | grep -v '<expected address>' || true)
[ -n "$U" ] && FAIL=1
if grep -qE 'image .*->' plan.txt; then FAIL=1; fi
[ "$FAIL" -ne 0 ] && { echo "NOT APPLYING"; exit 1; }
terraform apply -auto-approve "$PLAN"
```

**`^  # ` with two spaces misses `removed` / forget lines.** A resource leaving
state without being destroyed prints with a **one-space** prefix:

```
 # <address> will no longer be managed by Terraform
```

so a guard anchored on two spaces **undercounts a plan that forgets resources** -
reported on a real prod plan carrying 6 forgets the grep never saw. Forgetting
is the one action a guard most needs to see, because nothing is created or
destroyed and the plan summary line does not count it.

Match `^ {1,2}# ` (above), or match the wording explicitly:

```bash
if grep -q 'will no longer be managed by Terraform' plan.txt; then
  echo "GUARD: plan forgets resources"; FAIL=1
fi
```

Reported by a peer session from a measured prod plan; the widened pattern is
correct either way, since it is a superset of the original.

**Why `image .*->` is worth guarding on even when images are not the subject.**
A wrapper taking POSITIONAL arguments and passing no flags through turned
`./plan.sh prod -no-color -out=p.tfplan` into
`-var="service_version=-no-color"`. The plan read as ordinary drift - `4 to
change`, Deployments updated in place - while actually setting every prod pod's
image tag to the literal string `-no-color`. It was caught only by opening the
deployment diff. So: guard that no image changes, and confirm the wrapper
echoed a real version.

## When only the wrapper may run: answer the prompt through a FIFO

Some repos allow a prod apply only through the wrapper, with no direct
`terraform` command. The saved plan above then has nowhere to go, because the
wrapper's own `terraform apply` line takes no plan file. (The `-var` flags are
not what blocks it: terraform 1.14.5 accepts them next to a saved plan when
each value equals the one in the plan, and refuses a different value with
`Can't change variable when applying a saved plan`.) `echo yes |` still
approves a plan you have not seen. The way out is to let the wrapper print its
plan, read it, and answer afterwards, through a named pipe you control:

```bash
F=$SCRATCH/apply.fifo; LOG=$SCRATCH/apply.log      # SCRATCH: outside the repo
rm -f "$F"; mkfifo "$F"
(sleep 1800 > "$F") &       # holds the write end open: EOF at the prompt cancels the apply
HOLDER=$!
./apply.sh prod "$V1" "$V2" < "$F" > "$LOG" 2>&1; echo "exit=$?" >> "$LOG"   # the same arguments, in the same order, as the reviewed plan
kill "$HOLDER"; rm -f "$F"
```

Run it in the background. The answer is a second command, so write `$F` out as
a path there: an agent's shell does not keep variables between calls.

1. Wait until the log shows `Enter a value:`.
2. Compare the plan on screen with the plan you reviewed (`plan.txt`, the
   output of the repo's plan command), as whole text. Terraform colors a
   redirected log unless told not to, so strip the color codes on both sides:

   ```bash
   blk() { sed $'s/\x1b\\[[0-9;]*m//g' "$1" | awk '/^(Terraform will perform the following actions:|Changes to Outputs:)/{p=1} /^(─|Do you want to perform)/{p=0} p'; }
   blk plan.txt > reviewed.blk; blk "$LOG" > printed.blk
   [ -s reviewed.blk ] && diff reviewed.blk printed.blk && echo SAME
   ```

   The block runs from `Terraform will perform the following actions:` (or
   `Changes to Outputs:`, when only outputs change) to the rule line that ends
   a plan, or to the approval question in the log. It holds every action, every
   forget line, every output change and every attribute value terraform shows.
   It does not show sensitive ones: a changed sensitive attribute or output
   prints as `(sensitive value)` whatever the value, so a secret that rotated
   between the review and the prompt still reads as SAME. If the printed block
   has a `(sensitive value)` line (or a block whose contents "will not be
   displayed"), SAME covers only the rest: confirm that each such value's source
   has not changed since the review, or answer `no`. `[ -s ]` keeps
   an empty review (a wrong path, a header worded differently) from reading as
   a match. Do not stop at the `Plan:` line, and do not compare only its count
   and the sorted `# ... will be` lines. A reviewed `"one" -> "two"` against a
   printed `"one" -> "three"` gave the same `Plan:` line and the same action
   lines; `will be|must be` does not match `will no longer be managed by
   Terraform`, which the `Plan:` count leaves out; and a block that ends at
   `Plan:` misses the `Changes to Outputs:` that terraform prints after it, so
   a changed output passed as SAME.
3. Only on SAME: `echo yes > /path/to/apply.fifo`. A difference means no answer
   yet: read "A difference is not always a bad plan" below. Any answer but `yes`
   cancels: `no` prints `Apply cancelled.`, and EOF prints `Error: error asking
   for approval: EOF`. Both exit 1 and leave state alone (terraform 1.14.5). If a
   second `Enter a value:` appears later, the wrapper retried and re-planned:
   the plan on screen is one you have not read, so answer `no` and review again.
4. Success is `Apply complete!` in the log. `exit=0` is the wrapper's status,
   not terraform's. The log holds the printed plan, so the plan-file rules above
   apply to it: outside the repo, deleted after the apply, never pasted into a
   chat.

Why the answer lands on the plan you read: after `yes` terraform applies the
plan it printed, not a new one. With the configuration and an upstream data
source both changed during the wait, `yes` still applied the printed values. It
also keeps the state lock while it waits at the prompt: a second `terraform plan
-lock-timeout=0` run during the wait failed with `Error acquiring the state
lock` (local backend), so nothing else can apply in between. The 1800 seconds
are a deadline on the review: when the holder's `sleep` ends, the prompt reads
EOF and the apply is cancelled, so a forgotten session does not hold the lock
for ever.

What it does not give you is the `Saved plan is stale` failure. The wrapper
computes a fresh plan on every run, so the diff is the whole gate; skip it and
this is `yes |` with extra steps.

Reported by a peer session from a prod apply (2026-12-15): the prompt came 27
seconds after launch, there was one prompt, the 22 action lines matched the
reviewed plan, and the apply completed.

**A difference is not always a bad plan.** In that apply, a whole-block compare
run afterwards, between the plan reviewed 12 minutes earlier and the plan
printed at the prompt, differed in exactly one place: the
`elbv2.k8s.aws/checkpoint` and `checkpoint-timestamp` annotations of a
`kubernetes_manifest` TargetGroupBinding that the plan was destroying. The load
balancer controller had reconciled the object 207 seconds after the plan. The
action lines, the `Plan:` line and every other value matched. A resource that
terraform shares with a controller can change between plan and apply on every
reconcile, so a strict compare answers `no` to a plan that was fine, and a
re-plan can hit the same churn. Do not loosen the compare to skip lines: a
skipped line is a blind spot. Read the diff instead. If every differing line is
an attribute the controller writes and the action on the object is the same,
show the diff to whoever approved the reviewed plan and answer `yes` on their
word. Any other difference, or nobody to ask: answer `no` and review the printed
plan as a new plan.

**An apply can report fewer changes than its plan.** A module's `depends_on`
defers the data sources inside it to apply time, so a resource that reads one is
planned as an in-place update to `(known after apply)`, and the update is
dropped if the value read turns out unchanged. A local test on terraform 1.14.5
planned `2 to change` and applied `1 changed`; the prod apply above planned 6
and applied 2. Check the result by address, not by count.
`terraform-depends-on-defers-data-source-forced-replacement` covers the planning
side.

## Checklist

1. Read the wrapper. Note its `init` flags and any computed vars.
2. `init` exactly as it does.
3. `plan -out=/tmp/<name>.tfplan` with the same vars.
4. **Read the plan.** If it shows changes beyond what you intend, decide
   full-vs-targeted deliberately rather than shrugging.
5. Get human approval on *that* output if the change is production-facing.
6. `apply /tmp/<name>.tfplan`.
7. `rm` the plan file.
8. If your org requires a deploy announcement, note that a genuinely no-diff
   apply (`0 added, 0 changed, 0 destroyed`) usually does not qualify — check
   the rule rather than announcing reflexively.

## When `yes |` is fine

Dev, throwaway environments, and anywhere a wrong apply is cheap and
reversible. The distinction is not interactivity — it is whether approving an
unseen plan is acceptable. On prod it is not.

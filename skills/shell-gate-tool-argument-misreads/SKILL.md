---
name: shell-gate-tool-argument-misreads
description: |
  Audit a gate that allows, cards or scopes an agent's shell commands by reading
  a tool's subcommand and target from the command's words ("`gh pr view` is a
  read", "`-R owner/repo` is the target"). The gate can agree with the shell on
  every byte and still be wrong, because the TOOL has a grammar of its own: an
  option before the subcommand takes the next word as its value (gh, npm, aws,
  git), so the subcommand that runs is a later word; short flags cluster; aws
  accepts any unambiguous prefix of an option name; a repository-shaped word
  inside another option's value is not the target. Use when: (1) you own or
  review a read-versus-write classifier, or a repository, account or host scope
  check, for gh, git, aws or npm commands; (2) the gate finds the subcommand as
  "the first words that are not options"; (3) you need proof of which
  subcommand a tool ran without running a write; (4) you are writing the fix and
  must decide what to refuse; (5) you are about to cite example commands in
  release notes or an advisory. Covers the layer that
  shell-gate-differential-testing cannot see, because that method stubs every
  program.
author: Claude Code
version: 1.0.0
date: 2026-12-31
source: https://github.com/voitta-ai/skillz
source_file: skills/shell-gate-tool-argument-misreads/SKILL.md
---

# Shell gate: what the tool reads is not what the gate reads

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/shell-gate-tool-argument-misreads/SKILL.md`). Updates go through the
> repo's worktree + PR workflow - open an issue, branch, PR.

## Problem

A gate for an agent's shell commands answers two questions from the words of a
command. Which subcommand is this: a read runs without approval and a write
asks. And what does it reach: the repository, account or host must be inside
the scope of the channel or the user. Both answers are guesses about what the
tool will do with those words. Parsing the shell correctly does not make the
guesses right. Each tool has an option grammar of its own, and the gate's short
model of it ("skip the options, take the next two words") is wrong in ways that
the tool's documentation does not point out.

The published case is GHSA-2mg2-67qh-j46g. `gh pr --body view merge 5 --squash`
was granted as the read `gh pr view`, and gh ran `gh pr merge 5 --squash` with
`view` as the body. The review that followed found the four groups below, in a
gate whose agreement with the shell was already tested before every release. A
set of 624 commands written from the groups had 247 wrong verdicts on the
release before the fix and none after it.

## Context / Trigger Conditions

- Gate code that finds a subcommand by skipping the words that start with `-`.
- One table of "options that take a value" for all subcommands of a tool.
- A scope check that looks in every word for `-R`, `OWNER/REPO`,
  `repos/OWNER/REPO` or a URL.
- A scope check that splits the command text itself, and does not use the parse
  that the grant decision used.
- A scope check that follows `cd` to find the checkout a command runs in, or
  that reads only the remote named `origin`.
- Release notes or an advisory that will cite example commands.

## Solution

### 1. Test these four groups

The results below are for gh 2.107.0, npm 11.3.0, aws-cli 2.27.35 and
git 2.39.5.

**A. Which subcommand runs.** An option before the subcommand takes the next
word as its value, so the subcommand is a later word.

| Shape | What the tool does | Proof with a read |
|---|---|---|
| `gh pr --body view merge 5` | gh gives the next word to any `--name` without `=`, and to any two-character `-x`, that the command at that level does not know as a boolean. `merge` runs. | `gh pr --json view list -R cli/go-gh --limit 1` answers `Unknown JSON field: "view"`, so `list` ran. |
| `npm --loglevel ls install left-pad` | `install` runs. | `npm --loglevel ls root` and `npm --prefix ls root` run `npm root`. |
| `aws s3 --quer ls rm s3://bucket/key` | aws accepts any unambiguous prefix of an option name. `--quer` is `--query` and takes `ls`; `rm` runs. | `aws configure --quer list get region` runs `configure get region`. |
| `git --shallow-file fetch push origin main` | `push` runs. A scope check that skips an unknown option reads a fetch. | `git --shallow-file fetch log -1 --format=%h` prints a commit. |
| `gh api -iq repos/in/scope/x user/repos -f name=x` | `-iq` is `-i -q <expression>`. The first path is the expression and the second is the endpoint, and a field makes the request a POST. The POST was not run. | `gh api -iq .name repos/cli/go-gh` prints the response headers and `go-gh`. |

npm also reads `npm --json=install ls left-pad` as `npm install ls left-pad`,
so `--name=value` is not safe there either.

Not every write can be reached this way. The option must be one that the later
subcommand accepts with a value. `gh repo delete` has none, and gh rejects the
command with `unknown flag`.

**B. Which target it reaches.**

- A target-shaped word that is the value of another option:
  `gh pr merge 5 --body repos/mine/repo/x`, `--body --repo=mine/repo`,
  `-b -R mine/repo`, `--body GH_REPO=mine/repo`. The merge goes to the
  repository of the checkout, which nothing checked.
- A decoy before the operand: `gh repo edit --description mine/x other/repo`.
- A bundled short flag: `gh pr merge 5 -sdR other/repo`. Proof:
  `gh pr view 1 -cR cli/cli` works.
- A short flag that takes a value in one subcommand and is a boolean in
  another (`-s`, `-c`, `-l`, `-a`, `-m`, `-r`):
  `gh pr merge -s <URL of a pull request elsewhere>`.
- The same repository written another way: `github.com/other/repo`, a URL, and
  a URL with a port, a user, an upper-case host or a percent-encoded letter
  (`https://github.com:443/other/repo/pull/5`, `%6fther`). gh parses the URL
  and goes where it says. A check that compares text does not.
- A bare name, as in `gh repo archive some-repo`, is a repository of the
  token's owner. `gh repo list` with no owner lists theirs.
- An option that names a second repository or an owner: `--branch-repo`,
  `gh label clone other/repo`, `--org`, the source in `gh repo sync -s` and the
  template in `gh repo create -p`.
- Another host: `gh repo view other.example/o/r`, an item's URL on another
  host, `--hostname`, `GH_HOST=`. gh did not attach `GH_TOKEN` to a host other
  than github.com (measured with a dummy value and a reserved host name: the
  `Authorization` header was empty). The advisory reports that it does attach
  `GH_ENTERPRISE_TOKEN` to every other host.
- aws: `--profile` may be written `--p` or `--profil`, and of two the last one
  wins. Proof: `aws configure list --p zzz-no-such-profile` fails with
  `The config profile (zzz-no-such-profile) could not be found`.
  `--endpoint-url`, also as `--endpoint` and `--e`, sends the signed request to
  the host it names. `AWS_CONFIG_FILE=` and `AWS_ACCESS_KEY_ID=` before the
  command change the account too.
- A word passed on to another tool. What follows `--` in
  `gh repo clone OWNER/REPO -- ...` goes to `git clone`, and git's
  documentation names settings that hold a command to run (`core.fsmonitor`,
  `credential.helper`, `core.sshCommand`), so `-- -c core.fsmonitor=./x` is a
  program. This one was read, not run. `git clone -c url.<A>.insteadOf=<B> <B>`
  clones A.
- A rule on an API path that compares the end of the text:
  `repos/o/r/transfer?x=1`, the same with `#x`, with a quote inside the word,
  or with a percent-encoded letter.

**C. Which text the check reads.** A scope check that splits the command text
with a lexer of its own is open to every difference from the shell, even when
the grant layer parsed the command correctly.

- A quoted word that is only punctuation ends the command for the check:
  `gh pr merge 5 --body ';' -R other/repo`. The `-R` is never read. The same
  with `'|'`, `'&&'`, `'('` and a backquote.
- A `#` inside a word starts a comment: `--body fix#1 -R other/repo`.
- A quoted option is not seen as that option: `"--profile" prod`,
  `--pro""file prod`, `$'-R' other/repo`.
- A command inside a quoted `$( )` is not read.
- Text that is handed to a shell (`bash -c "..."`, `eval`, `printf ... | sh`),
  and a target that the shell works out (`gh repo delete "$r"`), count as no
  target.

**D. Where it runs.** A check that follows the directory to find the checkout
must follow it as the shell does.

- A `cd` that does not run, or runs in a shell of its own:
  `cd other; true || cd ../mine; gh issue list`, the same with
  `echo x | cd ../mine`, and `cd ../mine & git log -1`.
- `cd -` after a `cd` that failed; the same with `pushd` and `popd`.
- A `cd` that the check does not see: `time cd ../other; ...`,
  `command -p cd ../other; ...`, and a function that calls `cd`.
- A `cd` that moves nothing, or moves elsewhere: after `enable -n cd`, and with
  `CDPATH` set by `: ${CDPATH:=/elsewhere}`, where no word shows an assignment.
- `GIT_DIR` set by `export`; and `GIT_DIR=` read from a word that is only the
  value of an option, which points the check at the wrong checkout.
- Only `origin` is checked, and the command contacts another remote:
  `git fetch upstream`, `git fetch --all`, `git remote update`, or a bare
  `gh pr list` in a checkout with two remotes.

What `/bin/sh` does with each form in D was measured with texts that only
print, in an empty directory, on bash 3.2.57.

### 2. Prove it without running a write

1. Put a read or a local subcommand in the place of the write, with an option
   that it accepts, and choose an option whose wrong value gives an error you
   can recognise. The error names the word that the option took, and that shows
   which word was the subcommand.
2. Read from public repositories. For a host test use a reserved host name and
   a dummy token, and filter the tool's debug output before it reaches a log,
   because it prints headers.
3. Ask the gate for its verdict by calling its functions. Do not run the
   command. For each command under each policy, record one of three: it runs
   with no approval, it asks and then runs, it is refused.
4. Write down the version of each tool. Option tables change with them.

### 3. Rules for the fix that held

- One reader. The scope check reads the words that the shell will run, from the
  same parse as the grant decision. Text that it cannot read, or that is handed
  to a shell, and that names the tool, is refused under a scope.
- Before the subcommand only options from a table for that tool may stand, each
  known to take a value or not. Any other option asks for approval. For npm no
  option may stand there.
- Read every place where a target can stand, second repositories too, and
  refuse a word that the shell works out where a target stands.
- Every remote that a git command may contact must be in scope.
- Another host is refused under a scope, and asks for approval without one.
- Say in the documentation what the check still does not read: a script or an
  interpreter, a git alias or a setting that runs a program, an ssh host alias,
  `insteadOf`, the URLs of submodules. A textual guard ends somewhere, and the
  operator must know where.

### 4. Before you publish

- Judge every command that you cite on the old code and on the new code. In the
  published case several claims in the draft release notes were wrong. One
  example had been refused before the fix too. One ratio was taken against the
  wrong baseline. One "refused before, and still" was contradicted by a replay.
- Replay a corpus of real commands through the old gate and the new one, and
  count the changes in both directions. There, of 7,995 git and gh commands,
  463 that had passed were refused by the fix, and 120 that had been refused
  passed. Most of the new refusals had an unknown option or a word that the
  shell works out before the git subcommand (`git -C "$d" ...`), or a target
  that cannot be told from the text. Give the operators that number.
- If the scope check runs only after a command is approved, a stricter check
  means more commands that are approved and then blocked. Say so in the notes.
- Keep the findings in a private advisory until the fix is released and
  installed. On GitHub: fix in the advisory's private fork, open a short public
  pull request with the same tree, release, install, then publish.
  `PATCH /repos/{owner}/{repo}/security-advisories/{ghsa_id}` with
  `state=published` publishes it. The fork's pull request was closed first
  (publishing with one open was not tried). The private fork answered 404 right
  after, so check before that a local clone holds its branch.

## Verification

On the fixed gate every shape above asks for approval or is refused, under each
policy, and everyday commands in scope (`gh pr list -R mine/repo`,
`git status`) still run with no approval. Judge the same rows on the release
before the fix as well: a row that was already right there proves nothing about
the fix.

## Notes

- `shell-gate-differential-testing` finds where the gate's parser and the shell
  disagree. It stubs every program, so it cannot find a shape of group A or B.
  Use both.
- A rule that matches the literal start of a command (`gh pr view ` as a
  prefix) is not open to the shapes of group A shown here. The trouble starts
  when a gate skips options to find the subcommand.
- gh picks among the remotes of a checkout, and not always `origin`. That was
  read from its source and not measured.
- The tables are for the versions named above. A later version of a tool can
  add an option, and an option that a subcommand takes with a value is a new
  shape of group A.

## References

- [GHSA-2mg2-67qh-j46g](https://github.com/voitta-ai/shmobster/security/advisories/GHSA-2mg2-67qh-j46g):
  every shape, and what was measured for each.
- [shmobster v0.135.0](https://github.com/voitta-ai/shmobster/releases/tag/v0.135.0):
  the fix and the numbers of its replay.

## Related

- `shell-gate-differential-testing` - the shell layer of the same gate.
- `guarantee-path-census` - the same idea for any rule: list every path to the
  guarded output, not only the place where the decision is made.
- `permission-gate-allow-list-not-decisive` - which gate refused, when more
  than one is active.

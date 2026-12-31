---
name: fresh-install-rehearsal-on-own-machine
description: |
  Rehearse a project's documented fresh install on the maintainer's own Mac as
  if it were another person's, so that the README's commands run for real and
  nothing reaches the live install: an empty environment, a scratch HOME, the
  system PATH, clones without credentials, the stock interpreter and a
  stand-in for `launchctl`. Use when:
  (1) an issue asks to remove assumptions about the maintainer's host, or to
  show that the README alone is enough, and there is no second machine;
  (2) a documented install command fails only in a clean shell, for example
  `pip install --require-hashes` that ends in "No matching distribution found"
  on the stock `python3`;
  (3) the install script calls `launchctl` on a host that also runs the live job;
  (4) the first start stops at one unset variable at a time and you must count
  the stops;
  (5) the project's self-check fails only in the scratch tree, on a sandbox or
  write assertion.
author: Claude Code
version: 1.0.0
date: 2026-12-31
source: https://github.com/voitta-ai/skillz
source_file: skills/fresh-install-rehearsal-on-own-machine/SKILL.md
---

# Rehearse a fresh install on your own machine

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/fresh-install-rehearsal-on-own-machine/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

## Problem

Install docs are written on the machine where the project already works. That
machine supplies things that the docs do not name: a newer Python first on
PATH, a login to the code host, exported variables, a sibling checkout at the
right tag, a shell profile. The next operator has none of them. The docs are
tested only when that operator installs, and each gap costs a hand fix.

A second machine is the real test, and it is often not at hand. A clean shell on
the same machine finds many of the gaps, and it can run again after every fix.

## Context / Trigger Conditions

- "Remove assumptions about my host", "a fresh install must follow the README
  alone", or a list of hand fixes from the last install by another person.
- An install command that works in your terminal and fails for someone else.
- The host also runs the live service. Nothing in the rehearsal may reach its
  checkout, its job or its state.

## Solution

### 1. Build the clean shell

```bash
R="$HOME/install-rehearsal"      # not under /tmp or $TMPDIR: see step 5
mkdir -p "$R/home" "$R/tmp" "$R/bin"
clean() {
  env -i HOME="$R/home" TMPDIR="$R/tmp/" USER=operator SHELL=/bin/zsh \
    GIT_TERMINAL_PROMPT=0 PATH="$R/bin:/usr/bin:/bin:/usr/sbin:/sbin" "$@"
}
```

`env -i` drops every exported variable. The scratch HOME has no dotfiles, so
there is no git identity, no host login and no tool config. The PATH has no
package manager's directory. `SHELL` is the default of a new macOS account; set
it so that a doc that says "add it to your `~/.bash_profile`" is read against
the shell the operator has.

`$R/bin` is first on PATH and starts empty. It takes the stand-in of step 7 and,
later, one symlink per tool that the docs tell the operator to install.

### 2. Clone without credentials

```bash
clean git -c credential.helper= clone https://github.com/<owner>/<repo>.git "$R/<repo>"
```

An empty HOME is not enough here. On a Mac with the Command Line Tools, a system
file still names a helper:

```
$ clean git config --show-origin --get-all credential.helper
file:/Library/Developer/CommandLineTools/usr/share/git-core/gitconfig	osxkeychain
```

`-c credential.helper=` empties that list. Whether the helper would reach your
keychain from the scratch HOME was not tested; the flag makes the question moot.

Read the exit status. A public repository gives 0. One that needs credentials
gives 128 and `fatal: could not read Username for 'https://github.com':
terminal prompts disabled`, at once and without a prompt.

Clone every repository that the docs tell the operator to clone, and every one
that an example config points at: sibling tools, plugin and skill repositories.
Then note the commit of each clone. If the code pins a tag of a sibling and a
short form of the docs leaves out the checkout, the clone is at the head of the
default branch.

### 3. Run the install commands as written, with the stock interpreter first

Copy each command from the docs. Do not repair one on the way: a repair is a
finding.

Run first with nothing added to PATH. `python3` is then `/usr/bin/python3`,
which was 3.9.6 on the Mac used here. Against a lock file with hashes, the
documented line failed with exit status 1 and these two lines (pip 21.2.4):

```
ERROR: Could not find a version that satisfies the requirement <package>==<pin> (from versions: ...)
ERROR: No matching distribution found for <package>==<pin>
```

Nothing in the message names Python. The list of versions that pip prints stops
before the pinned one. It reads like a broken lock file.

Then give the clean shell the interpreter that the docs name, and run again:

```bash
mv "$R/<repo>/.venv" "$R/venv-failed"            # keep the evidence, start again
ln -s "$(command -v python3.12)" "$R/bin/python3"
```

To learn whether the lock resolves on another interpreter without an install,
make a throwaway venv with it and run
`pip install --dry-run --require-hashes -r requirements.txt` (pip 22.2 or
later). Exit status 0 means that every pin has a file for that interpreter.

### 4. Run the project's own check

Run the self-check or test command that the docs give, in the clean shell. Record
the last line of output and the exit status. If the docs do not say what a pass
looks like, that is a finding: a suite that tests its error paths prints
tracebacks before the line that says OK.

### 5. Keep the tree out of temp directories if the project confines writes

A project with a sandbox, or with any rule about where a command may write,
treats the temp directory as a place where writes are allowed. In a tree under
`/tmp`, `/private/tmp` or `$TMPDIR`, a check that expects a write outside the
project tree to be refused sees the write allowed, because the path outside is
still inside the temp directory.

Measured: with the clone and the scratch HOME under `/private/tmp`, the
self-check failed on such an assertion. With both moved under the real home
directory, the same commit passed. That failure belongs to the rehearsal. Do not
report it as a finding.

### 6. Start the service up to its first network call, and count the stops

Do not run the real entry point. It connects with whatever the config names.

Write a short probe that imports the modules the entry point imports and calls
its start-up checks in the same order, and that ends before the first call to a
network client. Copy the example config as the docs say, and run the probe in
the clean shell.

- When the start stops at an unset variable, add a dummy value for that name to
  the command and run again. Count the runs. The count, the order and the text of
  the error are the finding.
- When the config loads, leave the placeholders of the example in place. Read
  what the start says about each one: a path that does not exist and gives no
  warning, a feature that is on by default against a placeholder name, a check
  that only warns where a later script refuses.

Use dummy values only. Never copy the live config or a real secret into the
rehearsal.

### 7. Put a stand-in for `launchctl` first on PATH

First read the service script. `grep -n launchctl` must show calls by bare name
only. A call to `/bin/launchctl` does not go through PATH: do not run a verb that
makes one.

```bash
cat > "$R/bin/launchctl" <<'EOS'
#!/bin/sh
case "$1" in
  getenv) exit 0 ;;
  print)  exit 113 ;;
  setenv) echo "stand-in: setenv $2 <value withheld>" >&2; exit 0 ;;
  *)      echo "stand-in: would run: launchctl $1 $2 $3" >&2; exit 0 ;;
esac
EOS
chmod +x "$R/bin/launchctl"
```

The stand-in answers as a host where no variable is set and no job is loaded:
`getenv` prints nothing, and `print` ends with 113, the status of a job that
launchd does not know. It never prints a value given to `setenv`. No verb
reaches the real launchd.

Now run each verb of the service script in the clean shell: install, status,
the verb that asks for secrets, upgrade. The plist goes to
`$R/home/Library/LaunchAgents`. Run `plutil -lint` on the plist that the docs
tell the operator to make from a sample.

### 8. Read what the commands cannot reach

Some assumptions are in text that no command runs. Search the tree for:

- home layouts (`~/<dir>/...`, `/Users/`) in docs, example configs and
  comments, and in text that the program prints or sends to a model;
- the maintainer's workspace, account and host names;
- tools that the docs name without a link;
- a literal that the docs repeat from the code, such as a pinned tag or the
  lowest interpreter version: list every place, and check whether a test ties
  them to the code;
- a short form and a long form of the same install that differ;
- claims that go stale: an issue "still open", a version that "is what is
  tagged", "nothing in it has changed";
- every variable that the example config needs, against what an operator with
  one vendor has.

### 9. Report

For each finding give the command, the exit status and the line that decides
it, and say whether it was run or only read. List the things that were checked
and found to be fine too.

## Verification

- The live job is as it was: `launchctl print gui/$(id -u)/<label>` shows it
  running, `ps -o lstart= -p <pid>` gives a start time before the rehearsal, the
  real plist has its old modification time, and the live checkout has the same
  HEAD and status.
- Each verb that changes something printed a line that starts `stand-in:`.
- The clean shell is clean: `clean env` prints the six names of step 1 and no
  other, and `clean sh -c 'command -v launchctl python3'` gives the stand-in
  and `/usr/bin/python3`.

## Example

One rehearsal of a launchd-run Python service, on macOS, used about 600 MB of
disk:

- The project and a sibling tool cloned without credentials. The sibling was 6
  commits past the tag that the code pins, because the short form of the docs had
  no checkout. The start only warned; the upgrade script refuses until the
  sibling is moved.
- The stock `python3` failed the install with the two lines of step 3. The
  steps said `python3`; the lowest version was in a summary block only.
- The example configs needed 11 variables, and the start named one at each run:
  11 runs before the config loaded. The error pointed at a tool that the docs
  did not link.
- The start-up line that the docs tell the operator to look for went to a log
  file that the script's `logs` verb does not show.
- The self-check failed under `/private/tmp` and passed in 40 seconds under the
  home directory.
- The stand-in took install, status, secrets and upgrade. The live job's process
  had started hours before the rehearsal and was still the one running after it.

## Notes

- **What the rehearsal cannot show:** steps in a vendor's console, real
  credentials, another macOS version or CPU, the operator's own profile,
  permission prompts, and how launchd passes the environment to the job. The
  first install on another machine is still the test.
- The scratch HOME has no pip cache, so every file is downloaded again. A venv
  of 64 packages took 377 MB. Keep one venv per interpreter and delete the tree
  when the work is done.
- Delete with one plain command that names the full path. An agent host refused
  a call that put `rm -rf` inside an `sh -c` script; the directory was moved
  aside and deleted later.
- Only macOS and launchd were tried.

## Related

- `launchd-service-upgrade-replica-rehearsal` - the upgrade script of the same
  kind of service, on a replica of the live install. Its stand-in passes `print`
  to the real launchd, because the upgrade must see the live job. This one must
  not.
- `agent-doc-drift-audit` - the same reading as step 8, for docs that agents
  load.

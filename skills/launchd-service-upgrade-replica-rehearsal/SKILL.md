---
name: launchd-service-upgrade-replica-rehearsal
description: |
  Rehearse the upgrade or deploy script of a live launchd service on a replica of the install, so that its real fetch, merge, dependency install and self-check run and only the restart does not. The replica is a clone of the checkout, an APFS clone of the venv, and a `launchctl` stand-in first on PATH. Use when:
  (1) an upgrade script must run on a host whose install is many versions old, and the published commands were tried only from newer versions;
  (2) the script stops at its first check in a scratch clone, because `launchctl print` shows the job running from another directory;
  (3) a rehearsal that stubbed the installer or the self-check proved nothing about them;
  (4) you must know what the upgrade leaves behind (changed packages, files that a self-check writes) before it runs on the live install.
author: Claude Code
version: 1.0.0
date: 2026-12-28
source: https://github.com/voitta-ai/skillz
source_file: skills/launchd-service-upgrade-replica-rehearsal/SKILL.md
---

# Rehearse a launchd service's upgrade script on a replica

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file: `skills/launchd-service-upgrade-replica-rehearsal/SKILL.md`).
> Updates go through the repo's worktree + PR workflow - open an issue,
> branch, PR.

## Problem

An upgrade script for a service that runs from a git checkout does several
things in one run. It checks that the service is idle, moves the checkout,
installs the dependencies, runs a self-check and restarts the service. On the
live host, its first run is the real one. A failure in the middle leaves a
moved checkout under an old process.

A scratch clone alone does not rehearse it. A careful script asks the
supervisor first: is the job loaded, and does it run from this checkout? In a
scratch clone the answer is no, and the script stops at its first check.

Stubbing every external command gets past that check. But then the install and
the self-check are stubs too, and those are the steps most likely to fail on an
old install.

## Context / Trigger Conditions

- macOS. The service runs under launchd, from a git checkout with a venv in it.
- The script reads `launchctl print <domain>/<label>` (pid, state, working
  directory) and ends with `launchctl kickstart`.
- The install on this host is older than the versions the procedure was tried
  from, or the host differs from them (OS version, Python, shell).
- A half-done upgrade or an unplanned restart on this host has a cost.

## Solution

### 1. Read how the script uses the supervisor and the venv

Do this before anything runs. Four findings stop the rehearsal:

- **The script calls `/bin/launchctl` by its full path.** A stand-in on PATH is
  then never used, and the script's restart is a real restart of the live
  service. `grep -c '/bin/launchctl' <script>` must print 0. A script that
  sets PATH itself has the same effect.
- **The script runs a console script from the venv** (`.venv/bin/pip`,
  `.venv/bin/<tool>`). In a copied venv, the first line of such a file still
  names the interpreter of the live venv, so `.venv/bin/pip install` in the
  replica changes the live venv. `.venv/bin/python -m pip` is safe (see step 2).
- **The script activates the venv** (`. .venv/bin/activate`, `source`). In a
  copied venv, `activate` still sets `VIRTUAL_ENV` and PATH to the live venv.
  After it, `python` is the interpreter of the live venv, and both `pip install`
  and `python -m pip install` change the live venv.
- **The script signals the service** (`kill`, `pkill`, `killall`). The stand-in
  gives the script the pid of the live job, and `kill` is a shell builtin, so a
  stand-in on PATH never sees it. `kill -0` only asks whether the process is
  there. Every other signal reaches the live service.

Also list every path that the script takes from the supervisor's answers (a log
path, an environment value). The stand-in rewrites one line only. Every other
path still points at the live install, so make sure that the script only reads
there.

### 2. Build the replica

```bash
LIVE=<live checkout>
REPL=<scratch>/replica
STUBS=<scratch>/stubs

git -C "$LIVE" fetch --tags origin      # refs only: the replica's origin is the live checkout
git clone -q "$LIVE" "$REPL"            # starts at the commit of the live checkout
cp -c -R "$LIVE/.venv" "$REPL/.venv"    # APFS clone: no copy time, no space until a file changes
install -m 600 "$LIVE/<config>" "$REPL/<config>"
install -m 600 "$LIVE/<state>" "$REPL/<state>"
trap 'rm -f "$REPL/<config>" "$REPL/<state>"' EXIT
```

- A clone, not `git worktree add`: a worktree shares its refs with the live
  repository.
- Check that the replica starts at the commit of the live checkout
  (`git rev-parse HEAD` in both).
- The replica's `origin/<branch>` is the local branch of the live checkout, not
  what the live checkout fetched. A tag that the live checkout fetched reaches
  the replica. A newer `origin/<branch>` does not: in the replica, `git pull`
  and `git merge origin/<branch>` say "Already up to date" and stay at the old
  commit. For a script that follows a branch, point the replica at the real
  remote before the run. The script's fetch then goes to that remote, so check
  first that the script does not push. The live checkout then needs no fetch.

  ```bash
  git -C "$REPL" remote set-url origin "$(git -C "$LIVE" remote get-url origin)"
  ```

- The cloned venv is a venv of its own. `$REPL/.venv/bin/python` is a symlink to
  the base interpreter and finds the `pyvenv.cfg` beside it, so its `sys.prefix`
  is the replica and `python -m pip install` writes there. Confirm it once:

  ```bash
  "$REPL/.venv/bin/python" -c 'import sys; print(sys.prefix)'   # must print $REPL/.venv
  head -1 "$REPL/.venv/bin/pip"                                  # still names the live venv
  ```

- If the service itself is installed in the venv in editable mode
  (`pip install -e .`), the venv's site-packages hold the path of the live
  checkout, in a `.pth` line or a finder module, and the copy keeps it. The
  replica's interpreter can then import the service from the live checkout, and
  the self-check tests the old code. Ask it from a directory outside both trees:

  ```bash
  (cd / && "$REPL/.venv/bin/python" -B -c 'import <package>; print(<package>.__file__)')
  ```

  With `-B` the question writes no bytecode files into the tree that it imports
  from. The answer must be a path under `$REPL`, or `ModuleNotFoundError` (the
  package is not installed in the venv). If it is a path in the live checkout,
  move the link before the run. This changes the replica only:

  ```bash
  (cd "$REPL" && .venv/bin/python -m pip install --no-deps -e .)
  ```

- Copy only the config and state files that the script or its self-check reads.
  They hold secrets or names of secrets: mode 600, removed by the trap, never
  printed.

### 3. Put a stand-in for `launchctl` first on PATH

```bash
mkdir -p "$STUBS"
cat > "$STUBS/launchctl" <<'EOS'
#!/bin/bash
case "${1:-}" in
  print)
    /bin/launchctl "$@" | sed "s|working directory = ${LIVE_DIR}\$|working directory = ${REPL_DIR}|"
    exit "${PIPESTATUS[0]}"
    ;;
  kickstart)
    echo "REHEARSAL: the script reached the restart (launchctl $*). Not run." >&2
    exit 1
    ;;
  *)
    echo "REHEARSAL: launchctl $* refused" >&2
    exit 97
    ;;
esac
EOS
chmod +x "$STUBS/launchctl"
export LIVE_DIR="$LIVE" REPL_DIR="$REPL" PATH="$STUBS:$PATH"
```

The stand-in follows three rules:

- **`print` goes to the real `launchctl`.** The pid, the state and every other
  field are those of the live job. Only the line that the script compares is
  rewritten.
- **The restart fails with a message.** The script then reports a failed
  restart. In a rehearsal, that report is the pass mark.
- **Every other verb is refused with an exit code of its own.** A script that
  starts to call `bootout` or `setenv` shows at once. `list` is refused too,
  although it only reads.

### 4. Run the published commands as written

In `$REPL`, run the commands of the release notes exactly as an operator would
type them, with `set -x`, through `tee` into a transcript. Print
`command -v launchctl` first: it must be the stand-in.

Run steps 2 to 5 in one shell: one terminal session, or one script file. The
trap of step 2 and the exports of step 3 end with the shell that set them. In a
new shell the copied config and state files are gone, and the real `launchctl`
is first on PATH again.

### 5. Read the result

- The pass mark is the stand-in's line `REHEARSAL: the script reached the
  restart`. Everything before that line ran for real. The mark counts only if
  the replica's HEAD is now the target commit. A replica that is still at its
  starting commit rehearsed the old code (see step 2).
- Record what the run changed in the replica: the commit, `pip freeze` before
  and after, `git status --porcelain`, and the files that the self-check wrote.
  The live run leaves the same things behind.
- Prove that the live install did not change. Take each of these before and
  after: its HEAD, a hash of its `git status --porcelain`, a hash of its
  `pip freeze`, and the pid of the service.

### 6. Then the live run

A rehearsal says what was true when it ran. Immediately before the live run,
check again: the same commit, no local changes, the target version is still the
one that was rehearsed, the script file has the hash that was rehearsed, the
service is idle, the disk has room. Keep the starting commit for the way back.

## Verification

Observed on one host on 2026-12-28 (macOS 27, bash 3.2, a Python service in a
venv, nine releases behind):

- Two published procedures were rehearsed this way, in 34 s and 36 s. Both
  reached the restart. The live run of one of them printed the same lines, then
  started the new version, in 39 s.
- The rehearsal showed three files that the self-check wrote into the checkout.
  The live run left the same three.
- After each rehearsal the live checkout, the live venv and the pid of the
  service were the same as before.
- An earlier rehearsal in the same task, with every external command stubbed,
  had found a different fault. The new script called a module that the old
  checkout did not have yet, and read that failure as "the service is busy".
  That rehearsal could not go further, because its installer was a stub.

Checked in scratch trees before publication, with no service involved (git
2.39, venvs made by `python -m venv` with Python 3.9, 3.12 and 3.15):

- The stand-in as printed changed only the working directory line in the answer
  for a real job. It passed the exit codes 0 and 113 through, and returned 1 for
  `kickstart` and 97 for `bootout` and `list`.
- In a replica cloned from the live checkout, `git pull --ff-only` and
  `git merge --ff-only origin/main` said "Already up to date" at the old commit.
  A merge of the new tag moved it. With `origin` set to the real remote, the
  branch moved it too, and the refs of the live checkout stayed as they were.
- In the copied venv, `.venv/bin/python -m pip install` wrote into the replica.
  `.venv/bin/pip install` wrote into the live venv, and so did `pip install` and
  `python -m pip install` after `activate`.
- With an editable install (src layout and flat layout, Python 3.12 and 3.15),
  the replica's interpreter, run from a directory outside both trees, imported
  the package from the live tree. After `pip install --no-deps -e .` by the
  replica's interpreter it imported the replica's copy, and no file of the live
  venv had changed.

## Notes

- **What the rehearsal cannot show:** the start of the new version, what the new
  process does to its state file when it starts, and anything that needs the
  real identity of the service (tokens, sockets). Watch the log after the live
  restart for those.
- **The replica's `origin` is the live checkout.** The rehearsal then tests the
  merge to a tag that the live checkout has fetched, not the path to the real
  remote. Pointing the replica's `origin` at the real remote (step 2) was tried
  in scratch repositories only, not on the host.
- **A check that depends on where the code runs from gives another answer in the
  replica.** A sandbox rule that protects "the directory this code runs from"
  protects the replica there, not the live checkout. To compare an old and a
  new version of such a check, run both from the same kind of tree, and run the
  old version first as the control. Measured in the same task: 3 of 27 probes
  seemed to change between the old version in the live tree and the new one in
  a replica, and 0 of 27 once both versions ran from scratch trees.
- **A scratch directory under `/tmp` can be a special path too.** If the service
  treats the temp directory as writable or trusted, a result there says nothing
  about another location.
- Delete the replicas when the work is done. The cloned venv starts to use real
  space as its files change.
- Only launchd was tried.

## Related

- `github-actions-release-step-dry-run` - the same idea for a CI step that runs
  only on a release: run the real text against a stand-in for the one command
  that publishes.

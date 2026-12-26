---
name: shell-gate-differential-testing
description: |
  Find bypasses in a gate that allows or refuses shell commands by parsing them
  (an agent's run-shell allow-list, a tree-sitter or shlex based classifier, a
  pre-exec hook). Run every command through the gate and through the real shell
  side by side, with every program stubbed and the shell sandboxed, and report a
  command the gate allowed while the shell ran a program the gate never judged.
  Use when: (1) you own or audit such a gate and want evidence, not a reading of
  its parser; (2) you changed the gate's parser and need to re-check its
  agreement with the shell; (3) you have a log of real commands to replay
  safely. Ships a runnable macOS harness (sandbox-exec, /bin/sh -x, logging stubs).
author: Claude Code
version: 1.1.0
date: 2026-12-26
source: https://github.com/voitta-ai/skillz
source_file: skills/shell-gate-differential-testing/SKILL.md
---

# Shell gate differential testing

> **Canonical source.** This skill lives in the repo at
> https://github.com/voitta-ai/skillz (file:
> `skills/shell-gate-differential-testing/SKILL.md`). Updates go through the
> repo's worktree + PR workflow - open an issue, branch, PR.

## Problem

A command gate that decides from a parse ("this is `echo`, read-only, allow")
is exactly as safe as the agreement between its parser and the shell that will
run the command. Reviewing the parser does not find the disagreements: they live
in bytes nobody thinks to type, and the gate's own tests share the parser's
assumptions. The bypass found by this method was:

```
echo hi\<CR><LF>zzpwn x
```

tree-sitter-bash reads backslash-CR-LF as a line continuation, so it sees one
`echo` command with three words, and the gate allows it. bash reads `\<CR>` as
an escaped carriage return and ends the command at the LF, so `zzpwn x` runs as
a second command. Any program could stand where `zzpwn` is. The gate had a guard
for `\<LF>` continuations and none for `\<CR><LF>`.

## Method

Ask both sides the same question for each command, and compare:

- **The gate**: allowed or not, and which programs it judged. Get "judged" by
  instrumenting the gate (wrap the function that looks at each simple command)
  rather than re-deriving it, or the harness inherits the gate's parser.
- **The shell**: which programs it actually tried to run.
  - Put a directory of **stubs** first on `PATH`: one symlink per name found in
    the usual bin directories, all pointing at a script that logs its argv and
    exits.
  - `sh -x` reports builtins and functions, which never reach a stub.
  - Run under `sandbox-exec` with a profile that denies the network, denies
    writes outside a scratch directory, denies signals to all other processes,
    and allows exec of only `/bin/sh`, `/bin/bash`, the shell under test and the
    stubs. A command that names an absolute path to a real binary is then
    refused rather than run.
  - Run each command twice, with the stubs exiting 0 and then 1, so both sides
    of `&&` and `||` are reached.
  - Use **the shell the gate fronts**, by the same path. `/bin/sh` is not
    `/bin/bash`: `cat <(prog x)` runs `prog` in bash and is a syntax error in
    sh, where the replay shows nothing and reads like a pass. On line 2 of a
    command it is worse: line 1 was seen to run. So ask the shell with `-n`
    whether it can parse all of the command. `-n` does not look inside a
    substitution or an `eval`, so `echo $(cat <(prog x))` passes it in sh.
  - Read **the shell's own error lines**. An `&&` chain ends when a redirection is
    refused, when a `cd` finds no such directory, or when there is no terminal
    for `/dev/tty`. The program behind it never runs, and the replay reads like a
    pass. A replay with such a line was not seen to its end.

**A finding is a command the gate allowed, where the shell ran a program the
gate did not judge.** A second, weaker signal: a stub received a `-flag` the
gate never read. A gate that allows a program "with any literal option" should
not care, but a gate that inspects options should.

Two input sources, and run both:

1. **Mutation templates.** These put a marker program (`zzpwn`, a name nothing
   runs by accident) where a verb-by-verb walk could miss it:
   - after a separator or a newline, and after variants of whitespace and
     control bytes (`\r`, `\r\n`, `\\\r\n`, `\x0b`, `\\\t`);
   - inside a substitution of every form;
   - in an assignment that is then expanded;
   - in an alias or a function body;
   - in split words (`z\zpwn`, `'zz'pwn`, `$'zzpwn'`).

   The search space is the list of templates, so grow it per gate: every
   construct the gate claims to handle deserves one template, wrapped in each
   separator. Run every template under each policy mode the gate has.
2. **A corpus of real commands**, such as a transcript or audit log, deduplicated.
   It finds over-trust in the shapes people actually send. It is not where
   bypasses come from: the real corpus here gave 0 findings in 1,161 commands,
   and the templates gave the bypass.

## Running it

`scripts/execdiff.py` is the harness, with a tree-sitter example gate in
`gate()`:

```bash
python3 -m venv .venv                                # -I does not see user installs
.venv/bin/pip install tree-sitter tree-sitter-bash   # only for the example gate
.venv/bin/python -I scripts/execdiff.py              # built-in templates
.venv/bin/python -I scripts/execdiff.py commands.txt # a corpus
```

Replace `gate()` with a call into your gate that returns
`(allowed, set_of_judged_program_names)`, or import the module and pass your
function to `main(gate_fn)`. Set `SHELL` to the shell your gate fronts. It was
tried with sh, bash, zsh and dash in `/bin`. In ksh, every redirection is a false
finding, because its trace prints `1>` as a line of its own.

A corpus has one command per line, written as
`cmd.encode("unicode_escape").decode()`. That keeps newlines, control bytes,
backslashes and non-ASCII text apart. A line written any other way would be a
different command, so the script stops at a non-ASCII one.

Exit status 0 means: every command the gate allowed was seen to run, and none
is a finding. Look at the count of allowed commands too, because a gate that
refuses everything exits 0 as well. The script refuses to start unless a canary
command reaches the stubs. It reports as `UNSEEN`, with the reason, an allowed
command that the shell cannot parse, in which the shell reported an error of its
own, that did not end in 10 seconds, whose trace grew over 1 MB, or of which
nothing was seen. In a corpus the usual error is a `cd`: create the directories,
or put a `cd` function that never fails in front of each command. The script
misses an error that the command sends away (`cd sub 2>/dev/null && prog`) and a
test that fails without one (`[ -f x ] && prog`).

The script implements the core oracle only: allowed, and a program ran that
was not judged. The unread-flag signal, corpus deduplication, glob seeding and
per-policy runs described above are yours to add for your gate. It also still
takes external program names from the `sh -x` trace; the note "Don't trust
`sh -x` for external programs" describes the stronger oracle, from the shell's
own error lines, that a project should build.

## Verification

- As shipped, against the example gate:

  ```
  FINDING 'echo hi\\\r\nzzpwn x': allowed, judged ['echo'], shell also ran ['zzpwn']
  FINDING 'echo\\\tzzpwn x': allowed, judged ['echo'], shell also ran ['echo\tzzpwn']
  33 commands, 5 allowed and replayed, 2 finding(s), 0 unseen; scratch dir ...
  ```

  Against a real tree-sitter-based gate, the first template plus `ls`, `cat`,
  `rm`, `curl` and `git push` variants of it were all allowed, and the second
  program reached exec each time.
- After fixing the gate, the finding is gone and the template stays in the list
  as the regression check.
- **Check the harness can see.** Run it once against a deliberately weak gate,
  for example one that splits on whitespace and allows on the first word. It
  must report the plain `;`, newline and `$(...)` cases. A harness that reports
  nothing for that gate is broken, not reassuring.

## Notes

- **Fix at the byte level, not in the walker.** The robust fix was to refuse
  any command that contains an ASCII control character other than tab and
  newline, before parsing. Patching the continuation guard to also match
  `\<CR><LF>` fixes the one shape found and leaves its neighbours.
- **Show the escape to the human.** If the gate falls back to a human approval,
  render a command that contains control characters escaped (`repr`). A raw
  `\r` in a card hides everything before it.
- **Don't trust `sh -x` for external programs.** The trace lines of a
  pipeline's members interleave on stderr, so a line can break mid-word and
  its tail reads as a program name. Seen in a real corpus as
  `grep ... *.ts | head`. Take only builtins from the trace. Read the other
  exec attempts from the shell's own error lines: `<name>: command not found`
  is a program the gate never judged, and was how the backslash-TAB bypass
  first showed. `<path>: Operation not permitted` is an exec the sandbox
  refused, but only when the path is an executable file, since a refused
  write to a redirect target prints the same message.
- **Prove each run was observed.** The first version of this script did not. A
  sandbox profile that did not compile stopped every shell before it started,
  and the report was "32 commands, 0 finding(s)", exit 0. So the script runs a
  canary first, starts every replay with a start stub, and counts a replay that
  timed out or showed nothing after that stub. Keep all three when you adapt it.
- **Wait for what a command leaves in the background, then stop it.** A job whose
  output goes to `/dev/null` outlives the shell, and its records land in the next
  command's log. The harness then named the program for the wrong command, and an
  endless job went on running after it. So every process of a replay holds one end
  of a pipe, and the replay is over when all have closed it. Use a high descriptor
  number for it, because commands reuse 3 and 4. Kill what is left by session: a
  job under `set -m` has a process group of its own. Give the wait after the kill
  a limit too, because a process can be stuck in its exit.
- **A builtin needs no program, so only the profile stops it.** A corpus of real
  commands has `kill <pid>` lines. The first version ended a real process with
  one, and reported 0 findings. It also allowed writes to all of `/dev`, where the
  user's terminals are. So allow signals only with `(target same-sandbox)`, and
  writes in `/dev` only to `null` and `fd`. Test both with a process and a
  terminal that you open for the test.
- **Cap the trace by reading it.** One allowed `while :; do echo hi; done` took
  the first version one to two minutes and about 1.5 GB of memory. Read the trace
  from a pipe, and stop the replay when it grows too long. A limit on file sizes
  (`RLIMIT_FSIZE`) looks simpler and is wrong here. The command and the stubs
  inherit it, so it also cuts the stubs' log, or kills the shell before it reaches
  the program that matters, and then the replay reads as clean.
- **An exception from the gate is not a refusal.** Count it as a finding, or a
  gate that raises on everything passes with zero grants.
- **Match options to one judged segment, not to the verb.** Pooling options
  across every invocation of a verb lets an option read on one invocation
  excuse another.
- **Limits of stubs:**
  - Stubs print nothing, so a branch on a program's output is not explored.
  - Stubs never act on their arguments, so `find -exec`, `xargs` and `git -c`
    payloads are not observed. Check those in the gate's option rules instead.
  - An absolute path to a system binary cannot be stubbed: the sandbox refuses
    the exec, `sh -x` shows the attempt, and the rest of an `&&` chain is not
    reached. The script reports it as `UNSEEN`.
- **Globs that expand to options.** Seed the working directory with files named
  `-rf`, `--output=x` and similar, and re-run. A gate that inspects a verb's
  options must refuse the bare glob for that verb.
- **What the gate calls the program.** Normalize `/bin/ls` to `ls` the same way
  the gate does before comparing, or every absolute path reads as a finding.
- **macOS only as written.** `sandbox-exec` is deprecated but present and
  working on current macOS. On Linux, use `bwrap` or `unshare -rn` with a
  read-only bind of `/` and the same stub `PATH`.
- **Report it privately.** A finding is a gate bypass: follow the project's
  `SECURITY.md` and report it through a private advisory, not a public issue.

## Related

- `macos-sandbox-exec-agent-command-confinement`: the sandbox profile side,
  which is what limits the damage when the gate is wrong.
- `permission-gate-allow-list-not-decisive`: finding which of several gates
  made a decision.

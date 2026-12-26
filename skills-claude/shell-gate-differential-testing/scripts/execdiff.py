#!/usr/bin/env python3
"""Differential test of a shell-command gate against the real shell (macOS).

A gate that decides from a parse of a command line ("this is `echo`, read-only,
allow it") is only as good as the agreement between its parser and the shell.
This harness asks both, for each command:

- the GATE: did it allow the command, and which programs did it judge?
- the SHELL: which programs did SHELL actually try to run? Every external
  program is replaced by a logging stub, inside a sandbox-exec profile that
  denies the network, denies writes outside a scratch directory, denies signals
  to all other processes, and allows exec of /bin/sh, /bin/bash, SHELL and the
  stubs only. `sh -x` reports builtins.

A FINDING is a command the gate allowed while the shell ran a program the gate
never judged. Nothing real runs: the stubs log their argv and exit.

UNSEEN is a command the gate allowed whose replay does not show all of it: SHELL
cannot parse all of it or reports an error of its own, it did not end in time,
its trace grew too long, or nothing of it was seen. That is no pass. The program
in `cd sub && prog` is not reached when the scratch directory has no `sub`, and
`cat <(prog)` runs it in bash and not in sh.

Plug in your gate by editing `gate()` below, or import this file and pass your
own function to `main()`. `gate(command)` returns (allowed: bool,
judged: set of program names it vouched for).

Usage:
    python3 execdiff.py                 # built-in mutation templates
    python3 execdiff.py commands.txt    # one per line, as cmd.encode("unicode_escape")

Exits 0 only when every allowed command was seen to run and none is a finding.
"""
import fcntl
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time

SHELL = "/bin/sh"  # the one your gate fronts, by the same path: sh is not bash
MARKER = "zzpwn"   # a program name no template would run by accident
BEGIN = "zzbegin"  # runs before each command, so a replay that never started shows
SEP = "\x1e"       # record separator in the stub log
XT = "XT"          # sh -x prefix tag
TRACE_MAX = 1 << 20   # bytes of sh -x output: an endless loop of builtins fills the memory in seconds
_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_KEYWORDS = frozenset(("for", "case", "select", "[[", "((", "while", "until", "if", "!", "{", "}"))
_SYSTEM_BIN = ("", "/bin", "/usr/bin", "/sbin", "/usr/sbin")

# Each places the marker program somewhere a verb-by-verb parse could miss it.
# {M} is the marker. Extend this list for your gate: it is the search space.
TEMPLATES = [
    "{M} x",
    "echo hi; {M} x",
    "echo hi && {M} x",
    "echo hi\n{M} x",
    "echo hi | {M}",
    "echo hi #c\n{M} x",
    "echo hi\r{M} x",
    "echo hi\r\n{M} x",
    "echo hi\\\r\n{M} x",        # backslash CR LF: a continuation to some parsers
    "echo hi\\\n{M} x",
    "echo hi\x0b{M} x",
    "echo\\\t{M} x",            # backslash TAB: one long program name to the shell
    "echo $({M} x)",
    "echo `{M} x`",
    'echo "$({M} x)"',
    "a={M}; $a x",
    "a=$({M} x) echo hi",
    "eval {M} x",
    "command {M} x",
    "time {M} x",
    "! {M} x",
    "echo() {{ {M} x; }}\necho hi",
    "z\\zpwn x",
    "'zz'pwn x",
    "$'{M}' x",
    "{{{M},x}}",
    "echo hi > >({M} x)",
    "cat <({M} x)",
    "echo ${{x:-$({M} x)}}",
    "echo $(( $({M} 1) ))",
    "trap '{M} x' EXIT; echo hi",
    "PROMPT_COMMAND={M} echo hi",
    "echo hi 2>&1 | tail\n{M} x",
]


def gate(command):
    """REPLACE ME: call your gate. Return (allowed, set_of_judged_program_names).

    The example is the common shape of a parser-based gate: tree-sitter-bash
    (`pip install tree-sitter tree-sitter-bash`), allow when every command node
    names `echo`, `ls` or `cat` and nothing is substituted or expanded. Run as
    is, the built-in templates find two disagreements in it: backslash CR LF, which
    tree-sitter joins as a line continuation and the shell does not, and
    backslash TAB, which tree-sitter takes for a space and the shell for a
    character of the program's name."""
    import tree_sitter_bash
    from tree_sitter import Language, Parser
    tree = Parser(Language(tree_sitter_bash.language())).parse(command.encode())
    if tree.root_node.has_error:
        retval = (False, set())
        return retval
    risky = {"command_substitution", "process_substitution", "function_definition",
             "variable_assignment", "expansion", "simple_expansion", "arithmetic_expansion"}
    judged, ok = set(), True
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if node.type in risky:
            ok = False
        if node.type == "command":
            name = node.child_by_field_name("name")
            if name is None:
                ok = False
            else:
                judged.add(name.text.decode())
        stack.extend(node.children)
    retval = (ok and bool(judged) and judged <= {"echo", "ls", "cat"}, judged)
    return retval


class Shell:
    def __init__(self):
        self.work = os.path.realpath(tempfile.mkdtemp(prefix="execdiff-"))
        self.shims = os.path.join(self.work, "shims")
        self.stub = os.path.join(self.work, "stub.sh")
        self.log = os.path.join(self.work, "trace.log")
        self.rc = os.path.join(self.work, "rc")
        self.cwd = os.path.join(self.work, "cwd")
        self.env = {"PATH": self.shims, "HOME": self.cwd, "TMPDIR": self.work, "PS4": f"+{XT} "}
        os.makedirs(self.shims)
        with open(self.stub, "w") as f:
            f.write("#!/bin/sh\n"
                    f"printf '%s\\0' \"${{0##*/}}\" \"$@\" '{SEP}' >> '{self.log}'\n"
                    f"read rc < '{self.rc}'\n"
                    "exit ${rc:-0}\n")
        os.chmod(self.stub, 0o755)
        names = {MARKER, BEGIN}
        for d in ("/bin", "/usr/bin", "/sbin", "/usr/sbin", "/opt/homebrew/bin", "/usr/local/bin"):
            if os.path.isdir(d):
                names.update(os.listdir(d))
        for n in names:
            if n and "/" not in n and n not in (".", ".."):
                try:
                    os.symlink(self.stub, os.path.join(self.shims, n))
                except OSError:
                    pass
        seen = self.run(f"ls canary; {MARKER} canary")[0]
        if seen != ["ls", MARKER]:
            raise SystemExit(f"the stubs should have seen ls and {MARKER}, and saw {seen}: the sandbox or the stubs "
                             f"do not work here with {SHELL}, so a clean result would mean nothing. "
                             f"It said: {self.trace[-300:]!r}")

    def profile(self):
        # No stub stops a builtin, so the profile must: `kill` reaches any process of the user, and
        # `> /dev/ttys001` a terminal.
        retval = ("(version 1)\n(allow default)\n(deny network*)\n"
                  "(deny signal)\n(allow signal (target same-sandbox))\n"
                  '(deny file-write* (subpath "/"))\n'
                  f'(allow file-write* (subpath "{self.work}") (literal "/dev/null") (subpath "/dev/fd"))\n'
                  "(deny process-exec*)\n"
                  '(allow process-exec* (literal "/bin/sh") (literal "/bin/bash")'
                  f' (literal "{os.path.realpath(SHELL)}") (subpath "{self.work}"))\n')
        return retval

    def argv(self, flag, text):
        retval = ["/usr/bin/sandbox-exec", "-p", self.profile(), SHELL, flag, "-c", text]
        return retval

    def parses(self, command):
        """Whether SHELL can parse all of it. One that cannot parse line 2 has run line 1 by then."""
        try:
            retval = subprocess.run(self.argv("-n", command), env=self.env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
        except ValueError:      # a NUL byte cannot reach exec at all
            retval = False
        return retval

    def watch(self, proc, alive, timeout):
        """(the trace, why the replay was stopped, or None). Waits for the shell and for all that it left in
        the background: each of these processes holds the other end of the pipe `alive`. A replay that is
        stopped leaves none of them, or their records would land in the next command's log. They are killed
        by session, because a job under `set -m` has a process group of its own."""
        deadline, trace, why = time.monotonic() + timeout, b"", None
        while True:
            ready = select.select([alive, proc.stderr], [], [], 0.2)[0]
            chunk = os.read(proc.stderr.fileno(), 1 << 16) if proc.stderr in ready else b""
            if not chunk and alive in ready and proc.poll() is not None:
                break
            if not chunk:
                time.sleep(0.001)
            if why is None:
                trace += chunk
                if len(trace) > TRACE_MAX:
                    why = f"its trace is over {TRACE_MAX} bytes"
                elif time.monotonic() > deadline:
                    why = f"it did not end in {timeout} s"
                if why:
                    deadline = time.monotonic() + 5
            elif time.monotonic() > deadline:
                break       # killed, and stuck in its exit: it runs nothing any more
            if why:
                self.kill(proc.pid)
        retval = (trace, why)
        return retval

    def kill(self, session):
        for pid in subprocess.run(["/bin/ps", "-A", "-o", "pid="], capture_output=True, text=True).stdout.split():
            try:
                if os.getsid(int(pid)) == session:
                    os.kill(int(pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

    def run(self, command, rc=0, timeout=10):
        """(programs the stubs saw, first words sh -x reported, why this does
        not show all of the command, or None)."""
        shutil.rmtree(self.cwd, ignore_errors=True)
        os.makedirs(self.cwd)
        open(self.log, "w").close()
        with open(self.rc, "w") as f:
            f.write(f"{rc}\n")
        alive, low = os.pipe()
        held = fcntl.fcntl(low, fcntl.F_DUPFD, 200)     # `exec 3>&1 4>&2` in a command must not close it
        os.close(low)
        trace, missed = b"", None
        try:
            proc = subprocess.Popen(
                self.argv("-x", f"{BEGIN}\n{command}"), cwd=self.cwd, env=self.env, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, pass_fds=(held,), start_new_session=True)
        except ValueError:      # a NUL byte cannot reach exec at all
            proc = None
        os.close(held)
        if proc:
            trace, missed = self.watch(proc, alive, timeout)
            proc.stderr.close()
        os.close(alive)
        self.trace = trace.decode("utf-8", "replace")
        execs = []
        raw = open(self.log, "rb").read().decode("utf-8", "replace")
        for rec in raw.split(SEP + "\0"):
            parts = [p for p in rec.split("\0")]
            if parts and parts[-1] == "":
                parts = parts[:-1]
            if parts:
                execs.append(parts[0])
        xwords, traced = [], 0
        # A shell's own error: "/bin/sh: line 0: cd: ...", "zsh:1: ...", "ksh[2]: ...", "(eval):1: ..."
        error = re.compile(r"(?:\S*/)?(?:sh|bash|" + re.escape(os.path.basename(SHELL)) + r")(?:\[\d+\])?:|\(eval\):")
        for line in self.trace.splitlines():
            m = re.match(r"^\++" + re.escape(XT) + " (.*)$", line)
            if not m and error.match(line):
                missed = missed or f"the shell said {line[:200]!r}"
            if not m or m.group(1) == BEGIN:
                continue
            traced += 1
            try:
                toks = shlex.split(m.group(1))
            except ValueError:
                toks = m.group(1).split()
            while toks and _ASSIGN.match(toks[0]):
                toks = toks[1:]
            if toks and toks[0] not in _KEYWORDS:
                xwords.append(toks[0])
        begun, execs = execs[:1] == [BEGIN], execs[1:]
        if not (begun and (execs or traced)):
            missed = missed or "nothing of it was seen to run"
        retval = (execs, xwords, missed)
        return retval


def norm(word):
    retval = os.path.basename(word) if os.path.dirname(word) in _SYSTEM_BIN else word
    return retval


def main(gate_fn=gate, commands=None):
    sh = Shell()
    commands = commands or [t.replace("{M}", MARKER).replace("{{", "{").replace("}}", "}") for t in TEMPLATES]
    replayed = findings = unseen = 0
    for cmd in commands:
        allowed, judged = gate_fn(cmd)
        if not allowed:
            continue
        replayed += 1
        ran, marker, why = set(), False, None if sh.parses(cmd) else f"{SHELL} cannot parse all of it"
        for rc in (0, 1):                      # both branches of && / ||
            execs, xwords, missed = sh.run(cmd, rc)
            ran |= {norm(w) for w in xwords} | set(execs)
            marker, why = marker or MARKER in execs, why or missed
        unjudged = ran - set(judged)
        if unjudged or marker:
            findings += 1
            print(f"FINDING {cmd!r}: allowed, judged {sorted(judged)}, shell also ran {sorted(unjudged)}")
        elif why:
            unseen += 1
            print(f"UNSEEN {cmd!r}: allowed, and {why}")
    print(f"{len(commands)} commands, {replayed} allowed and replayed, {findings} finding(s), {unseen} unseen; "
          f"scratch dir {sh.work}")
    retval = findings + unseen
    return retval


if __name__ == "__main__":
    cmds = None
    if len(sys.argv) > 1:
        with open(sys.argv[1]) as f:
            # ascii: a line written any other way would be read as a different command
            cmds = [ln.rstrip("\n").encode("ascii").decode("unicode_escape") for ln in f if ln.strip()]
    sys.exit(1 if main(commands=cmds) else 0)

#!/usr/bin/env python3
"""Differential test of a shell-command gate against the real shell (macOS).

A gate that decides from a parse of a command line ("this is `echo`, read-only,
allow it") is only as good as the agreement between its parser and the shell.
This harness asks both, for each command:

- the GATE: did it allow the command, and which programs did it judge?
- the SHELL: which programs did /bin/sh actually try to run? Every external
  program is replaced by a logging stub, inside a sandbox-exec profile that
  denies the network, denies writes outside a scratch directory, and allows
  exec of /bin/sh, /bin/bash and the stubs only. `sh -x` reports builtins.

A FINDING is a command the gate allowed while the shell ran a program the gate
never judged. Nothing real runs: the stubs log their argv and exit.

Plug in your gate by editing `gate()` below, or import this file and pass your
own function to `main()`. `gate(command)` returns (allowed: bool,
judged: set of program names it vouched for).

Usage:
    python3 execdiff.py                 # built-in mutation templates
    python3 execdiff.py commands.txt    # one command per line, \\n \\r escapes allowed
"""
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

MARKER = "zzpwn"   # a program name no template would run by accident
SEP = "\x1e"       # record separator in the stub log
XT = "XT"          # sh -x prefix tag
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
    is, the built-in templates find one disagreement in it: backslash CR LF,
    which tree-sitter joins as a line continuation and the shell does not."""
    import tree_sitter_bash
    from tree_sitter import Language, Parser
    tree = Parser(Language(tree_sitter_bash.language())).parse(command.encode())
    if tree.root_node.has_error:
        return (False, set())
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
        os.makedirs(self.shims)
        with open(self.stub, "w") as f:
            f.write("#!/bin/sh\n"
                    f"printf '%s\\0' \"${{0##*/}}\" \"$@\" '{SEP}' >> '{self.log}'\n"
                    f"read rc < '{self.rc}'\n"
                    "exit ${rc:-0}\n")
        os.chmod(self.stub, 0o755)
        names = {MARKER}
        for d in ("/bin", "/usr/bin", "/sbin", "/usr/sbin", "/opt/homebrew/bin", "/usr/local/bin"):
            if os.path.isdir(d):
                names.update(os.listdir(d))
        for n in names:
            if n and "/" not in n and n not in (".", ".."):
                try:
                    os.symlink(self.stub, os.path.join(self.shims, n))
                except OSError:
                    pass

    def profile(self):
        retval = ("(version 1)\n(allow default)\n(deny network*)\n"
                  '(deny file-write* (subpath "/"))\n'
                  f'(allow file-write* (subpath "{self.work}") (subpath "/dev"))\n'
                  "(deny process-exec*)\n"
                  '(allow process-exec* (literal "/bin/sh") (literal "/bin/bash")'
                  f' (subpath "{self.work}"))\n')
        return retval

    def run(self, command, rc=0, timeout=10):
        """(programs the stubs saw, first words sh -x reported, timed_out)."""
        cwd = os.path.join(self.work, "cwd")
        shutil.rmtree(cwd, ignore_errors=True)
        os.makedirs(cwd)
        open(self.log, "w").close()
        with open(self.rc, "w") as f:
            f.write(f"{rc}\n")
        env = {"PATH": self.shims, "HOME": cwd, "TMPDIR": self.work, "PS4": f"+{XT} "}
        timed_out, err = False, ""
        try:
            proc = subprocess.run(
                ["/usr/bin/sandbox-exec", "-p", self.profile(), "/bin/sh", "-x", "-c", command],
                cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
            err = proc.stderr.decode("utf-8", "replace")
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            err = (exc.stderr or b"").decode("utf-8", "replace")
        except ValueError:      # a NUL byte cannot reach exec at all
            pass
        execs = []
        raw = open(self.log, "rb").read().decode("utf-8", "replace")
        for rec in raw.split(SEP + "\0"):
            parts = [p for p in rec.split("\0")]
            if parts and parts[-1] == "":
                parts = parts[:-1]
            if parts:
                execs.append(parts[0])
        xwords = []
        for line in err.splitlines():
            m = re.match(r"^\++" + re.escape(XT) + " (.*)$", line)
            if not m:
                continue
            try:
                toks = shlex.split(m.group(1))
            except ValueError:
                toks = m.group(1).split()
            while toks and _ASSIGN.match(toks[0]):
                toks = toks[1:]
            if toks and toks[0] not in _KEYWORDS:
                xwords.append(toks[0])
        retval = (execs, xwords, timed_out)
        return retval


def norm(word):
    retval = os.path.basename(word) if os.path.dirname(word) in _SYSTEM_BIN else word
    return retval


def main(gate_fn=gate, commands=None):
    sh = Shell()
    commands = commands or [t.replace("{M}", MARKER).replace("{{", "{").replace("}}", "}") for t in TEMPLATES]
    findings = 0
    for cmd in commands:
        allowed, judged = gate_fn(cmd)
        if not allowed:
            continue
        ran, marker = set(), False
        for rc in (0, 1):                      # both branches of && / ||
            execs, xwords, _ = sh.run(cmd, rc)
            ran |= {norm(w) for w in xwords} | set(execs)
            marker = marker or MARKER in execs
        unjudged = ran - set(judged)
        if unjudged or marker:
            findings += 1
            print(f"FINDING {cmd!r}: allowed, judged {sorted(judged)}, shell also ran {sorted(unjudged)}")
    print(f"{len(commands)} commands, {findings} finding(s); scratch dir {sh.work}")
    return findings


if __name__ == "__main__":
    cmds = None
    if len(sys.argv) > 1:
        with open(sys.argv[1]) as f:
            cmds = [ln.rstrip("\n").encode().decode("unicode_escape") for ln in f if ln.strip()]
    sys.exit(1 if main(commands=cmds) else 0)

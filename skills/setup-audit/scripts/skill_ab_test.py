#!/usr/bin/env python3
"""Does the model still need a skill? Paired test with and without it.

For each SKILL.md a model writes a question and a rubric of facts the skill
supplies. The model answers without the skill and with it, with no tools and
under --safe-mode, and a second model grades both answers blind.

  skill_ab_test.py --out DIR --cap 5 PATH/SKILL.md [...]
  skill_ab_test.py --out DIR --cap 5 --strict PATH/SKILL.md [...]

Run --strict on every skill that scored full without itself: it writes a new
question limited to raw symptoms and flags questions that give the answer away.
Results are appended to DIR/results.jsonl. A rerun skips what is already done,
so a run stopped by --cap can be continued.
"""
import argparse
import hashlib
import json
import os
import random
import re
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

HINT = {
    False: "a realistic user message giving the symptom or task with the concrete context a user would "
           "have, asking for the cause and fix or the way to do it. Never hint at the skill's answer, "
           "never mention the skill.",
    True: "a realistic user message asking for the cause and fix or the way to do it. Give only raw "
          "symptoms, goals and visible output, as someone who has NOT diagnosed it and may suspect the "
          "wrong thing. Never state or hint at any rubric fact, never mention the skill.",
}
WRITE = """Below is a skill file (reference notes for a coding agent). Write a test of whether an expert who has NOT read it would reach its key conclusions.
Return only JSON: {"question": "...", "rubric": ["...", ...], "kind": "diagnostic|procedure|local"}.
question: %s
rubric: 3 to 5 independent, checkable, non-obvious facts that the skill supplies and that matter to solving it, most important first. Only facts the question calls for.
kind: "local" if the value is private setup, bundled scripts or personal conventions that no outsider could know; "procedure" for a multi-step workflow; else "diagnostic".

<skill>
%s
</skill>"""
ANSWER = ("You are a senior engineer answering a colleague. You have no tools. Give the most likely cause "
          "and the specific fix or procedure, with exact commands, settings or names. At most 350 words.")
GRADE = """Grade two answers against a rubric. For each rubric item decide whether each answer clearly states it (true) or not (false). Vague or partial is false.
In Q, say whether the question text itself already states the item.
Return only JSON: {"A":[bool,...],"B":[bool,...],"Q":[bool,...]} with one entry per rubric item in order.

<question>%s</question>
<rubric>%s</rubric>
<answer_A>%s</answer_A>
<answer_B>%s</answer_B>"""


CEILING = 1.0  # USD, the --max-budget-usd of each call


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cap", type=float, required=True, help="never exceed this many USD at list price (each call reserves $1 until its cost is known)")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--model", default="opus", help="model that writes and answers (default: opus)")
    ap.add_argument("--grader", default="sonnet")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    results = os.path.join(a.out, "results.jsonl")
    round_name = "strict" if a.strict else "first"
    done = set()
    if os.path.exists(results):
        for line in open(results):
            r = json.loads(line)
            if "error" not in r and "sha" in r:
                done.add((r["path"], r["sha"], r["round"], r["model"], r.get("grader")))
    lock, spent, cwd = threading.Lock(), [0.0], tempfile.mkdtemp()

    def sha(path):
        # A result counts as done only for the same content: an edited skill or
        # an advanced PR checkout at the same path is tested again.
        return hashlib.sha256(open(path, "rb").read()).hexdigest()[:16]

    def call(prompt, model, system):
        # Reserve the call's $1 ceiling before starting it, so parallel workers
        # cannot all start on the same remaining budget. A call that times out
        # or returns no cost keeps the whole reservation.
        with lock:
            if spent[0] + CEILING > a.cap:
                raise RuntimeError("cost cap reached")
            spent[0] += CEILING
        cost = CEILING
        try:
            p = subprocess.run(
                ["claude", "-p", "--safe-mode", "--tools", "", "--model", model, "--system-prompt", system,
                 "--output-format", "json", "--no-session-persistence", "--max-budget-usd", str(CEILING)],
                input=prompt, cwd=cwd, capture_output=True, text=True, timeout=240)
            r = json.loads(p.stdout)
            r = r[-1] if isinstance(r, list) else r
            if r.get("total_cost_usd") is not None:
                cost = r["total_cost_usd"]
        finally:
            with lock:
                spent[0] += cost - CEILING
        if r.get("is_error"):
            raise RuntimeError(str(r.get("result"))[:200])
        return r["result"]

    def as_json(text):
        return json.loads(re.search(r"\{.*\}", text, re.S).group(0))

    def one(path):
        rec = {"path": path, "sha": sha(path), "skill": os.path.basename(os.path.dirname(path)),
               "round": round_name, "model": a.model, "grader": a.grader}
        try:
            body = open(path, errors="replace").read()[:30000]
            q = as_json(call(WRITE % (HINT[a.strict], body), a.model, "You write precise evaluation items."))
            without = call(q["question"], a.model, ANSWER)
            with_ = call(q["question"], a.model,
                         ANSWER + "\n\nReference notes you have loaded:\n<skill>\n" + body + "\n</skill>")
            flip = random.random() < 0.5
            first, second = (with_, without) if flip else (without, with_)
            g = as_json(call(GRADE % (q["question"], json.dumps(q["rubric"]), first, second), a.grader,
                             "You are a strict grader."))
            gw, gs = (g["B"], g["A"]) if flip else (g["A"], g["B"])
            n = len(q["rubric"])
            if not len(gw) == len(gs) == len(g["Q"]) == n:
                raise ValueError("grader returned the wrong number of items")
            rec.update(kind=q["kind"], n=n, without=sum(gw), with_skill=sum(gs), leaked=sum(g["Q"]),
                       question=q["question"], rubric=q["rubric"], graded_without=gw, graded_with=gs,
                       answer_without=without, answer_with=with_)
        except Exception as e:  # recorded and reported, and retried by the next run
            rec["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        with lock, open(results, "a") as f:
            f.write(json.dumps(rec) + "\n")
        return rec

    paths = [os.path.abspath(p) for p in a.paths]
    todo = [p for p in paths if (p, sha(p), round_name, a.model, a.grader) not in done]
    with ThreadPoolExecutor(a.workers) as ex:
        rs = list(ex.map(one, todo))
    ok = [r for r in rs if "error" not in r]
    print("round %s: %d tested, %d errors, %d already done, about $%.2f at list price"
          % (round_name, len(ok), len(rs) - len(ok), len(paths) - len(todo), spent[0]))
    for r in sorted(ok, key=lambda r: -r["without"] / r["n"]):
        print("%d/%d without  %d/%d with  leaked %d  %-10s %s"
              % (r["without"], r["n"], r["with_skill"], r["n"], r["leaked"], r["kind"], r["skill"]))
    for r in rs:
        if "error" in r:
            print("ERROR", r["skill"], r["error"])


if __name__ == "__main__":
    main()

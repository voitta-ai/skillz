#!/usr/bin/env node
//
// codex-adversarial-pr-review.mjs
//
// Deterministic bridge: run `/codex:adversarial-review` against a PR's diff and
// post its structured findings as a single batched GitHub PR review (inline
// comments + summary body).
//
// The Codex command itself is stdout-only and has no GitHub awareness; this
// wrapper calls the same companion runtime with --json, parses the findings,
// maps each to a commentable diff line, and posts via `gh`.
//
// Requires: node, git, gh (authenticated), and the OpenAI Codex CLI plugin
// installed (so the codex-companion runtime is present in the plugin cache).
//
// Usage:
//   node codex-adversarial-pr-review.mjs --pr <N> [options]
//
// Options:
//   --pr <N>              PR number (required).
//   --repo <owner/repo>   Base repo (default: derived from `gh repo view`).
//   --repo-dir <path>     Local checkout of the PR head (default: cwd).
//   --base <ref>          Base ref to diff against (default: PR baseRefName).
//   --min-confidence <f>  Inline only findings with confidence >= f (default 0.6).
//   --event <E>           Review event: COMMENT|REQUEST_CHANGES|APPROVE (default COMMENT).
//   --model <m>           Pass a model through to Codex.
//   --focus <text>        Extra adversarial focus text for the review.
//   --fetch               `git fetch origin <base>` before reviewing.
//   --timeout-minutes <n> Stop a Codex answer that takes longer (default 20, or
//                         CODEX_REVIEW_TIMEOUT_MINUTES; 0 for no deadline).
//   --dry-run             Print the review payload; do not post.
//   --json                Emit a machine-readable summary of what was posted.

import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const MARKER = "codex-adversarial-review";
const DEFAULT_TIMEOUT_MINUTES = 20;
// The Codex plugin puts the diff into the prompt only for a small change (DEFAULT_INLINE_DIFF_MAX_FILES and
// DEFAULT_INLINE_DIFF_MAX_BYTES in its scripts/lib/git.mjs). For a larger one the prompt has one line, and
// tells the model to read the diff with git commands.
const INLINE_DIFF_MAX_FILES = 2;
const INLINE_DIFF_MAX_BYTES = 256 * 1024;

function parseArgs(argv) {
  const opts = {
    pr: null,
    repo: null,
    repoDir: process.cwd(),
    base: null,
    minConfidence: 0.6,
    event: "COMMENT",
    model: null,
    focus: "",
    timeoutMinutes: Number(process.env.CODEX_REVIEW_TIMEOUT_MINUTES ?? DEFAULT_TIMEOUT_MINUTES),
    fetch: false,
    dryRun: false,
    json: false,
    selfCheck: false
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    const next = () => argv[(i += 1)];
    switch (arg) {
      case "--pr": opts.pr = next(); break;
      case "--repo": opts.repo = next(); break;
      case "--repo-dir": opts.repoDir = path.resolve(next()); break;
      case "--base": opts.base = next(); break;
      case "--min-confidence": opts.minConfidence = Number(next()); break;
      case "--event": opts.event = next(); break;
      case "--model": opts.model = next(); break;
      case "--focus": opts.focus = next(); break;
      case "--timeout-minutes": opts.timeoutMinutes = Number(next()); break;
      case "--fetch": opts.fetch = true; break;
      case "--dry-run": opts.dryRun = true; break;
      case "--json": opts.json = true; break;
      case "--self-check": opts.selfCheck = true; break;
      default:
        throw new Error(`Unknown argument: ${arg}`);
    }
  }
  if (!opts.pr && !opts.selfCheck) {
    throw new Error("--pr <N> is required.");
  }
  if (!Number.isFinite(opts.timeoutMinutes) || opts.timeoutMinutes < 0) {
    throw new Error("--timeout-minutes needs a number of minutes (0 for no deadline).");
  }
  return opts;
}

function run(cmd, args, options = {}) {
  const stdout = execFileSync(cmd, args, {
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
    ...options
  });
  return stdout;
}

// Locate the codex companion script in the plugin cache, preferring the highest
// installed version. The plugin is vendored and version-stamped, so we never
// hard-code a path or fork it.
function findCompanion() {
  const roots = [
    path.join(os.homedir(), ".claude", "plugins", "cache", "openai-codex", "codex"),
    path.join(os.homedir(), ".claude", "plugins", "marketplaces", "openai-codex", "plugins", "codex")
  ];
  const candidates = [];
  for (const root of roots) {
    if (!fs.existsSync(root)) {
      continue;
    }
    const direct = path.join(root, "scripts", "codex-companion.mjs");
    if (fs.existsSync(direct)) {
      candidates.push(direct);
      continue;
    }
    for (const version of fs.readdirSync(root)) {
      const candidate = path.join(root, version, "scripts", "codex-companion.mjs");
      if (fs.existsSync(candidate)) {
        candidates.push(candidate);
      }
    }
  }
  if (candidates.length === 0) {
    throw new Error(
      "Could not find codex-companion.mjs. Install the OpenAI Codex CLI plugin first."
    );
  }
  // Highest version path sorts last lexically for the version-stamped layout.
  candidates.sort();
  const retval = candidates[candidates.length - 1];
  return retval;
}

function getPrMeta(repo, pr) {
  const args = ["pr", "view", String(pr), "--json", "baseRefName,headRefName,headRefOid"];
  if (repo) {
    args.push("--repo", repo);
  }
  const retval = JSON.parse(run("gh", args));
  return retval;
}

function getRepoSlug(explicit, repoDir) {
  if (explicit) {
    return explicit;
  }
  const retval = run("gh", ["repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], {
    cwd: repoDir
  }).trim();
  return retval;
}

// Stops what the companion still runs for this checkout: each job it lists as running is cancelled through
// the companion's own `cancel`, which interrupts the Codex turn and ends the job's process. A job left over
// from an earlier run that died is listed too, and is cancelled with it. Returns what was done, as text.
function cancelRunning(companion, repoDir) {
  let ids = [];
  try {
    const status = JSON.parse(
      run(process.execPath, [companion, "status", "--json", "--cwd", repoDir], { cwd: repoDir, timeout: 30000 })
    );
    ids = (Array.isArray(status.running) ? status.running : []).map((job) => job.id).filter(Boolean);
  } catch (err) {
    ids = [];
  }
  const done = [];
  for (const id of ids) {
    try {
      const answer = JSON.parse(
        run(process.execPath, [companion, "cancel", id, "--json", "--cwd", repoDir], { cwd: repoDir, timeout: 60000 })
      );
      done.push(`${id}: Codex turn ${answer.turnInterrupted ? "interrupted" : "not interrupted"}`);
    } catch (err) {
      done.push(`${id}: cancel failed`);
    }
  }
  const retval = done.length > 0 ? done.join("; ") : "the companion listed no running job";
  return retval;
}

// One Codex turn can go on without end: the model has been seen to give its final answer again and again
// (241 times in 78 minutes) while the companion waited, and the batch behind it waited too. So one answer
// has a deadline. When it passes, the turn is interrupted as well, because it would go on in the broker
// after the companion is gone, and the review fails with no payload, so a later run takes the PR again.
// Returns the answer and whether it had to be recovered from text the companion could not parse.
function runReview(companion, repoDir, base, model, focus, timeoutMs) {
  const args = [
    companion,
    "adversarial-review",
    "--json",
    "--cwd",
    repoDir,
    "--base",
    base,
    "--scope",
    "branch"
  ];
  if (model) {
    args.push("--model", model);
  }
  if (focus) {
    args.push(focus);
  }
  let raw = "";
  try {
    raw = run(process.execPath, args, { cwd: repoDir, timeout: timeoutMs > 0 ? timeoutMs : undefined });
  } catch (error) {
    if (error && error.code === "ETIMEDOUT") {
      const stopped = cancelRunning(companion, repoDir);
      const minutes = Number((timeoutMs / 60000).toFixed(2));
      throw new Error(`Codex review did not end within ${minutes} minute(s) and was stopped (${stopped}).`);
    }
    throw error;
  }
  const payload = JSON.parse(raw);
  const recovered = !payload.result;
  const result = payload.result || salvageResult(payload);
  if (!result) {
    const detail = payload.parseError || payload.codex?.stderr || "no structured result";
    throw new Error(`Codex review returned no findings: ${detail}`);
  }
  const retval = { result, recovered };
  return retval;
}

// The companion parses the model's output into `result`. That parse is flaky: the model
// intermittently emits its JSON object followed by trailing prose, and the companion then
// reports e.g. `parseError: "Unexpected non-whitespace character after JSON at position
// 183"`, leaves `result` empty, and a complete review is thrown away. Observed twice in a
// row on one PR and not at all on the next run of the same diff, so re-running is a coin
// flip rather than a fix.
//
// The companion does preserve the model's untouched output in `rawOutput`, so the findings
// are still there to be recovered: decode the FIRST complete JSON value and ignore whatever
// follows it. JSON.parse cannot do this (it rejects trailing content), so this walks
// candidate end positions from the first `{`. Returns null when nothing usable is found, so
// the caller still fails loudly rather than silently reviewing nothing. Whether a recovered
// answer is taken is the caller's decision (see diffInPrompt), and the caller says so.
function salvageResult(payload) {
  const raw = typeof payload.rawOutput === "string" ? payload.rawOutput : "";
  const start = raw.indexOf("{");
  if (start < 0) {
    return null;
  }
  for (let end = raw.length; end > start; end--) {
    if (raw[end - 1] !== "}") {
      continue;
    }
    let candidate;
    try {
      candidate = JSON.parse(raw.slice(start, end));
    } catch {
      continue;
    }
    if (candidate && Array.isArray(candidate.findings)) {
      return candidate;
    }
  }
  return null;
}

// Build a map of file -> Set(new-file line numbers) that are commentable on the
// RIGHT side of the PR diff (added and context lines inside hunks).
function commentableLines(diffText) {
  const map = new Map();
  let file = null;
  let newLine = 0;
  let inHunk = false;
  const add = (line) => {
    if (!map.has(file)) {
      map.set(file, new Set());
    }
    map.get(file).add(line);
  };
  for (const text of diffText.split("\n")) {
    if (text.startsWith("diff --git")) {
      file = null;
      inHunk = false;
    } else if (text.startsWith("--- ")) {
      // left-side header, ignore
    } else if (text.startsWith("+++ ")) {
      const p = text.slice(4).trim();
      file = p === "/dev/null" ? null : p.replace(/^b\//, "");
      inHunk = false;
    } else if (text.startsWith("@@")) {
      const m = /@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(text);
      newLine = m ? Number(m[1]) : 0;
      inHunk = Boolean(m);
    } else if (inHunk && file) {
      const c = text[0];
      if (c === "+") {
        add(newLine);
        newLine += 1;
      } else if (c === " ") {
        add(newLine);
        newLine += 1;
      } else if (c === "-" || c === "\\") {
        // deletion (left side) or "no newline at eof": no RIGHT advance
      }
    }
  }
  return map;
}

function findingHeading(f) {
  const retval = `**[${f.severity}] ${f.title}** _(confidence ${f.confidence.toFixed(2)})_`;
  return retval;
}

function inlineBody(f) {
  const lines = [
    findingHeading(f),
    "",
    f.body,
    "",
    `**Recommendation:** ${f.recommendation}`,
    "",
    `<sub>codex adversarial review</sub>`
  ];
  const retval = lines.join("\n");
  return retval;
}

function anchorComment(f, commentable) {
  const lines = commentable.get(f.file);
  if (!lines) {
    return null;
  }
  const endIn = lines.has(f.line_end);
  const startIn = lines.has(f.line_start);
  const comment = { path: f.file, side: "RIGHT", body: inlineBody(f) };
  if (endIn && startIn && f.line_start < f.line_end) {
    comment.start_line = f.line_start;
    comment.start_side = "RIGHT";
    comment.line = f.line_end;
    return comment;
  }
  if (endIn) {
    comment.line = f.line_end;
    return comment;
  }
  if (startIn) {
    comment.line = f.line_start;
    return comment;
  }
  return null;
}

function rollupLine(f) {
  const retval = `- \`${f.file}:${f.line_start}-${f.line_end}\` ${findingHeading(f)}\n  ${f.body} _(fix: ${f.recommendation})_`;
  return retval;
}

function buildReview(result, commentable, opts, headOid) {
  const inline = [];
  const outOfDiff = [];
  const lowConfidence = [];

  for (const f of result.findings) {
    if (f.confidence < opts.minConfidence) {
      lowConfidence.push(f);
      continue;
    }
    const comment = anchorComment(f, commentable);
    if (comment) {
      inline.push(comment);
    } else {
      outOfDiff.push(f);
    }
  }

  const body = [];
  body.push(`<!-- ${MARKER} sha=${headOid} -->`);
  body.push(`## Codex Adversarial Review — ${result.verdict}`);
  body.push("");
  body.push(result.summary);

  if (result.next_steps && result.next_steps.length > 0) {
    body.push("");
    body.push("### Next steps");
    for (const step of result.next_steps) {
      body.push(`- ${step}`);
    }
  }
  if (outOfDiff.length > 0) {
    body.push("");
    body.push("### Findings outside the diff");
    body.push("_(could not be attached inline; lines are not part of this PR's diff)_");
    for (const f of outOfDiff) {
      body.push(rollupLine(f));
    }
  }
  if (lowConfidence.length > 0) {
    body.push("");
    body.push(`<details><summary>Lower-confidence findings (below ${opts.minConfidence})</summary>`);
    body.push("");
    for (const f of lowConfidence) {
      body.push(rollupLine(f));
    }
    body.push("");
    body.push("</details>");
  }

  const review = {
    commit_id: headOid,
    event: opts.event,
    body: body.join("\n"),
    comments: inline
  };
  const retval = { review, counts: { inline: inline.length, outOfDiff: outOfDiff.length, lowConfidence: lowConfidence.length } };
  return retval;
}

function postReview(repo, pr, review) {
  const tmp = path.join(os.tmpdir(), `codex-pr-review-${pr}-${process.pid}.json`);
  fs.writeFileSync(tmp, JSON.stringify(review));
  try {
    run("gh", ["api", `repos/${repo}/pulls/${pr}/reviews`, "--method", "POST", "--input", tmp]);
  } finally {
    fs.rmSync(tmp, { force: true });
  }
}

// Every path the PR's diff names, on either side, so a finding on a deleted file still counts.
function changedFiles(diffText) {
  const retval = new Set();
  for (const text of diffText.split("\n")) {
    const m = /^diff --git a\/(.+) b\/(.+)$/.exec(text);
    if (m) {
      retval.add(m[1]);
      retval.add(m[2]);
    }
  }
  return retval;
}

// The path a finding names, relative to the checkout: "a/b", "./a/b" and an absolute path inside the
// checkout all give "a/b". Null for no path, for the checkout itself (".") and for a path that leaves it.
function repoRelative(repoDir, file) {
  let retval = null;
  if (typeof file === "string" && file.length > 0) {
    const rel = path.relative(repoDir, path.resolve(repoDir, file));
    if (rel.length > 0 && rel !== ".." && !rel.startsWith(".." + path.sep) && !path.isAbsolute(rel)) {
      retval = rel;
    }
  }
  return retval;
}

function isRegularFile(target) {
  let retval = false;
  try {
    retval = fs.statSync(target).isFile();
  } catch (err) {
    retval = false;
  }
  return retval;
}

// Whether the Codex plugin put this diff into the prompt. When it did not, the model has to read the diff
// itself, and sometimes it does not: it answers at once from the PR's description, with invented line
// ranges, and says that it read the diff. Every answer found like that (6 of 105 reviews of PRs with 3 or
// more files, on one machine in three days) had been given twice in one message, which is what the
// companion cannot parse; none of the other 99 had. So an answer that had to be recovered, for a diff
// that was not in the prompt, is not taken as a review. The sizes are read from the PR's diff as GitHub
// gives it, which can differ a little from the plugin's own git diff near the byte limit.
function diffInPrompt(diffText) {
  const files = diffText.split("\n").filter((text) => text.startsWith("diff --git ")).length;
  const retval = files <= INLINE_DIFF_MAX_FILES && Buffer.byteLength(diffText, "utf8") <= INLINE_DIFF_MAX_BYTES;
  return retval;
}

// The model sometimes ends its turn right after announcing what it will do. The answer is then
// schema-valid JSON that reads like a review and says nothing: "needs-attention" with the plan as its
// summary and no finding, or with one "finding" that is the preamble, on a path that is no file: ".",
// "(repo)", "n/a", "TBD", "global". The prompt allows an answer without findings only as "approve".
// So an answer is a review when it is "approve", or when at least one finding names a real file: a
// file the PR changes (a deleted one counts), or a regular file inside the checkout. The second half
// keeps the review whose only finding is on a file the PR does not change, such as a caller that the
// change breaks.
function isReview(result, changed, repoDir) {
  const findings = Array.isArray(result.findings) ? result.findings : [];
  const grounded = findings.filter((f) => {
    const rel = repoRelative(repoDir, f.file);
    const retval = rel !== null && (changed.has(rel) || isRegularFile(path.join(repoDir, rel)));
    return retval;
  }).length;
  const retval = result.verdict === "approve" || grounded > 0;
  return retval;
}

// What to do with one answer: "take" it, or ask again because it is "blind" (it had to be recovered, and
// the diff was not in the prompt, see diffInPrompt) or "empty" (see isReview). Blind comes first: such an
// answer can name the PR's own files, and can even be an approve.
function judge(candidate, recovered, inPrompt, changed, repoDir) {
  let retval = "empty";
  if (recovered && !inPrompt) {
    retval = "blind";
  } else if (isReview(candidate, changed, repoDir)) {
    retval = "take";
  }
  return retval;
}

function selfCheck() {
  // The checkout of the cases is this script's own directory, and this script is its one known file.
  const self = fileURLToPath(import.meta.url);
  const repoDir = path.dirname(self);
  const here = path.basename(self);
  const changed = changedFiles("diff --git a/src/A.java b/src/A.java\n--- a/src/A.java\n+++ b/src/A.java\ndiff --git a/old.txt b/old.txt\n");
  const cases = [
    [false, { verdict: "needs-attention", findings: [] }],
    [false, { verdict: "needs-attention", findings: [{ file: "." }] }],
    [false, { verdict: "needs-attention", findings: [{ file: "(repo)" }] }],
    [false, { verdict: "needs-attention", findings: [{ file: "n/a" }] }],
    [false, { verdict: "needs-attention", findings: [{}] }],
    [false, { verdict: "needs-attention", findings: [{ file: "src/Elsewhere.java" }] }],
    [false, { verdict: "needs-attention", findings: [{ file: path.join("..", "elsewhere", here) }] }],
    [false, { verdict: "needs-attention", findings: [{ file: path.join(path.dirname(repoDir), "x", here) }] }],
    [true, { verdict: "needs-attention", findings: [{ file: "." }, { file: "src/A.java" }] }],
    [true, { verdict: "needs-attention", findings: [{ file: "./src/A.java" }] }],
    [true, { verdict: "needs-attention", findings: [{ file: path.join(repoDir, "src", "A.java") }] }],
    [true, { verdict: "needs-attention", findings: [{ file: "old.txt" }] }],
    [true, { verdict: "needs-attention", findings: [{ file: here }] }],
    [true, { verdict: "needs-attention", findings: [{ file: self }] }],
    [true, { verdict: "approve", findings: [] }]
  ];
  const bad = cases.filter(([want, result]) => isReview(result, changed, repoDir) !== want).map((c) => JSON.stringify(c));
  let count = cases.length;
  const expect = (name, got, want) => {
    count += 1;
    if (JSON.stringify(got) !== JSON.stringify(want)) {
      bad.push(`${name}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
    }
  };

  const grounded = { verdict: "needs-attention", findings: [{ file: "src/A.java" }] };
  expect("a parsed answer on a real file is taken", judge(grounded, false, false, changed, repoDir), "take");
  expect("a recovered answer is taken when the diff was in the prompt", judge(grounded, true, true, changed, repoDir), "take");
  expect("a recovered answer is blind when it was not", judge(grounded, true, false, changed, repoDir), "blind");
  expect("a recovered approve is blind too", judge({ verdict: "approve", findings: [] }, true, false, changed, repoDir), "blind");
  expect("an answer with no finding is empty", judge({ verdict: "needs-attention", findings: [] }, false, true, changed, repoDir), "empty");

  const twoFiles = "diff --git a/a b/a\n+x\ndiff --git a/b b/b\n+y\n";
  expect("a diff of two files is in the prompt", diffInPrompt(twoFiles), true);
  expect("a diff of three files is not", diffInPrompt(twoFiles + "diff --git a/c b/c\n+z\n"), false);
  expect("a large diff of one file is not", diffInPrompt("diff --git a/a b/a\n" + "x".repeat(INLINE_DIFF_MAX_BYTES)), false);

  // A stand-in for the companion: it hangs, or prints the payload file, and it records each cancel.
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "review-self-check-"));
  const fake = path.join(dir, "companion.mjs");
  fs.writeFileSync(fake, [
    'import fs from "node:fs";',
    'const dir = process.env.FAKE_DIR;',
    'const command = process.argv[2];',
    'if (command === "status") {',
    '  process.stdout.write(JSON.stringify({ running: [{ id: "job-new" }, { id: "job-old" }] }));',
    '} else if (command === "cancel") {',
    '  fs.appendFileSync(dir + "/cancelled", process.argv[3] + "\\n");',
    '  process.stdout.write(JSON.stringify({ jobId: process.argv[3], turnInterrupted: process.argv[3] === "job-new" }));',
    '} else if (process.env.FAKE_MODE === "hang") {',
    '  setInterval(() => {}, 1000);',
    '} else {',
    '  process.stdout.write(fs.readFileSync(dir + "/payload.json", "utf8"));',
    '}'
  ].join("\n"));
  process.env.FAKE_DIR = dir;
  const answer = (payload) => {
    fs.writeFileSync(path.join(dir, "payload.json"), JSON.stringify(payload));
    let retval = null;
    try {
      const got = runReview(fake, dir, "origin/main", null, "", 20000);
      retval = [got.recovered, got.result.verdict, got.result.findings.length];
    } catch (error) {
      retval = error.message;
    }
    return retval;
  };
  process.env.FAKE_MODE = "answer";
  const one = { verdict: "needs-attention", findings: [{ file: "a" }] };
  expect("an answer the companion parsed", answer({ result: one }), [false, "needs-attention", 1]);
  expect("an answer given twice is recovered, and said to be",
    answer({ parseError: "Unexpected non-whitespace character", rawOutput: JSON.stringify(one) + "\n" + JSON.stringify(one) }),
    [true, "needs-attention", 1]);
  expect("an answer with nothing to recover fails", answer({ parseError: "x", rawOutput: "no json here" }),
    "Codex review returned no findings: x");
  process.env.FAKE_MODE = "hang";
  let late = "";
  try {
    runReview(fake, dir, "origin/main", null, "", 500);
  } catch (error) {
    late = error.message;
  }
  expect("an answer that never ends is stopped", late,
    "Codex review did not end within 0.01 minute(s) and was stopped (job-new: Codex turn interrupted; job-old: Codex turn not interrupted).");
  let cancelled = "";
  try {
    cancelled = fs.readFileSync(path.join(dir, "cancelled"), "utf8");
  } catch (err) {
    cancelled = "";
  }
  expect("and every job the companion lists as running is cancelled", cancelled, "job-new\njob-old\n");
  fs.rmSync(dir, { recursive: true, force: true });

  process.stdout.write(bad.length === 0 ? `self-check: ok, ${count} cases\n` : `self-check: FAILED\n${bad.join("\n")}\n`);
  const retval = bad.length === 0 ? 0 : 1;
  return retval;
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (opts.selfCheck) {
    process.exitCode = selfCheck();
    return;
  }
  const repo = getRepoSlug(opts.repo, opts.repoDir);
  const meta = getPrMeta(opts.repo, opts.pr);
  const base = opts.base || `origin/${meta.baseRefName}`;
  const headOid = meta.headRefOid;

  if (opts.fetch) {
    run("git", ["fetch", "origin", meta.baseRefName], { cwd: opts.repoDir });
  }

  const companion = findCompanion();
  const diffText = run("gh", ["pr", "diff", String(opts.pr), "--repo", repo]);
  const commentable = commentableLines(diffText);
  const changed = changedFiles(diffText);
  const inPrompt = diffInPrompt(diffText);
  const timeoutMs = Math.round(opts.timeoutMinutes * 60000);
  // Ask again when the answer is not a review (see isReview and diffInPrompt), and fail loudly if it keeps
  // coming, so that no payload is written and the next run takes the PR again. An answer that runs over
  // its deadline ends the review at once (see runReview).
  let result = null;
  for (let attempt = 1; attempt <= 3 && !result; attempt += 1) {
    const { result: candidate, recovered } = runReview(companion, opts.repoDir, base, opts.model, opts.focus, timeoutMs);
    const count = Array.isArray(candidate.findings) ? candidate.findings.length : 0;
    const verdict = judge(candidate, recovered, inPrompt, changed, opts.repoDir);
    if (verdict === "blind") {
      process.stderr.write(
        `note: attempt ${attempt} gave an answer that the companion could not parse, for a diff that was not in the prompt; ` +
          "answers like that were written without the diff: not a review\n"
      );
    } else if (verdict === "take") {
      if (recovered) {
        process.stderr.write(`note: recovered ${count} finding(s) from rawOutput after a companion parse error\n`);
      }
      result = candidate;
    } else {
      process.stderr.write(
        `note: attempt ${attempt} returned "${candidate.verdict}" with ${count} finding(s), none on a real file: not a review\n`
      );
    }
  }
  if (!result) {
    throw new Error("Codex returned no review in 3 attempts: no answer was a review (see the notes above).");
  }
  const { review, counts } = buildReview(result, commentable, opts, headOid);

  if (opts.dryRun) {
    process.stdout.write(JSON.stringify(review, null, 2) + "\n");
    return;
  }

  postReview(repo, opts.pr, review);

  if (opts.json) {
    process.stdout.write(JSON.stringify({ repo, pr: Number(opts.pr), verdict: result.verdict, ...counts }, null, 2) + "\n");
  } else {
    process.stdout.write(
      `Posted ${review.event} review on ${repo}#${opts.pr} (${result.verdict}): ` +
        `${counts.inline} inline, ${counts.outOfDiff} out-of-diff, ${counts.lowConfidence} low-confidence.\n`
    );
  }
}

try {
  main();
} catch (error) {
  process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
  process.exitCode = 1;
}

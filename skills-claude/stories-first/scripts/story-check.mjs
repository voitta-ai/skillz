// Compares the numbered examples in stories/ with the names of the Playwright tests and with the arrows of the maps.
// Run it from the project's folder: node story-check.mjs [folder with the stories]
import { execFileSync } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";

const FOLDER = process.argv[2] ?? "stories";
const run = (command, args) => execFileSync(command, args, { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });

// The examples of every page, and the arrows of its maps. A story that is planned or dropped needs no tests yet, or no longer.
const examples = [];
const arrows = [];
for (const file of readdirSync(FOLDER).filter((name) => name.endsWith(".md") && name !== "TEMPLATE.md")) {
  let active = true;
  let block = ""; // "mermaid", "map" once it turns out to be a state diagram, "other" for any other block
  for (const line of readFileSync(`${FOLDER}/${file}`, "utf8").split(/\r?\n/)) {
    if (/^\s*```/.test(line)) block = block ? "" : /^\s*```mermaid\b/.test(line) ? "mermaid" : "other";
    else if (block === "mermaid" && /^\s*stateDiagram/.test(line)) block = "map";
    else if (block === "map" && /^(?!\s*(\[\*\]|%%)).*-->/.test(line)) arrows.push({ file, text: line.trim() });
    if (block) continue;
    if (/^#{1,3} /.test(line)) active = true;
    if (/^\*Status: *(Planned|Dropped)\b/.test(line)) active = false;
    const [, number, byHand, text] = line.match(/^- \*\*([A-Z]+\d+\.\d+)\*\*( \(by hand\))? *(.*)/) ?? [];
    if (number) examples.push({ number, text, needsTest: active && !byHand && !text.startsWith("Dropped") });
  }
}

// Playwright's own list, so that names built in a loop count too. Skipped tests don't count.
const report = JSON.parse(run("npx", ["playwright", "test", "--list", "--reporter=json"]));
const specs = (suite) => [...(suite.specs ?? []), ...(suite.suites ?? []).flatMap(specs)];
const tested = new Set(report.suites.flatMap(specs)
  .filter((spec) => spec.tests.some((test) => test.expectedStatus !== "skipped"))
  .flatMap((spec) => spec.title.match(/\b[A-Z]+\d+\.\d+\b/g) ?? []));

const numbers = examples.map((example) => example.number);
for (const { number, text, needsTest } of examples) if (needsTest && !tested.has(number)) console.log(`No test:     ${number} ${text}`);
for (const number of tested) if (!numbers.includes(number)) console.log(`No example:  ${number} is in a test's name, but on no page`);
for (const { file, text } of arrows) {
  const used = text.match(/\b[A-Z]+\d+\.\d+\b/g) ?? [];
  if (!used.length) console.log(`Arrow:       ${text} has no example (${file})`);
  for (const number of used) if (!numbers.includes(number)) console.log(`Arrow:       ${text} names ${number}, which is on no page (${file})`);
}
for (const number of new Set(numbers.filter((n, i) => numbers.indexOf(n) !== i))) console.log(`Used twice:  ${number}`);

// The same story number with another name, on a branch that is not merged yet. Run "git fetch" first.
const names = new Map(); // story number: name: the places that use it
const branches = run("git", ["branch", "-r", "--no-merged", "HEAD", "--format=%(refname:short)"]).split("\n").filter(Boolean);
for (const place of ["HEAD", ...branches]) {
  let found = "";
  try { found = run("git", ["grep", "-hE", "^### [A-Z]+[0-9]+\\. ", place, "--", FOLDER, `:!${FOLDER}/TEMPLATE.md`]); } catch { /* no stories there */ }
  for (const [, number, name] of found.matchAll(/^### ([A-Z]+\d+)\. +(.+)$/gm)) {
    const uses = names.get(number) ?? names.set(number, new Map()).get(number);
    uses.set(name, [...(uses.get(name) ?? []), place]);
  }
}
for (const [number, uses] of names) {
  if (uses.size > 1) console.log(`Two stories: ${number} is ${[...uses].map(([name, places]) => `"${name}" (${places.join(", ")})`).join(" and ")}`);
}

// Turns a solution that Alloy wrote with "-t text" into a picture of its steps, in the words of the story.
// node alloy-steps.mjs solution.txt names.json > steps.mmd
import { readFileSync } from "node:fs";

const [solution, namesFile] = process.argv.slice(2);
const names = JSON.parse(readFileSync(namesFile, "utf8"));

// One map for each state: the set or field, and what is in it.
const states = [];
let loopTo = -1;
for (const line of readFileSync(solution, "utf8").split(/\r?\n/)) {
  if (/^-+State \d+/.test(line)) {
    if (line.includes("(loop)")) loopTo = states.length;
    states.push(new Map());
  }
  const [, name, values] = line.match(/^this\/([^=]+)=\{(.*)\}$/) ?? [];
  if (name && states.length) states.at(-1).set(name.replace("<:", "."), values ? values.split(", ") : []);
}
if (!states.length) throw new Error(`${solution} has no steps. Was it written with "-t text", from a model with "var"?`);

// The words for one change. A change that names.json has no words for is shown as it is, so that nothing gets lost.
function words(sign, set, value) {
  const atoms = value.split("->").map((atom) => names[atom] ?? atom);
  const text = names[`${sign}${set}`] ?? `${sign}${set}: {0}${atoms.length > 1 ? " -> {1}" : ""}${atoms.length > 2 ? " -> {2}" : ""}`;
  const retval = text.replace(/\{(\d)\}/g, (_, index) => atoms[index] ?? "");
  return retval;
}

// The changes of one step, in the order that names.json has them. Those without words come last.
function changes(before, after) {
  const found = [];
  for (const [set, values] of after) {
    const old = before.get(set) ?? [];
    for (const value of old) if (!values.includes(value)) found.push(["-", set, value]);
    for (const value of values) if (!old.includes(value)) found.push(["+", set, value]);
  }
  const place = ([sign, set]) => (Object.keys(names).indexOf(`${sign}${set}`) + 1) || Infinity;
  const retval = found.sort((a, b) => (place(a) < place(b) ? -1 : place(a) > place(b) ? 1 : 0)).map((change) => words(...change)).filter(Boolean);
  return retval;
}

const quote = (text) => `["${text.replaceAll('"', "#quot;")}"]`;
const lines = ["flowchart TB"];
states.forEach((state, index) => {
  const happened = index ? changes(states[index - 1], state) : [names.start ?? "Start"];
  lines.push(`  s${index}${quote(`${index + 1}. ${happened.join("<br>") || "Nothing changes"}`)}`);
  if (index) lines.push(`  s${index - 1} --> s${index}`);
});
if (loopTo >= 0 && loopTo < states.length - 1) lines.push(`  s${states.length - 1} -. "and again" .-> s${loopTo}`);
if (names.end) lines.push(`  s${states.length - 1} --> stuck${quote(names.end)}`, "  style stuck fill:#fde8e6,stroke:#c9342a,color:#9c1c12");
console.log(lines.join("\n"));

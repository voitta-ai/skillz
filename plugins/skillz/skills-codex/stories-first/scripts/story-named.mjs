// Checks that a pull request's description names the stories it changes, or says why there are none.
// PR_BODY holds the description: PR_BODY="Stories: LN2" node story-named.mjs [folder with the stories]
import { readdirSync, readFileSync } from "node:fs";

const FOLDER = process.argv[2] ?? "stories";
const pages = readdirSync(FOLDER).filter((name) => name.endsWith(".md") && name !== "TEMPLATE.md");
const known = pages.flatMap((name) => [...readFileSync(`${FOLDER}/${name}`, "utf8").matchAll(/^### ([A-Z]+\d+)\. /gm)].map((match) => match[1]));

// What is wrong with one answer, such as "LN2" or "none, only moves files". Nothing when it is fine. One story that exists is enough:
// the rest of the text may name other things that look like a number, such as "Q3" or a story that is still in an issue.
function wrong(answer) {
  let retval = "";
  const named = [...new Set(answer.match(/\b[A-Z]{1,3}\d+\b/g) ?? [])];
  const none = answer.match(/^\W*none\b\W*(.*)/i);
  if (none) retval = /\w+\W+\w+/.test(none[1]) ? "" : 'Say why there are none, for example "Stories: none, only moves files".';
  else if (!named.length) retval = MISSING;
  else if (!named.some((number) => known.includes(number))) retval = `${named.join(", ")}: no page in ${FOLDER}/ has a story with that number.`;
  return retval;
}

// An answer is a line such as "Stories: LN2" or "Story LN2 (new): ...", with the text or list that belongs to it: what is indented under a list
// item, or the rest of the paragraph and a list right after it. Without such a line, it is everything under a heading "Stories".
const MISSING = 'Add a line such as "Stories: LN2", or "Stories: none, only moves files".';
const visible = (process.env.PR_BODY ?? "").split(/<!--[\s\S]*?(?:-->|$)/).join(" "); // GitHub hides comments, also one that is never closed
const answers = [];
const section = [];
let level = 0; // of the heading "Stories" we are under
let indent = -1; // of the "Stories:" line we are under
let item = false; // is that line a list item?
let gap = false; // was there an empty line since?
const ITEM = /^\s*(?:[-*+]\s|\d+[.)]\s|\|)/;
for (const line of visible.split(/\r?\n/)) {
  const [, marks, title] = line.match(/^(#+) +(.*)$/) ?? [];
  const [, before, after] = line.match(/^[^\w#]*Stor(?:y|ies)\b([^:]*):(.*)$/i) ?? [];
  const margin = line.search(/\S/);
  if (marks) {
    indent = -1;
    if (/^\W*Stor(?:y|ies)\W*$/i.test(title)) level = marks.length;
    else if (marks.length <= level) level = 0;
  } else if (before !== undefined) {
    indent = margin;
    item = ITEM.test(line);
    gap = false;
    answers.push(/^\W*none\b/i.test(after) ? after : `${before} ${after}`);
  } else if (margin < 0) gap = true;
  else if (indent >= 0 && (margin > indent || (!item && (!gap || ITEM.test(line))))) answers.push(`${answers.pop()}\n${line}`);
  else indent = -1;
  if (level && !marks) section.push(line);
}
const problems = (answers.length ? answers : [section.join("\n").trim()]).map(wrong);
const found = problems.includes("") ? "" : (problems.find((text) => text !== MISSING) ?? MISSING);
console.log(found || "The stories are named.");
process.exitCode = found ? 1 : 0;

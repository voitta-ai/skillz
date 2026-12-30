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

// An answer is on a line such as "Stories: LN2" or "Story LN2 (new): ...", or anywhere under a heading "Stories".
const MISSING = 'Add a line such as "Stories: LN2", or "Stories: none, only moves files".';
const visible = (process.env.PR_BODY ?? "").split(/<!--[\s\S]*?(?:-->|$)/).join(" "); // GitHub hides comments, also one that is never closed
const answers = [
  ...[...visible.matchAll(/^\W*Stor(?:y|ies)\b([^:\n]*):(.*)$/gim)].map(([, before, after]) => (/^\W*none\b/i.test(after) ? after : `${before} ${after}`)),
  ...visible.split(/^(?=#+ )/m).filter((section) => /^#+ *Stor(?:y|ies)\s*$/im.test(section.split("\n")[0])).map((section) => section.replace(/^.*\n?/, "").trim()),
];
const problems = answers.map(wrong);
const found = problems.includes("") ? "" : (problems.find((text) => text !== MISSING) ?? MISSING);
console.log(found || "The stories are named.");
process.exitCode = found ? 1 : 0;

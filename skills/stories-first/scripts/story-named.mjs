// Checks that a pull request's description names the stories it changes, or says why there are none.
// PR_BODY holds the description: PR_BODY="Stories: LN2" node story-named.mjs [folder with the stories]
import { readdirSync, readFileSync } from "node:fs";

const FOLDER = process.argv[2] ?? "stories";
const pages = readdirSync(FOLDER).filter((name) => name.endsWith(".md") && name !== "TEMPLATE.md");
const known = pages.flatMap((name) => [...readFileSync(`${FOLDER}/${name}`, "utf8").matchAll(/^### ([A-Z]+\d+)\. /gm)].map((match) => match[1]));

function problem(body) {
  let retval = "";
  const visible = body.split(/<!--[\s\S]*?(?:-->|$)/).join(" "); // GitHub hides comments, also one that is never closed
  const [, answer] = visible.match(/^\W*Stor(?:y|ies)\b[^:\n]*:[ *]*(.*)$/im) ?? [];
  const named = [...new Set((answer ?? "").match(/\b[A-Z]{1,3}\d+\b/g) ?? [])];
  const unknown = named.filter((number) => !known.includes(number));
  const none = answer?.match(/^\W*none\b\W*(.*)/i);
  if (none) retval = /\w+\W+\w+/.test(none[1]) ? "" : 'Say why there are none, for example "Stories: none, only moves files".';
  else if (!named.length) retval = 'Add a line such as "Stories: LN2", or "Stories: none, only moves files".';
  else if (unknown.length) retval = `${unknown.join(", ")}: no page in ${FOLDER}/ has a story with that number.`;
  return retval;
}

const found = problem(process.env.PR_BODY ?? "");
console.log(found || "The stories are named.");
process.exitCode = found ? 1 : 0;

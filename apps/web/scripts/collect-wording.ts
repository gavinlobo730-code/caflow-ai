/**
 * COLLECT EVERY SCREEN'S WORDING IN ONE FILE, OR WRITE THE SCREENS IN ANOTHER LANGUAGE (POST-B-282). `docs/operations/translating-the-product.md` is how to use both.
 *
 *   pnpm wording                                  .wording/screens.json: each piece of wording once, with the files it stands in
 *   pnpm wording --language hi.json               what hi.json has no words for, and what it still has words for that no screen says any more
 *   pnpm wording --language hi.json --to <dir>    the same, and every screen file written into <dir> (a copy of apps/web) with those words
 *
 * The file is made when it is asked for and is not kept in the repository: a copy would be out of date the day after.
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { catalogue, screenFiles, storedIn, withWords } from "./wording.ts";

const WEB = resolve(import.meta.dirname, "..");
const OUT = join(WEB, "..", "..", ".wording");
const given = (flag: string) => { const i = process.argv.indexOf(flag); return i < 0 ? null : process.argv[i + 1] ?? null; };

const all = catalogue(WEB);
const language = given("--language");
if (!language) {
  mkdirSync(OUT, { recursive: true });
  writeFileSync(join(OUT, "screens.json"), `{\n${[...all].map(([words, files]) => `${JSON.stringify(words)}: ${JSON.stringify(files)}`).join(",\n")}\n}\n`);
  console.log(`${all.size} pieces of wording from ${screenFiles(WEB).length} files, in .wording/screens.json`);
} else {
  const words: Record<string, string> = JSON.parse(readFileSync(language, "utf8"));
  const missing = [...all.keys()].filter((w) => !words[w]);
  const unused = Object.keys(words).filter((w) => !all.has(w));
  console.log(`${all.size - missing.length} of ${all.size} have words in ${language}; ${unused.length} in it are on no screen any more.`);
  for (const w of [...missing.slice(0, 20).map((x) => `  no words: ${x}`), ...unused.slice(0, 20).map((x) => `  on no screen: ${x}`)]) console.log(w);
  const to = given("--to");
  if (to) {
    if (resolve(to) === WEB) throw new Error("--to is the product's own source: give a copy of apps/web");
    const files = screenFiles(WEB).map((f): [string, string] => [f, readFileSync(join(WEB, f), "utf8")]);
    const stored = storedIn(files);
    for (const [file, text] of files) { const at = join(to, file); mkdirSync(dirname(at), { recursive: true }); writeFileSync(at, withWords(file, text, (w) => words[w] || null, stored)); }
    console.log(`${files.length} files written to ${to}`);
  }
}

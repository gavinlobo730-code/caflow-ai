/** A search the browser makes finds a number by its own spelling (24 December 2026): see lib/supabase/searchText.ts and, on the server, core/search_text.py. */
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { typedForLike } from "./searchText.ts";

test("a character that would end the condition stands for any one character, and a typed wildcard for itself", () => {
  assert.equal(typedForLike(" INV(12)/25-26, copy "), "INV_12_/25-26_ copy");
  assert.equal(typedForLike("50%_\\"), "50\\%\\_\\\\");
  assert.equal(typedForLike("BILL/25-26/0042"), "BILL/25-26/0042");
});

test("nothing in the browser puts typed words into an or() without it", () => {
  const web = join(import.meta.dirname, "..", "..");
  const files: string[] = [];
  const walk = (dir: string) => {
    for (const name of readdirSync(dir)) {
      const at = join(dir, name);
      if (statSync(at).isDirectory()) walk(at);
      else if (/\.tsx?$/.test(name) && !name.endsWith(".test.ts")) files.push(at);
    }
  };
  for (const dir of ["app", "components", "lib"]) walk(join(web, dir));
  let read = 0;
  for (const file of files) {
    for (const m of readFileSync(file, "utf8").matchAll(/\.or\(\s*`[^`]*ilike[^`]*`/g)) {
      read += 1;
      const inside = [...m[0].matchAll(/\$\{([^}]*)\}/g)].map((x) => x[1]);
      const source = readFileSync(file, "utf8");
      for (const name of inside) assert.match(source, new RegExp(`const ${name} = typedForLike\\(`), `${file}: \${${name}} goes into an or() as it was typed`);
    }
  }
  assert.ok(read > 0, "the scan has gone blind");
});

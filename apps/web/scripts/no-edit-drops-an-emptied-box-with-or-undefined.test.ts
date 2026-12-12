// NO EDIT DROPS AN EMPTIED BOX WITH `|| undefined`, ON ANY SCREEN (POST-A-399, the rule over the whole tree). Run with:
//   node --experimental-strip-types --test scripts/no-edit-drops-an-emptied-box-with-or-undefined.test.ts
//
// THE DEFECT. An edit screen sent an optional box as `value.trim() || undefined`. `JSON.stringify` drops an undefined key, so a box the person had EMPTIED reached the server as
// nothing: the stored value stayed, and the screen said the record was saved. The six document editors, the masters, the bank rule, the entity, the lead, the library code, the
// product and the task template now send an emptied box that had a value on file as null (`lib/forms/editedValue`), and the routes that take it name what may be cleared.
// `an-edit-screen-clears-what-the-person-emptied.test.ts` holds the six document editors by name. THIS file is the rule for every other screen, including one not written yet.
//
// THE RULE. Wherever the tree calls an edit, `update…(id, payload)`, `edit…(id, payload)` or `patch…(id, payload)` (an `api.<area>.update(...)` call included), the payload
// must not carry a key spelled `key: <something> || undefined`, whether the payload is written inline or as a `const` object literal earlier in the same file. A CREATE may
// (nothing is on file, so there is nothing to keep by accident), and so a payload object shared by a create and an edit is the shape this finds.
//
// WHAT IT CANNOT SEE. A payload built key by key (`body.x = ...`), one handed through another function before the edit call, and an edit made with `apiFetch(..., { method:
// "PATCH" })` straight from a screen. The API side counts the doors that cannot clear a field whatever the screen sends
// (`tests/test_a_patch_handler_that_cannot_clear_a_field_is_named_and_the_list_only_shrinks.py`), so a screen that reaches one of those is a decision recorded there.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.resolve(import.meta.dirname, "..");
const SKIP = new Set(["node_modules", ".next", "out", "scripts"]);

function files(dir: string): string[] {
  const out: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (SKIP.has(entry.name)) continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...files(full));
    else if (/\.tsx?$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name)) out.push(full);
  }
  return out;
}

/** The text between the brace at `open` and its partner (strings are rare enough in a payload that braces in them are not handled). */
function braced(src: string, open: number): string {
  let depth = 1;
  let i = open + 1;
  while (i < src.length && depth) {
    if (src[i] === "{") depth += 1;
    else if (src[i] === "}") depth -= 1;
    i += 1;
  }
  return src.slice(open + 1, i - 1);
}

const DROPPED = /(\w+)\s*:\s*[^,\n]*\|\|\s*undefined/g;
const EDIT_CALL = /(?:api\.\w+\.)?(?:update|edit|patch)\w*\(\s*[\w.]+\s*,\s*(?:(\{)|(\w+)\s*[,)])/g;

/** Every edit call whose payload drops an emptied box: "file:line key, key". */
export function editsThatDropAnEmptiedBox(src: string, name: string): string[] {
  const found: string[] = [];
  for (const m of src.matchAll(EDIT_CALL)) {
    let payload: string | null = null;
    if (m[1] === "{") {
      payload = braced(src, (m.index ?? 0) + m[0].lastIndexOf("{"));
    } else {
      const before = src.slice(0, m.index);
      const decl = [...before.matchAll(new RegExp(`const\\s+${m[2]}\\b[^=]*=\\s*\\{`, "g"))].pop();
      if (decl) payload = braced(before, (decl.index ?? 0) + decl[0].length - 1);
    }
    if (!payload) continue;
    const keys = [...payload.matchAll(DROPPED)].map((k) => k[1]);
    if (keys.length) found.push(`${name}:${src.slice(0, m.index).split("\n").length} ${keys.join(", ")}`);
  }
  return found;
}

test("the scan reads both shapes of an edit payload, and leaves a create alone", () => {
  const shared = `const payload = { name: n, note: note.trim() || undefined };\nif (id) { await updateThing(id, payload); } else { await createThing(payload); }`;
  assert.deepEqual(editsThatDropAnEmptiedBox(shared, "x.tsx"), ["x.tsx:2 note"]);
  assert.deepEqual(editsThatDropAnEmptiedBox(`await api.leads.update(lead.id, { phone: p || undefined, name })`, "y.tsx"), ["y.tsx:1 phone"]);
  assert.deepEqual(editsThatDropAnEmptiedBox(`await createThing({ note: note.trim() || undefined })`, "z.tsx"), []);
  assert.deepEqual(editsThatDropAnEmptiedBox(`await updateThing(id, { note: editedText(note, onFile.note) })`, "w.tsx"), []);
});

test("no edit on any screen drops an emptied box with `|| undefined`", () => {
  const all = files(WEB);
  assert.ok(all.length > 300, `the scan found only ${all.length} files: it stopped reading the tree`);
  const found = all.flatMap((f) => editsThatDropAnEmptiedBox(fs.readFileSync(f, "utf8"), path.relative(WEB, f)));
  assert.deepEqual(found, [], "an edit sends an emptied box as nothing, so the stored value stays and the screen says saved: send it with lib/forms/editedValue " +
    `(editedText / editedChoice) against what the form opened with, and let the route name it in CLEARABLE: ${found.join("; ")}`);
});

/**
 * There is ONE document store, the client's documents (`client_documents`, /api/client-documents), and every screen stores into it and opens from it.
 *
 * There were two (POST-B-303). An invoice's save asks whether each stored file it names is one of the client's documents; the first version of the
 * shared control uploaded to the other store, so every invoice carrying a file would have been refused with "That document was not found.", and
 * the browser drive could not see it because its server is a stand-in. The other store and its routes are deleted; this holds that no screen or
 * client method names them again.
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.join(import.meta.dirname, "..");

function sources(dir: string): string[] {
  return fs.readdirSync(path.join(WEB, dir), { withFileTypes: true }).flatMap((e) => {
    const rel = path.posix.join(dir, e.name);
    return e.isDirectory() ? sources(rel) : /\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name) ? [rel] : [];
  });
}

const all = ["app", "components", "lib"].flatMap(sources).map((f) => [f, fs.readFileSync(path.join(WEB, f), "utf8")] as const);

test("no screen and no client method names the store that was deleted", () => {
  assert.ok(all.length > 500, "the scan found the tree");
  assert.deepEqual(all.filter(([, src]) => /\bapi\.documents\.|["'`]\/api\/documents\b/.test(src)).map(([f]) => f), []);
});

test("a file kept with an invoice, an entry or a bank line is uploaded to, and opened from, the client's documents", () => {
  for (const f of ["components/documents/KeptDocuments.tsx", "components/banking/EntryDetailModal.tsx"]) {
    const src = all.find(([name]) => name === f)![1];
    assert.match(src, /api\.clientDocuments\.upload\(form/, f);
    assert.match(src, /api\.clientDocuments\.downloadUrl\(\w+\.document_id\)/, f);
  }
});

test("the practice's Documents page lists every client's documents from that store, and offers a delete only to who may delete", () => {
  const src = all.find(([name]) => name === "app/documents/page.tsx")![1];
  assert.match(src, /api\.clientDocuments\.all\(\)/);
  assert.match(src, /can\("document", "delete"\)/);
  assert.doesNotMatch(src, /cannot be undone/);
});

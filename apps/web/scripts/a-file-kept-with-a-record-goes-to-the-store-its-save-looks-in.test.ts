/**
 * There are two document stores until POST-B-303 leaves one, and a file put in the wrong one cannot be kept with anything.
 *
 * An invoice's save asks whether each stored file it names is one of the CLIENT'S DOCUMENTS (`client_documents`, /api/client-documents). The
 * first version of the shared control uploaded to the older store (`documents`, /api/documents), so every invoice carrying a file would have
 * been refused with "That document was not found.", and the browser drive could not see it because its server is a stand-in. The rule is over
 * the doors: the older store is written by the two screens that read it back, and a new screen uploads to the client's documents.
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.join(import.meta.dirname, "..");
/** The practice's own Documents page lists the older store, and a bank line's file is checked against it (`bank_batch_service`). */
const OLDER_STORE = ["app/documents/page.tsx", "components/banking/EntryDetailModal.tsx"];

function screens(dir: string): string[] {
  return fs.readdirSync(path.join(WEB, dir), { withFileTypes: true }).flatMap((e) => {
    const rel = path.posix.join(dir, e.name);
    return e.isDirectory() ? screens(rel) : /\.tsx?$/.test(e.name) ? [rel] : [];
  });
}

test("only the two screens that read the older document store write to it", () => {
  const writers = ["app", "components"].flatMap(screens).filter((f) => /\bapi\.documents\.upload\(/.test(fs.readFileSync(path.join(WEB, f), "utf8")));
  assert.deepEqual(writers.sort(), OLDER_STORE);
});

test("a file kept with an invoice is uploaded to, and opened from, the client's documents", () => {
  const src = fs.readFileSync(path.join(WEB, "components/documents/KeptDocuments.tsx"), "utf8");
  assert.match(src, /api\.clientDocuments\.upload\(form/);
  assert.match(src, /api\.clientDocuments\.downloadUrl\(d\.document_id\)/);
});

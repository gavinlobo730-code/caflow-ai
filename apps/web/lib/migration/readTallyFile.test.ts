import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { encodingOf, textOfTallyFile, TallyFileError } from "./readTallyFile.ts";

// POST-A-930. TallyPrime writes UTF-16, which a browser reads as UTF-8 unless it is told otherwise.
// The fixture is the one the server's own reader is held to (apps/api/tests/fixtures/tally).

const FIXTURE = path.join(import.meta.dirname, "..", "..", "..", "api", "tests", "fixtures", "tally", "masters-cut-down.xml");
const bufferOf = (b: Uint8Array): ArrayBuffer => b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) as ArrayBuffer;

test("Tally's own encoding is read as text, with no byte-order mark and no NUL left in it", () => {
  const text = textOfTallyFile(bufferOf(fs.readFileSync(FIXTURE)));
  assert.ok(text.startsWith("<ENVELOPE>"));
  assert.ok(text.includes('<LEDGER NAME="Kaveri Test Stores"'));
  assert.equal(text.includes("\u0000"), false);
  assert.ok(text.includes("&#4; Not Applicable"), "what XML forbids is the server's to take out, and is sent as it is");
});

test("each encoding is told from the first bytes, with a mark or without one", () => {
  const le = Buffer.from("<ENVELOPE>₹", "utf16le");
  const be = Buffer.from(le).swap16();
  assert.equal(encodingOf(le), "utf-16le");
  assert.equal(encodingOf(be), "utf-16be");
  assert.equal(textOfTallyFile(bufferOf(le)), "<ENVELOPE>₹");
  assert.equal(textOfTallyFile(bufferOf(be)), "<ENVELOPE>₹");
  assert.equal(textOfTallyFile(bufferOf(Buffer.concat([Buffer.from([0xfe, 0xff]), be]))), "<ENVELOPE>₹");
  assert.equal(textOfTallyFile(bufferOf(Buffer.from("\ufeff<ENVELOPE>₹"))), "<ENVELOPE>₹");
});

test("a file that is not text is refused in words, never read with its characters replaced", () => {
  assert.throws(() => textOfTallyFile(bufferOf(Buffer.from([0x50, 0x4b, 0x03, 0x04, 0xff, 0xfe, 0x80]))), TallyFileError);
  assert.throws(() => textOfTallyFile(new ArrayBuffer(0)), /empty/);
});

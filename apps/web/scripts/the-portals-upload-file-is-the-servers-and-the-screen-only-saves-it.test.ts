// POST-B-115 — the e-invoice portal's upload file is made by the server from the documents ticked, and saved as it came.
//
// Run with:
//   node --experimental-strip-types --test scripts/the-portals-upload-file-is-the-servers-and-the-screen-only-saves-it.test.ts
//
// THE RULES
//     * a file belongs to one client, so the firm-wide list offers no ticks and no file;
//     * the browser builds no part of the file: it saves the text it was given;
//     * a document left out is named with the server's own reasons, and the sentence that this file has not been proven on the portal is shown;
//     * the offer asks the permission the route asks, and somebody without it is told in words.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.resolve(import.meta.dirname, "..");
const code = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8")
  .replace(/\/\*[\s\S]*?\*\//g, " ").replace(/^\s*\/\/.*$/gm, " ");
const FILE = code("components/gst/IrpUploadFile.tsx") + code("components/gst/PortalFiles.tsx");
const PANEL = code("components/gst/MissingIrnPanel.tsx");

test("the file is offered for one client and never for the whole firm", () => {
  assert.match(PANEL, /\{clientId && documents\.length > 0 && <IrpUploadFile\b/);
  assert.equal((PANEL.match(/type="checkbox"/g) ?? []).length, 2);
  for (const m of PANEL.matchAll(/type="checkbox"/g)) {
    assert.match(PANEL.slice(Math.max(0, m.index - 260), m.index), /\{clientId && \(/, "a tick is drawn on the firm-wide list");
  }
});

test("the browser writes none of the file", () => {
  assert.match(FILE, /triggerDownload\(f\.content, f\.name/);
  assert.doesNotMatch(FILE, /JSON\.stringify|TranDtls|ItemList|_paise|\/ 100/);
});

test("what was left out and what is not proven are the server's words, and are shown", () => {
  assert.match(FILE, /d\.problems\.map\(/);
  assert.match(FILE, /\{made\.not_proven\}/);
});

test("the offer asks the pair the route asks", () => {
  const route = fs.readFileSync(path.join(WEB, "..", "api", "routers", "einvoice.py"), "utf8");
  const pair = /def make_the_portals_upload_file\([\s\S]{0,260}?rbac\("(\w+)", "(\w+)"\)/.exec(route);
  assert.ok(pair, "the route's permission could not be read");
  assert.ok(FILE.includes(`can("${pair[1]}", "${pair[2]}")`));
  assert.match(FILE, /needs permission to compute GST returns/);
});

test("ticking another document takes the old answer away", () => {
  // Kept with the ticks it was asked for and read only beside them. Clearing it in an effect left it up for a paint, and an answer that arrived after the ticks moved stayed.
  for (const source of [code("components/gst/IrpUploadFile.tsx"), code("components/gst/EwayPortalFile.tsx")]) {
    assert.match(source, /const \{ made = null, error = null \} = answer\?\.asked === asked \? answer : \{\};/);
    assert.match(source, /setAnswer\(\{ asked, made: got, error: null \}\)/);
    assert.doesNotMatch(source, /useEffect/);
  }
});

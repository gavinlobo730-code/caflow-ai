// A refusal answered with an error status carries what its detail says beside the sentence, and the two TDS fetch readers hand it to
// the screens as the refusal's `data` (POST-A-033). Run with:
//   node --experimental-strip-types --test scripts/a-refusal-carries-what-its-detail-says-beside-the-sentence.test.ts
//
// WHY
//   The TDS workspace answered its refusals as HTTP 200 with `success: false`, and the one refusal a CA may record over (a statement
//   with no deductees, or whose quarter has not ended, POST-A-402) carried `{ can_record_anyway, incomplete }` as the answer's `data`.
//   The door now answers 409 with `detail: { message, can_record_anyway, incomplete }`. `errorMessage` already says a detail's
//   `message`; `refusalData` is what hands the rest back, so the screens' own question ("Record it anyway") is still asked, and is
//   asked only on the server's marker.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { refusalData } from "../lib/api/refusal.ts";

const WEB = path.join(import.meta.dirname, "..");
const json = (body: unknown, status = 409) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

/** The file with comments blanked, so a sentence in a comment is not read as code. */
function code(rel: string): string {
  return fs.readFileSync(path.join(WEB, rel), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

test("a detail with a message hands back everything beside the message", async () => {
  const marker = { can_record_anyway: true, incomplete: ["it has no deductees recorded"] };
  assert.deepEqual(await refusalData(json({ detail: { message: "This return cannot be recorded as filed because it has no deductees recorded.", ...marker } })), marker);
});

test("a plain sentence, a validation list, a message alone and a body that is not JSON carry nothing beside it", async () => {
  assert.equal(await refusalData(json({ detail: "This return has already been filed." })), null);
  assert.equal(await refusalData(json({ detail: [{ loc: ["body", "status"], msg: "Field required" }] }, 422)), null);
  assert.equal(await refusalData(json({ detail: { message: "Only the message." } })), null);
  assert.equal(await refusalData(new Response("<html>Bad gateway</html>", { status: 502 })), null);
});

test("the response is read from a copy, so the sentence can still be read after it", async () => {
  const res = json({ detail: { message: "The sentence.", can_record_anyway: true, incomplete: [] } });
  await refusalData(res);
  assert.equal((await res.json()).detail.message, "The sentence.");
});

test("both TDS fetch readers hand an error status's marker to the screen as the refusal's data", () => {
  const tab = code("components/tds/TdsWorkspace.tsx");
  const at = tab.indexOf("async function apiFetch(");
  assert.ok(at >= 0, "the client TDS tab no longer has its own apiFetch: move this assertion with it");
  assert.match(tab.slice(at, tab.indexOf("\n}", at)),
    /if \(!res\.ok\) return \{ success: false, data: await refusalData\(res\), error: await errorMessage\(res\) \};/,
    "the client TDS tab's fetch drops what a refusal's detail carries, so the held-back statement is said as an error and never asked about");
  const data = code("lib/data/tds.ts");
  assert.match(data, /return \{ success: false, data: \(await refusalData\(res\)\) as unknown as T, error: await errorMessage\(res\) \};/,
    "the TDS data layer's fetch drops what a refusal's detail carries, so the firm-level returns page never asks the question");
  assert.match(code("lib/api/index.ts"), /import \{ refusalData \} from "@\/lib\/api\/refusal";\nexport \{ refusalData \};/, "lib/api does not offer the one reader");
});

test("the supplier statement says the server's sentence when its read or its download is refused", () => {
  // The statement door refuses with an error status since POST-A-033; the tab read the body without looking at the status, so a
  // refusal reached its fixed "Could not generate the statement." instead of the server's sentence.
  const tab = code("components/purchases/VendorStatementsTab.tsx");
  const generate = tab.slice(tab.indexOf("const generate = useCallback("), tab.indexOf("async function download("));
  assert.match(generate, /if \(!res\.ok\) throw new Error\(await errorMessage\(res\)\);\s*const json = await jsonPlain/,
    "the statement is parsed before the status is looked at, so a refusal shows the tab's own sentence");
  const download = tab.slice(tab.indexOf("async function download("));
  assert.match(download, /if \(!res\.ok\) throw new Error\(await errorMessage\(res\)\);/, "a refused download says a fixed sentence");
});

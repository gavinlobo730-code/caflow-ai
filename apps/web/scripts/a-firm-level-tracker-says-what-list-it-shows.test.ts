// A firm-level tracker says which list it shows and where the rest is (POST-A-208, POST-B-326).
//
// WHAT WAS WRONG
//   The product kept obligations in two stores. `compliance_records` is the obligation store: the Deadlines screen, the hub's Compliance
//   tile, the executive dashboard, the client health score, the risk engine and the assistant read it. The firm-level /gst and
//   /income-tax trackers read `compliance_calendar`, a different table with a different population, so the two screens showed none of
//   the obligations the rest of the product shows. POST-A-208 made each tracker say so. The owner then decided (1-12-2026, POST-B-326)
//   that there is ONE list: the trackers read, add to and mark filed the obligations themselves, so the sentence changed with them.
//
// WHAT THIS HOLDS
//   * each tracker carries one sentence, in the page and not in a tooltip, that says it lists those returns on the deadline list, the
//     same obligations Deadlines shows, that marking one filed here marks it filed there, and links to Deadlines for every other kind;
//   * the sentence no longer speaks of a filing calendar, which is retired;
//   * the link is to the route the app really has.
//
// Run with: node --experimental-strip-types --test scripts/a-firm-level-tracker-says-what-list-it-shows.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { stripComments } from "./stripComments.ts";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel: string) => stripComments(fs.readFileSync(path.join(WEB, rel), "utf8"));

for (const [page, what] of [["app/gst/page.tsx", "GST returns"], ["app/income-tax/page.tsx", "income-tax returns"]] as const) {
  test(`${page} says which list it shows and where the full one is`, () => {
    const src = read(page);
    assert.ok(src.includes('data-testid="tracker-source-note"'), `${page} carries no source note`);
    const note = src.slice(src.indexOf('data-testid="tracker-source-note"'));
    const sentence = note.slice(0, note.indexOf("</p>")).replace(/\s+/g, " ");
    assert.ok(sentence.includes(`This tracker lists the ${what} on the deadline list, the same obligations Deadlines shows, and marking one filed here marks it filed there.`), sentence);
    assert.ok(/<Link href="\/deadlines"[^>]*>Deadlines<\/Link> lists every other kind of obligation as well\./.test(sentence), "the sentence does not point at Deadlines");
    assert.ok(!/filing calendar/i.test(sentence), "the sentence still speaks of the retired filing calendar");
  });
}

test("the route the note points at exists", () => {
  assert.ok(fs.existsSync(path.join(WEB, "app/deadlines/page.tsx")), "app/deadlines/page.tsx is gone");
});

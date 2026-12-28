/**
 * The computation screen names each brought-forward loss by its RECORD, and shows what the server did with the figure (POST-A-073).
 *
 * WHAT WAS WRONG
 *   The screen read `brought_forward_losses` itself and sent the figure it held, `remaining_amount_paise`, with no id. Once a filed return
 *   writes the loss's use back (migration 567), "what is left" is not what a computation for a year may use: a return already filed for
 *   THIS year has used part of it, and a revised return must be offered that part back. The server knows; the browser, holding only the
 *   total, does not.
 *
 * WHAT THIS HOLDS
 *   - every loss goes to /compute with its record's `id`, so the server can read the record;
 *   - the losses sent are those ever recorded (`original_amount_paise > 0`), not those with something left, because a fully used loss may
 *     be one this very year used;
 *   - the server's sentence for a figure it changed (`offered_from_record`) is shown, so a CA is never told a figure the screen did not send
 *     without being told why.
 * The rule itself is the server's: `domain/income_tax/loss_utilisation.py`, held by its own tests.
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { readScreen } from "./screenParts.ts";

const WEB = path.resolve(import.meta.dirname, "..");
const PAGE = path.join(WEB, "app/clients/[id]/tax/computation/page.tsx");

function withoutComments(src: string): string {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/\{\/\*[\s\S]*?\*\/\}/g, "")
    .split("\n")
    .map(line => line.replace(/(^|\s)\/\/.*$/, "$1"))
    .join("\n");
}

const code = withoutComments(readScreen(PAGE));
const WORKING = withoutComments(fs.readFileSync(path.join(WEB, "components/tax/LossSetOffWorking.tsx"), "utf8"));
const block = (() => {
  const at = code.indexOf("brought_forward_losses: bfLosses");
  assert.ok(at >= 0, "the screen no longer sends brought_forward_losses");
  return code.slice(at, code.indexOf("})),", at) + 4);
})();

test("each loss goes to the server with its record's id", () => {
  assert.match(block, /\bid:\s*l\.id\b/, "a loss is sent without the id of its record");
});

test("the client being computed goes with the losses, so the server can refuse another client's record", () => {
  const at = code.indexOf("brought_forward_losses: bfLosses");
  assert.match(code.slice(Math.max(0, at - 200), at), /client_id:\s*clientId/, "the computation does not name its client beside the losses");
});

test("every loss ever recorded is sent, a fully used one included", () => {
  assert.match(block, /\.filter\(l => \(l\.original_amount_paise \?\? 0\) > 0\)/);
  assert.ok(!/remaining_amount_paise \?\? 0\) > 0/.test(block), "the screen filters on what is left, which hides the loss this year used");
});

test("the server's sentence for a figure it changed is shown", () => {
  assert.match(code, /<LossSetOffWorking[^>]*broughtForward=\{result\.brought_forward\}/, "the page no longer draws the working");
  assert.match(WORKING, /offered_from_record\s*\?\?\s*\[\]\)\.map\(/, "the notes the server sends are not rendered");
});

test("this year's own losses are shown with where each one went, and a gain is touched only where the CA says how much", () => {
  // POST-A-074: s.71(2A) keeps a business loss off salary and s.71(2) only lets it reach a gain, so a CA has to see both.
  assert.match(code, /<LossSetOffWorking currentYear=\{result\.current_year\}/);
  assert.match(WORKING, /ln\.against\.map\(/);
  assert.match(code, /losses_against_gains:\s*lossMayMeetAGain/);
  assert.match(WORKING, /NO_GAINS_CHOICE: GainsChoice = \{ stcg: "", ltcg: "", ltcg_other: "" \}/, "nothing may be proposed against a gain");
});

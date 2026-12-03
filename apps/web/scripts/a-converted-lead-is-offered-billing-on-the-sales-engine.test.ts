/**
 * A lead converted to a client is OFFERED billing on the sales engine (POST-B-193). The conversion answers with a billing offer (the
 * client and the signed letter's fee); the convert dialog shows it, links a Partner to My practice > Billing with the two in the
 * address and tells anyone else that a Partner sets it up (My practice is a Partner's); and the billing page opens its new-schedule
 * form prefilled from the address, so the Partner chooses the cadence and the service and saves. Nothing is billed by the conversion.
 *
 * Run with: node --experimental-strip-types --test scripts/a-converted-lead-is-offered-billing-on-the-sales-engine.test.ts
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { stripComments } from "./stripComments.ts";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel: string) => stripComments(readFileSync(join(WEB, rel), "utf8"));

test("the convert dialog shows the server's billing offer and links only a Partner to My practice", () => {
  const src = read("app/pipeline/page.tsx");
  const modal = src.slice(src.indexOf("function ConvertModal"));
  assert.ok(/json\.data\?\.billing_offer/.test(modal), "the dialog does not read the server's billing offer");
  assert.ok(/\{billingOffer\.sentence\}/.test(modal), "the offer is not shown in the server's own words");
  assert.ok(/isPartnerOnlyAllowed\(userRole\)\s*\?/.test(modal), "the link to My practice is not kept to a Partner");
  assert.ok(/href=\{`\/practice\/billing\/\?client=\$\{encodeURIComponent\(done\)\}/.test(modal),
    "the link does not carry the new client to My practice > Billing");
});

test("the billing page opens its new-schedule form from the address, prefilled and not saved", () => {
  const src = read("app/practice/billing/page.tsx");
  const effect = src.slice(src.indexOf('q.get("client")') - 200, src.indexOf("setShowForm(true);") + 20);
  assert.ok(effect.includes("window.location.search"), "the page does not read the address");
  assert.ok(effect.includes("rupeeInputFromPaise(fee)"), "the fee is not turned into the amount box by the one money module");
  assert.ok(!/createSchedule\(/.test(effect), "the page saves a schedule by itself: the Partner must choose and save");
});

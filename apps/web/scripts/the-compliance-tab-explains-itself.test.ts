// app/clients/[id]/compliance/page.tsx — the client Compliance overview's
// sub-tab filter and empty-state messaging.
//
// Run with:
//   node --experimental-strip-types --test scripts/the-compliance-tab-explains-itself.test.ts
//
// THREE THINGS FIXED, all on this one screen:
//
// (1) THE GST SUB-TAB FILTER DROPPED PMT-06 ROWS. `toEntry()` in
//     lib/data/compliance.ts sets `compliance_type: obligation_type ??
//     compliance_type`, so a PMT-06 row's true category ("QRMP challan", a
//     GST obligation) was overwritten by `obligation_type`
//     ("PMT06_CHALLAN") — which carries no "GSTR" substring — so the GST
//     tab's `/GSTR/i` test silently excluded it. Widened to `/GSTR|PMT/i`.
//
// (2) THE MCA SUB-TAB PILL SHOWED FOR EVERY ENTITY TYPE, including a
//     Proprietorship or Partnership, which `lib/entityObligations.ts`
//     already knows can never have an MCA/ROC obligation — the same
//     `offerMcaWorkspace` check the MCA Workspace card on this very page
//     already uses.
//
// (3) INCOME TAX/TDS/MCA SHOWED "No compliance entries" WHATEVER THE REASON,
//     so a client with no fee_engagements row (nothing generates those
//     obligations at all — services/compliance_obligation_service.py's
//     `_ACTIVE_ENGAGEMENT_STATUSES`) looked identical to one with an
//     engagement and genuinely nothing due. The empty state now names the
//     missing engagement where that is the reason. The question is put to the
//     SERVER (GET /api/compliance/engagement-status), which answers from the
//     engagement's scope and not its fees: the fee_engagements table is the
//     practice's economics, and a read of it from the browser is a Partner's.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.join(import.meta.dirname, "..");
const PAGE = "app/clients/[id]/compliance/page.tsx";

function code(rel: string): string {
  return fs.readFileSync(path.join(ROOT, rel), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

test("the GST sub-tab catches PMT-06 and CMP-08 rows as well as GSTR ones", () => {
  const filter = /if \(subTab === "gst"\) return \/([A-Z0-9|]+)\/i\.test\(c\.compliance_type\)/.exec(code(PAGE));
  assert.ok(filter, "the GST filter tests the obligation's type");
  const catches = new RegExp(filter[1], "i");
  for (const type of ["GSTR1", "GSTR3B", "PMT06", "CMP08"]) assert.ok(catches.test(type), `${type} is a GST obligation`);
  assert.ok(!catches.test("TDS_24Q"), "and a TDS one is not");
});

test("the MCA sub-tab pill is gated on the same offerMcaWorkspace check the MCA Workspace card uses", () => {
  const src = code(PAGE);
  assert.match(src, /\.\.\.\(offerMcaWorkspace \? \["mca"\] : \[\]\)/,
    "the pill list must conditionally include mca rather than listing it unconditionally");
  // NEGATIVE CONTROL: the old code always included "mca" in the fixed array.
  assert.doesNotMatch(src, /\["all", "gst", "tds", "income_tax", "mca"\]/,
    "mca must no longer be a fixed, unconditional member of the sub-tab list");
});

test("selecting a sub-tab that has become unavailable falls back to all", () => {
  const src = code(PAGE);
  assert.match(src, /subTab === "mca" && !entity\.loading && !offerMcaWorkspace.*setSubTab\("all"\)/s,
    "a deep link or client switch must not strand the screen on a pill that is no longer offered");
});

test("an empty ITR/TDS/MCA tab explains a missing engagement rather than saying only 'No compliance entries'", () => {
  const src = code(PAGE);
  assert.match(src, /ENGAGEMENT_SCOPED_LABEL/,
    "income_tax/tds/mca must be named as the engagement-scoped sub-tabs — gst is NOT one of them, " +
    "since generate_default_for_client's no-engagement fallback still generates GST obligations off the GSTIN");
  assert.match(src, /hasActiveEngagement === false && ENGAGEMENT_SCOPED_LABEL\[subTab\]/,
    "the engagement-scoped empty state must only show once the read has genuinely resolved to false");
  // NEGATIVE CONTROL: the old code was one unconditional line with no branch.
  assert.doesNotMatch(src,
    /\{filtered\.length === 0 && \(\s*<div className="text-center py-12 text-ps-hint text-sm">No compliance entries<\/div>/,
    "the empty state must no longer be a single unconditional sentence");
});

test("the engagement check is asked of the server, which answers from the engagement's scope and never its fees", () => {
  const src = code(PAGE);
  assert.match(src, /apiFetch\(`\/api\/compliance\/engagement-status\?client_id=/,
    "the tab asks GET /api/compliance/engagement-status; the status vocabulary lives in the backend");
  // NEGATIVE CONTROL: the browser read of the fee table (a Partner's to read) and its own copy of the status set.
  assert.doesNotMatch(src, /\.from\("fee_engagements"\)/,
    "a browser read of fee_engagements returns nothing to a role that may not read fees, and an empty answer " +
    "here is printed to the CA as 'No active service engagement is recorded'");
  assert.doesNotMatch(src, /ACTIVE_ENGAGEMENT_STATUSES/,
    "the set of statuses that count is the backend's (compliance_obligation_service._ACTIVE_ENGAGEMENT_STATUSES)");
});

// WHAT A PAGE LOADS FIRST HAS A CEILING (POST-A-133). Run after `pnpm build`:   node scripts/first-load.mjs
//
// A page's first load is the JavaScript a browser fetches before the page can be used, whichever tab of it a person came for. The client Sales screen's stood at
// 378 KB (gzip) and Reports' at 380 on 28-12-2026, because every tab, panel and drawer was part of the page; each now loads when it is opened. This reads the
// build's own list of the files each page asks for, adds up their gzip size, and fails where a page passes its ceiling, so that code comes back only on purpose.
//
// A page over the common ceiling is on the list with a ceiling of its own, about 2% over what it weighed when it was written down. Lower one when its page gets
// lighter; raise one only with the reason in the same commit. It weighs what the build made, so a build made with other settings may differ by a few KB.
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
import { fileURLToPath } from "node:url";

const NEXT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", ".next");
const COMMON = 300; // KiB, gzip
const OWN = {
  "/clients/[id]/sales/invoices/[invoiceId]/edit": 340, // the invoice editor, every box of which is on the screen at once
  "/clients/[id]/purchases/bills/[billId]/edit": 338, // the bill editor, the same
  "/clients/[id]/purchases/debit-notes/[dnId]/edit": 318,
  "/clients/[id]/purchases/credit-notes/[pcnId]/edit": 318,
  "/clients/[id]/sales/credit-notes/[cnId]/edit": 314,
  "/clients/[id]/sales/debit-notes/[sdnId]/edit": 314,
  "/clients/[id]/payroll": 318, // the employee form, drawn on the tab the screen opens on
  "/clients/[id]/purchases": 312,
  "/clients/[id]/bank": 312, // the Entries tab, which the screen opens on
};

const pages = JSON.parse(fs.readFileSync(path.join(NEXT, "app-build-manifest.json"), "utf8")).pages;
const sizes = new Map();
const size = (file) => sizes.get(file) ?? (sizes.set(file, zlib.gzipSync(fs.readFileSync(path.join(NEXT, file))).length), sizes.get(file));
const weights = Object.entries(pages).filter(([page]) => page.endsWith("/page"))
  .map(([page, files]) => [page.replace(/\/page$/, "") || "/", Math.round(files.filter((f) => f.endsWith(".js")).reduce((n, f) => n + size(f), 0) / 1024)])
  .sort((a, b) => b[1] - a[1]);
if (weights.length < 100) throw new Error(`only ${weights.length} pages were found: the build's list could not be read`);

const over = weights.filter(([page, kb]) => kb > (OWN[page] ?? COMMON));
const stale = Object.keys(OWN).filter((page) => !weights.some(([p, kb]) => p === page && kb > COMMON));
console.log(`first load: ${weights.length} pages, the heaviest ${weights.slice(0, 5).map(([p, kb]) => `${p} ${kb} KB`).join(", ")}`);
for (const [page, kb] of over) console.error(`${page} loads ${kb} KB before it can be used, over its ceiling of ${OWN[page] ?? COMMON} KB: load what a person opens later when they open it (next/dynamic)`);
for (const page of stale) console.error(`${page} is under the common ceiling of ${COMMON} KB: take its own ceiling off the list`);
if (over.length || stale.length) process.exitCode = 1;
if (process.argv.includes("--list")) for (const [p, kb] of weights.slice(0, 40)) console.log(String(kb).padStart(5), p);

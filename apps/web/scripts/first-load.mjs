// WHAT A PAGE LOADS FIRST HAS A CEILING (POST-A-133). Run after `pnpm build`:   node scripts/first-load.mjs
//
// A page's first load is the JavaScript a browser fetches before the page can be used, whichever tab of it a person came for. The client Sales screen's stood
// about 85 KB higher on 28-12-2026, and Reports' about 90, because every tab, panel and drawer was part of the page; each now loads when it is opened. This reads
// the exported page itself for the script files it names, adds up their gzip size, and fails where a page passes its ceiling, so that code comes back only on
// purpose.
//
// READ FROM THE EXPORTED PAGE since Next 16 (31-12-2026, POST-A-213): its bundler no longer writes the list of files per page this used to read. The page names
// more than that list did (the shell, the providers and the router's own code, about 100 KB on every page), so every figure and ceiling rose by that much with no
// page getting heavier: on the day of the move the same pages weighed 411 KB (purchases) and 418 KB (payroll) under Next 15 by this measure, and 405 and 416 here.
//
// A page over the common ceiling is on the list with a ceiling of its own, about 2% over what it weighed when it was written down. Lower one when its page gets
// lighter; raise one only with the reason in the same commit. It weighs what the build made, so a build made with other settings may differ by a few KB.
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
import { fileURLToPath } from "node:url";
import { walkPages } from "./walk-pages.mjs";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const OUT = path.join(WEB, "out");
const COMMON = 395; // KiB, gzip
const OWN = {
  "/clients/[id]/payroll": 424, // the Inputs tab, which the screen opens on, with the month's questions and the salary structures
  "/clients/[id]/tax/computation": 415, // every box of the computation is on the screen at once
  "/clients/[id]/bank": 413, // the Entries tab, which the screen opens on
  "/clients/[id]/purchases": 413,
  "/clients/[id]/sales/invoices/[invoiceId]/edit": 411, // the invoice editor, every box of which is on the screen at once
  "/clients/[id]/purchases/bills/[billId]/edit": 408, // the bill editor, the same
};

const sizes = new Map();
const size = (file) => sizes.get(file) ?? (sizes.set(file, zlib.gzipSync(fs.readFileSync(path.join(OUT, "_next", file))).length), sizes.get(file));

/** The script files an exported page names, in its tags and in the data it starts from, less the one only a browser with no modules fetches. */
export function scriptsOf(html) {
  const old = new Set();
  for (const tag of html.match(/<script\b[^>]*>/gi) ?? []) {
    if (/\bnoModule\b/i.test(tag)) for (const m of tag.matchAll(/static\/chunks\/[^"'\\\s?)]+\.js/g)) old.add(m[0]);
  }
  return [...new Set([...html.matchAll(/static\/chunks\/[^"'\\\s?)]+?\.js/g)].map((m) => m[0]))].filter((f) => !old.has(f)).map(decodeURIComponent);
}

function weigh() {
  const weights = [];
  for (const shape of walkPages(path.join(WEB, "app"))) {
    const file = path.join(OUT, ...shape.map((s) => (s.startsWith(":") ? "_placeholder" : s)), "index.html");
    if (!fs.existsSync(file)) continue;
    const page = "/" + shape.map((s) => (s.startsWith(":") ? `[${s.slice(1)}]` : s)).join("/");
    weights.push([page, Math.round(scriptsOf(fs.readFileSync(file, "utf8")).reduce((n, f) => n + size(f), 0) / 1024)]);
  }
  return weights.sort((a, b) => b[1] - a[1]);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const weights = weigh();
  if (weights.length < 100 || weights.some(([, kb]) => kb < 100)) throw new Error(`${weights.length} pages were weighed, the lightest at ${weights.at(-1)?.[1]} KB: the exported pages could not be read`);
  const over = weights.filter(([page, kb]) => kb > (OWN[page] ?? COMMON));
  const stale = Object.keys(OWN).filter((page) => !weights.some(([p, kb]) => p === page && kb > COMMON));
  console.log(`first load: ${weights.length} pages, the heaviest ${weights.slice(0, 5).map(([p, kb]) => `${p} ${kb} KB`).join(", ")}`);
  for (const [page, kb] of over) console.error(`${page} loads ${kb} KB before it can be used, over its ceiling of ${OWN[page] ?? COMMON} KB: load what a person opens later when they open it (next/dynamic)`);
  for (const page of stale) console.error(`${page} is under the common ceiling of ${COMMON} KB: take its own ceiling off the list`);
  if (over.length || stale.length) process.exitCode = 1;
  if (process.argv.includes("--list")) for (const [p, kb] of weights.slice(0, 40)) console.log(String(kb).padStart(5), p);
}

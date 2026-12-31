#!/usr/bin/env node
/**
 * Asks the LIVE product site whether every page under a dynamic segment is answered with its own pre-built file, by the
 * code that picks it (ops-25; restated for the Pages Functions by POST-A-652, 19-12-2026).
 *
 * WHY THIS EXISTS
 *   apps/web is a static export, so `/clients/<any id>/<section>/` exists only as ONE pre-built page,
 *   `/clients/_placeholder/<section>/`, and something on the server has to answer every real id with it. Until
 *   19-12-2026 that was public/_redirects, and Cloudflare dropped what was past its 100-dynamic-rule cap WITHOUT A WORD:
 *   on 30-09-2026 it dropped thirty rules and every reload or shared link into a client page answered 404 for as long as
 *   nobody reloaded one, because in-app navigation never asks the server. Since 6-12-2026 three Pages Functions pick the
 *   page in code (functions/<section>/[[path]].js, the rule in lib/edge/sectionPages.ts), and the redirect file was
 *   deleted once they had answered every address live. The failure this check exists for is the same one: a page that
 *   works when clicked to and is a 404, or the wrong page, when reloaded. Every other check in the repository is static.
 *   This asks the site.
 *
 * WHAT IT REQUESTS
 *   Every page of the app/ tree in the sections that hold a page under a dynamic segment (`clients`, `health` and
 *   `relationships` today, read from the tree, never listed here):
 *     - a page under a dynamic segment, with every `:name` filled in with SAMPLE_VALUE, in the four shapes the export is
 *       asked for: `/a/b`, `/a/b/`, `/a/b.txt` and `/a/b/index.txt` (the last two are the page data a click fetches),
 *       and the two parts of that data fetched ahead of a click (`__next._tree.txt` and the page's own segment);
 *     - a page with no dynamic segment in the same sections (`/health/critical`, the clients list) in `/a/b/` and
 *       `/a/b/index.txt`, because a rule that took a real page for an id would serve the wrong screen with a 200.
 *   The file each address should get is worked out HERE from the page's own shape (every dynamic segment becomes
 *   `_placeholder`), and not by asking lib/edge/sectionPages.ts, so the check is not the code grading itself.
 *
 * WHAT COUNTS AS A FAILURE
 *   Not just a 404. The page is answered IN PLACE, so:
 *     - any redirect (3xx) fails: a bounce puts `_placeholder` in the address bar and the app reads it as the id;
 *     - any status but 200 fails;
 *     - a 200 of the wrong kind fails (page data answered with HTML is the app's own page, not the one asked for);
 *     - a 200 whose body differs from the target file asked for directly fails (the wrong page with a 200);
 *     - a 200 without the Functions' `x-page-file` header, or one naming another file, fails. That is how this check
 *       sees an answer the Functions did not give: Cloudflare serves the static files unchanged when a Function cannot
 *       run (the project fails open, for instance past the free daily allowance), and with the redirect file gone such
 *       an address is a 404 or another file.
 *   A failure is retried (three attempts by default) before it is reported, so a deploy propagating or a passing 5xx
 *   pages nobody; a page that is broken stays broken.
 *
 * THE CONTROL
 *   A path that is no page must answer 404. If it answers 200 the probe cannot tell a miss from a hit (a site that became
 *   a catch-all, a challenge page in front of the runner) and every green above it means nothing, so that fails too.
 *
 * It is read-only: GET requests, nothing written, nothing submitted anywhere.
 *
 * Usage:
 *   node scripts/check-live-redirects.mjs                     # production
 *   node scripts/check-live-redirects.mjs --base-url https://caflow-ai.pages.dev
 *   node scripts/check-live-redirects.mjs --list              # the probes, no requests
 *   LIVE_BASE_URL=... node scripts/check-live-redirects.mjs
 */
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath, pathToFileURL } from "node:url";
import { walkPages } from "./walk-pages.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const APP_DIR = path.join(__dirname, "..", "app");

/** The product's own hostname — NOT practicesync.pages.dev, which is the marketing site. */
export const PRODUCTION_URL = "https://caflow-ai.pages.dev";

/** What a `:name` is filled in with. Any single segment that is not a page's own name works. */
export const SAMPLE_VALUE = "probe";

/** A path that is no page. It must 404. */
export const CONTROL_PATH = "/__live-redirects-control__/";

/** The header the Functions put on every answer they choose a file for (lib/edge/serveSectionPage.ts, PAGE_FILE_HEADER). */
export const PAGE_FILE_HEADER = "x-page-file";

/**
 * @typedef {string[]} Shape
 * @typedef {{kind: "dynamic"|"page", page: string, url: string, target: string}} Probe
 * @typedef {Probe & {problem: string}} Failure
 * @typedef {{status?: number, location?: string|null, type?: string|null, pageFile?: string|null, digest?: string, error?: string}} Answer
 */

const isDynamic = (segment) => segment.startsWith(":");

/** The first segment of every section that holds a page under a dynamic segment: the addresses the Functions serve. */
export function sectionsOf(shapes) {
  const found = new Set();
  for (const shape of shapes) {
    if (shape.length > 0 && !isDynamic(shape[0]) && shape.some(isDynamic)) found.add(shape[0]);
  }
  return [...found].sort();
}

/**
 * The parts of a page's data the browser fetches ahead of a click (Next 16): the page's tree, and the page's own segment. A dynamic
 * segment is written with its NAME, so the file asked for under a real client is the one built under `_placeholder`.
 */
export function pageDataParts(shape) {
  const named = shape.map((s) => (isDynamic(s) ? "$d$" + s.slice(1) : s)).join(".");
  return ["__next._tree.txt", `__next.${named}.__PAGE__.txt`];
}

/**
 * Every address to ask, with the file it should get.
 *
 * @param {Shape[]} shapes
 * @returns {{sections: string[], probes: Probe[]}}
 */
export function deriveProbes(shapes) {
  const sections = sectionsOf(shapes);
  /** @type {Probe[]} */
  const probes = [];
  const seen = new Set();
  const add = (probe) => {
    if (seen.has(probe.url)) return;
    seen.add(probe.url);
    probes.push(probe);
  };
  const ordered = [...shapes].sort((a, b) => a.join("/").localeCompare(b.join("/")));
  for (const shape of ordered) {
    if (shape.length === 0 || !sections.includes(shape[0])) continue;
    const page = "/" + shape.join("/");
    const dir = "/" + shape.map((s) => (isDynamic(s) ? "_placeholder" : s)).join("/") + "/";
    if (shape.some(isDynamic)) {
      const base = "/" + shape.map((s) => (isDynamic(s) ? SAMPLE_VALUE : s)).join("/");
      add({ kind: "dynamic", page, url: base, target: dir });
      add({ kind: "dynamic", page, url: `${base}/`, target: dir });
      add({ kind: "dynamic", page, url: `${base}.txt`, target: `${dir}index.txt` });
      add({ kind: "dynamic", page, url: `${base}/index.txt`, target: `${dir}index.txt` });
      for (const part of pageDataParts(shape)) add({ kind: "dynamic", page, url: `${base}/${part}`, target: `${dir}${part}` });
    } else {
      add({ kind: "page", page, url: dir, target: dir });
      add({ kind: "page", page, url: `${dir}index.txt`, target: `${dir}index.txt` });
      for (const part of pageDataParts(shape)) add({ kind: "page", page, url: `${dir}${part}`, target: `${dir}${part}` });
    }
  }
  return { sections, probes };
}

// ── asking the site ─────────────────────────────────────────────────────────────

/**
 * @param {string} base
 * @param {string} pathname
 * @param {{fetchImpl: typeof fetch, timeoutMs: number}} options
 * @returns {Promise<Answer>}
 */
async function get(base, pathname, { fetchImpl, timeoutMs }) {
  try {
    const res = await fetchImpl(base + pathname, {
      redirect: "manual",
      signal: AbortSignal.timeout(timeoutMs),
      headers: { "user-agent": "practicesync-live-redirects/2", "cache-control": "no-cache" },
    });
    const body = Buffer.from(await res.arrayBuffer());
    return {
      status: res.status,
      location: res.headers.get("location"),
      type: res.headers.get("content-type"),
      pageFile: res.headers.get(PAGE_FILE_HEADER),
      digest: crypto.createHash("sha256").update(body).digest("hex").slice(0, 16),
    };
  } catch (err) {
    return { error: err instanceof Error ? err.message : String(err) };
  }
}

/** What kind of body a target should be: page data is text, a page is HTML. */
export const expectedType = (target) => (target.endsWith(".txt") ? "text/plain" : "text/html");

/**
 * A sentence for what is wrong with this probe's answer, or null when nothing is.
 *
 * @param {Probe} probe
 * @param {Answer} answer
 * @param {Answer|null} targetAnswer the target file asked for directly; null when the probe IS the target
 * @returns {string|null}
 */
export function judge(probe, answer, targetAnswer) {
  if (answer.error) return `the request failed: ${answer.error}`;
  if (answer.status >= 300 && answer.status < 400) {
    return `answered a ${answer.status} redirect to ${answer.location ?? "?"} — the page is answered in place, and a bounce puts the placeholder in the address bar`;
  }
  if (answer.status !== 200) return `answered HTTP ${answer.status}`;
  const want = expectedType(probe.target);
  if (!String(answer.type ?? "").toLowerCase().startsWith(want)) {
    return `answered 200 but as ${answer.type ?? "no content type"}, where ${probe.target} is ${want} — the wrong file was served`;
  }
  if (answer.pageFile !== probe.target) {
    return answer.pageFile
      ? `answered 200, but the Functions chose ${answer.pageFile} and not ${probe.target}`
      : `answered 200 without the ${PAGE_FILE_HEADER} header — the Pages Functions did not answer it, and nothing else serves this address`;
  }
  if (probe.url === probe.target || !targetAnswer) return null;
  if (targetAnswer.error || targetAnswer.status !== 200) {
    return `answered 200, but the page it should serve (${probe.target}) itself answers ${targetAnswer.error ?? `HTTP ${targetAnswer.status}`}`;
  }
  if (answer.digest !== targetAnswer.digest) {
    return `answered 200 with a DIFFERENT page from ${probe.target} — the wrong file was served`;
  }
  return null;
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Request every probe, retry what fails, and ask the control.
 *
 * @param {{base: string, probes: Probe[], fetchImpl?: typeof fetch, attempts?: number, retryDelayMs?: number, concurrency?: number, timeoutMs?: number}} options
 * @returns {Promise<{failures: Failure[], checked: number, retried: number, control: {ok: boolean, reason: string|null}}>}
 */
export async function run({
  base,
  probes,
  fetchImpl = fetch,
  attempts = 3,
  retryDelayMs = 15000,
  concurrency = 8,
  timeoutMs = 20000,
}) {
  const cfg = { fetchImpl, timeoutMs };
  /** @type {Map<string, Answer>} only SUCCESSFUL answers are kept: a retry must re-ask a failure */
  const targets = new Map();
  /** @param {string} p */
  const targetAnswer = async (p) => {
    const kept = targets.get(p);
    if (kept) return kept;
    const a = await get(base, p, cfg);
    if (!a.error && a.status === 200) targets.set(p, a);
    return a;
  };

  let retried = 0;
  /** @type {Failure[]} */
  const failures = [];
  const queue = [...probes];
  const worker = async () => {
    for (let probe = queue.shift(); probe; probe = queue.shift()) {
      let problem = null;
      for (let attempt = 1; attempt <= attempts; attempt++) {
        const [answer, tAnswer] = await Promise.all([
          get(base, probe.url, cfg),
          probe.url === probe.target ? Promise.resolve(null) : targetAnswer(probe.target),
        ]);
        problem = judge(probe, answer, tAnswer);
        if (!problem) break;
        if (attempt < attempts) {
          retried += 1;
          await sleep(retryDelayMs);
        }
      }
      if (problem) failures.push({ ...probe, problem });
    }
  };
  await Promise.all(Array.from({ length: Math.max(1, concurrency) }, worker));

  const c = await get(base, CONTROL_PATH, cfg);
  const control = c.error
    ? { ok: false, reason: `the control request failed: ${c.error}` }
    : c.status === 404
      ? { ok: true, reason: null }
      : {
          ok: false,
          reason:
            `the control path ${CONTROL_PATH} is no page and must answer 404, but answered HTTP ${c.status}. ` +
            "Either the site answers everything, or something (a challenge page, a proxy) is in front of this runner: " +
            "in both cases a green above this line proves nothing.",
        };
  failures.sort((a, b) => a.url.localeCompare(b.url));
  return { failures, checked: probes.length, retried, control };
}

// ── the command line ────────────────────────────────────────────────────────────

function parseArgs(argv, env) {
  const args = {
    base: env.LIVE_BASE_URL || PRODUCTION_URL,
    attempts: 3,
    retryDelayMs: 15000,
    concurrency: 8,
    timeoutMs: 20000,
    list: false,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const next = () => argv[++i];
    if (a === "--base-url") args.base = next();
    else if (a === "--attempts") args.attempts = Number(next());
    else if (a === "--retry-delay-ms") args.retryDelayMs = Number(next());
    else if (a === "--concurrency") args.concurrency = Number(next());
    else if (a === "--timeout-ms") args.timeoutMs = Number(next());
    else if (a === "--list") args.list = true;
    else throw new Error(`unknown argument ${a}`);
  }
  args.base = args.base.replace(/\/+$/, "");
  return args;
}

async function main() {
  const args = parseArgs(process.argv.slice(2), process.env);
  const shapes = walkPages(APP_DIR);
  const { sections, probes } = deriveProbes(shapes);
  const pages = new Set(probes.map((p) => p.page)).size;

  console.log(`live pages: ${args.base}`);
  console.log(`  sections served by the Pages Functions: ${sections.join(", ")} · ${pages} pages · ${probes.length} URLs to ask`);

  if (args.list) {
    for (const p of probes) console.log(`${p.kind.padEnd(8)} ${p.url}  ->  ${p.target}   [${p.page}]`);
    return;
  }
  if (probes.length === 0) {
    console.error("::error::no probes were derived — the page tree is empty or unreadable, and a check that asks nothing passes everything.");
    process.exitCode = 1;
    return;
  }

  const result = await run({ base: args.base, probes, ...args });
  const github = process.env.GITHUB_ACTIONS === "true";
  for (const f of result.failures) {
    const line = `${f.url} (page ${f.page}) ${f.problem}`;
    console.log(github ? `::error title=Live page broken::${line}` : `FAIL ${line}`);
  }
  if (!result.control.ok) {
    console.log(github ? `::error title=Live page control::${result.control.reason}` : `FAIL control: ${result.control.reason}`);
  }
  const passed = result.checked - result.failures.length;
  console.log(
    `${passed}/${result.checked} URLs answered correctly · ${result.retried} retried · control ${result.control.ok ? "404 as required" : "FAILED"}`,
  );

  if (process.env.GITHUB_STEP_SUMMARY) {
    const rows = result.failures.slice(0, 50).map((f) => `| \`${f.url}\` | \`${f.page}\` | ${f.problem.replace(/\|/g, "\\|")} |`);
    fs.appendFileSync(
      process.env.GITHUB_STEP_SUMMARY,
      [
        `### Live pages — ${args.base}`,
        `${passed}/${result.checked} URLs correct · ${result.retried} retried · control ${result.control.ok ? "ok" : "FAILED"}`,
        ...(rows.length ? ["", "| URL | page | problem |", "|---|---|---|", ...rows] : []),
        "",
      ].join("\n"),
    );
  }
  if (result.failures.length > 0 || !result.control.ok) process.exitCode = 1;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  main().catch((err) => {
    console.error(err);
    process.exitCode = 1;
  });
}

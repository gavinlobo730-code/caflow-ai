/**
 * Answers a request in a section that holds client pages (`/clients/…`, `/health/…`, `/relationships/…`) with the right
 * pre-built file, and with the site's security headers (POST-B-055, decision D26).
 *
 * WHERE IT RUNS. Cloudflare Pages runs it for those three sections only (functions/<section>/[[path]].js); every other
 * address is a static file served without it, free and uncounted. A Worker could run it unchanged: it takes the static files
 * as a fetcher (`env.ASSETS`) and the header rules as data.
 *
 * WHY IT SETS THE HEADERS ITSELF. Cloudflare says plainly that the rules in `_headers` are not applied to a response produced by
 * a Function (developers.cloudflare.com/pages/configuration/headers, read 6-12-2026), and a client page is exactly such a
 * response now. So the same rules scripts/security-headers.mjs writes into `_headers` are published by the same build as
 * EDGE_RULES_PATH, read here once per running copy, and applied, matched against the address the browser asked for, as Cloudflare
 * would have. They are READ, not imported: Cloudflare compiles the Functions before the build writes anything, and the first
 * version, which imported a generated module, failed its preview build with "Could not resolve" (6-12-2026).
 *
 * IF THE RULES CANNOT BE READ (a build that did not publish them), the page is still served, with BASELINE_HEADERS: the five
 * headers whose values never change from build to build. Only the content security policy, which names the build's own API
 * and database origins and is report-only today, is then missing. A broken page would be the worse failure.
 *
 * WHAT IT CHANGES. Only which file answers (lib/edge/sectionPages.ts) and the headers. The status, the body and every other
 * header are the static file's own. A request that is not a page read (a POST, an address no page's shape matches) is handed to
 * the static files untouched, headers still applied.
 *
 * IT SAYS WHICH FILE ANSWERED, in PAGE_FILE_HEADER, on every page it picked. Its answers were meant to be identical to the
 * redirect file's, so without it nothing outside could tell this code answered rather than the old file (the preview of
 * 6-12-2026 could not). The file is gone since 19-12-2026 (POST-A-652), and the header is now how the live check
 * (scripts/check-live-redirects.mjs) tells an answer from this code from the static files served unchanged, which is what
 * the site gives when a Function cannot run. The value is the pre-built file's own path, which is public.
 */
import { pageFor, type PageShape } from "./sectionPages.ts";

export interface AssetFetcher {
  fetch(request: Request): Promise<Response>;
}

export interface HeaderRule {
  pattern: string;
  headers: ReadonlyArray<readonly [string, string]>;
}

/** Whether a `_headers` path pattern matches a request path: `*` is any run of characters, the rest is literal. The same rule as
 *  scripts/security-headers.mjs's `patternMatches`, which the test holds this to. */
export function headerPatternMatches(pattern: string, requestPath: string): boolean {
  const escaped = pattern.replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*");
  return new RegExp(`^${escaped}$`).test(requestPath);
}

/** The headers the rules give `requestPath`; a header named by more than one matching rule is joined with a comma. */
export function headersForPath(rules: readonly HeaderRule[], requestPath: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const rule of rules) {
    if (!headerPatternMatches(rule.pattern, requestPath)) continue;
    for (const [name, value] of rule.headers) {
      const key = name.toLowerCase();
      out[key] = out[key] ? `${out[key]}, ${value}` : value;
    }
  }
  return out;
}

const READS = new Set(["GET", "HEAD"]);

/** Names the pre-built file this code chose for the address. */
export const PAGE_FILE_HEADER = "x-page-file";

/** Where the build publishes the rules (scripts/security-headers.mjs's EDGE_RULES_PATH; the test holds the two equal). */
export const EDGE_RULES_PATH = "/__edge/security-headers.json";

/** The headers whose values are fixed in scripts/security-headers.mjs and do not depend on the build (the test holds them to it). */
export const BASELINE_HEADERS: readonly HeaderRule[] = [
  {
    // Every path: a slash then a star, the pattern _headers uses. Written with an escape for the star so this string does not open
    // a block comment for the guards that strip comments by pattern (scripts/no-comment-or-string-hides-code-from-a-guard...).
    pattern: "/\u002A",
    headers: [
      ["X-Content-Type-Options", "nosniff"],
      ["X-Frame-Options", "DENY"],
      ["Referrer-Policy", "strict-origin-when-cross-origin"],
      ["Permissions-Policy", "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), payment=(), usb=()"],
      ["Strict-Transport-Security", "max-age=2592000"],
    ],
  },
];

let cachedRules: readonly HeaderRule[] | null = null;

/** The published rules, read once per running copy; BASELINE_HEADERS (not cached) when they cannot be read, so the next request tries again. */
export async function headerRulesFrom(assets: AssetFetcher, base: string): Promise<readonly HeaderRule[]> {
  if (cachedRules) return cachedRules;
  try {
    const res = await assets.fetch(new Request(new URL(EDGE_RULES_PATH, base).toString()));
    if (res.ok) {
      const body = (await res.json()) as { rules?: unknown };
      if (Array.isArray(body.rules) && body.rules.length > 0) {
        cachedRules = body.rules as HeaderRule[];
        return cachedRules;
      }
    }
  } catch {
    // fall through to the baseline
  }
  console.error(`serveSectionPage: ${EDGE_RULES_PATH} could not be read; serving with the baseline security headers only`);
  return BASELINE_HEADERS;
}

/** For tests: forget the rules read so far. */
export function forgetHeaderRules(): void {
  cachedRules = null;
}

export async function serveSectionPage(
  request: Request,
  assets: AssetFetcher,
  shapes: readonly PageShape[],
  givenRules?: readonly HeaderRule[],
): Promise<Response> {
  const url = new URL(request.url);
  const headerRules = givenRules ?? (await headerRulesFrom(assets, url.toString()));
  const file = READS.has(request.method) ? pageFor(url.pathname, shapes) : null;
  let answer: Response;
  if (file === null || file === url.pathname) {
    answer = await assets.fetch(request);
  } else {
    const target = new URL(url.toString());
    target.pathname = file;
    answer = await assets.fetch(new Request(target.toString(), request));
  }
  const headers = headersForPath(headerRules, url.pathname);
  if (file !== null) headers[PAGE_FILE_HEADER] = file;
  if (Object.keys(headers).length === 0) return answer;
  const response = new Response(answer.body, answer);
  for (const [name, value] of Object.entries(headers)) response.headers.set(name, value);
  return response;
}

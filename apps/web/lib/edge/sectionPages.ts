/**
 * Which pre-built page answers an address, worked out in code (POST-B-055, decision D26).
 *
 * WHY THIS EXISTS. The product is a static export: a page under a dynamic segment (`/clients/[id]/accounting`) is built ONCE,
 * at `/clients/_placeholder/accounting/`, and the browser reads the real id from the address. Something on the server has to
 * answer `/clients/<any id>/accounting` with that one file. Until 6-12-2026 that was `public/_redirects`, and Cloudflare kept
 * only the first 100 dynamic rules of that file and dropped the rest WITHOUT A WARNING (on 30-09-2026 it 404'd every reload
 * into a client page). The file sat at 99 of 100, so one more page under a client was the next outage, and decision D10
 * forbade adding one. Once this code had answered every address live, the file and its generator were deleted and D10
 * ended (POST-A-652, 19-12-2026).
 *
 * Doing the same thing in code has no cap. This module is the rule, pure and with no platform in it, so the same code can run
 * as a Cloudflare Pages Function or a Worker and be tested here against every page of the tree (lib/edge/sectionPages.test.ts),
 * while scripts/check-live-redirects.mjs asks the live site for the same addresses.
 *
 * THE RULE. An address is one of five shapes the export answers (`trailingSlash: true` plus Next's page-data files):
 *     /a/b       /a/b/       (the page)       /a/b.txt       /a/b/index.txt       (its page data)
 *     /a/b/__next.<part>.txt                  (one part of its page data, which Next 16 fetches ahead of a click: `_tree`, and
 *                                              one file per segment, named with the segment's NAME, never the id in the address)
 * Its segments are matched against every page's shape (lib/workspace/knownRoutes.generated.ts, written from the app/ tree on
 * every build). Where more than one shape matches, the one with the FEWEST dynamic segments wins, so a real page such as
 * `/health/critical` is never taken for a client called "critical" (the retired redirect file needed literal "shadow" rules
 * listed first for the same reason). The answer is the matched shape with each dynamic segment replaced by `_placeholder`, as a
 * directory (`/a/b/`) or the page-data file asked for (`/a/b/index.txt`, `/a/b/__next._tree.txt`). An address no page's shape matches is not rewritten at all and is
 * passed to the static files unchanged, which answer it or give the 404 page, as before.
 */

export type PageShape = readonly string[];

const PLACEHOLDER = "_placeholder";
const PAYLOAD_FILE = "index.txt";
/** One part of a page's data, the last segment of an address: `__next._tree.txt`, or the page's own segment. */
const isPayloadPart = (file: string): boolean => file.startsWith("__next.") && file.endsWith(".txt") && file.length > 11;

const isDynamic = (segment: string): boolean => segment.startsWith(":");

/** The first segments of every section that holds a page under a dynamic segment: the only addresses that need a rewrite. */
export function sectionsWithDynamicPages(shapes: readonly PageShape[]): string[] {
  const found = new Set<string>();
  for (const shape of shapes) {
    if (shape.length > 0 && !isDynamic(shape[0]) && shape.some(isDynamic)) found.add(shape[0]);
  }
  return [...found].sort();
}

/** An address read as a page: its segments, and the page-data file asked for (null for the page itself). Null for an address
 *  that is not one of the five shapes (an empty segment in the middle, a file of another kind). */
export function readAddress(pathname: string): { segments: string[]; payload: string | null } | null {
  let base = pathname;
  let payload: string | null = null;
  const last = base.slice(base.lastIndexOf("/") + 1);
  if (last === PAYLOAD_FILE || isPayloadPart(last)) {
    base = base.slice(0, -(last.length + 1));
    payload = last;
  } else if (base.endsWith(".txt")) {
    base = base.slice(0, -4);
    payload = PAYLOAD_FILE;
  } else if (base.endsWith("/")) {
    base = base.slice(0, -1);
  }
  if (!base.startsWith("/")) return null;
  const segments = base === "" ? [] : base.slice(1).split("/");
  if (segments.some((s) => s === "" || s === "." || s === "..")) return null;
  // A file with an extension (an image, a script) is never a page: only the page-data `.txt` shapes above are.
  if (!payload && segments.length > 0 && /\.[A-Za-z0-9]+$/.test(segments[segments.length - 1])) return null;
  return { segments, payload };
}

/** The page shape these segments are, preferring the one with the fewest dynamic segments; null when none matches. */
export function matchShape(segments: readonly string[], shapes: readonly PageShape[]): PageShape | null {
  let best: PageShape | null = null;
  let bestDynamic = Infinity;
  for (const shape of shapes) {
    if (shape.length !== segments.length) continue;
    let dynamic = 0;
    let fits = true;
    for (let i = 0; i < shape.length; i++) {
      if (isDynamic(shape[i])) dynamic++;
      else if (shape[i] !== segments[i]) {
        fits = false;
        break;
      }
    }
    if (fits && dynamic < bestDynamic) {
      best = shape;
      bestDynamic = dynamic;
    }
  }
  return best;
}

/** The file that answers `pathname`, or null when no page's shape matches it (it is then passed on unchanged). */
export function pageFor(pathname: string, shapes: readonly PageShape[]): string | null {
  const address = readAddress(pathname);
  if (!address) return null;
  const shape = matchShape(address.segments, shapes);
  if (!shape) return null;
  const dir = shape.length === 0 ? "/" : `/${shape.map((s) => (isDynamic(s) ? PLACEHOLDER : s)).join("/")}/`;
  return address.payload ? `${dir}${address.payload}` : dir;
}

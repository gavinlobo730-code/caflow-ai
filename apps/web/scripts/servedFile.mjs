/**
 * Which built file answers an address, for the two scripts that serve `out/` to a browser: the nightly walk and the drive.
 *
 * A static export has one page per route SHAPE (`/clients/_placeholder/…`), and in production the Pages Functions answer a real id with that page
 * (functions/<section>/[[path]].js). This applies THE FUNCTIONS' OWN RULE (lib/edge/sectionPages.ts) to the same sections and no others, to the page AND to
 * its `index.txt` page data. The walk had a copy of the rule that knew the page and not the data, so the data a "New invoice" link fetches ahead was a 404 on
 * its server and on no real one, and two screens failed every night from 5 December 2026 (POST-A-755).
 *
 * The rule is loaded when a server is made, so `--list` and a plain `node --test` of these scripts load no TypeScript.
 */
import fs from "node:fs";
import path from "node:path";

/** `(url) => file on disk, or null for a 404`, for the export at `root`. */
export async function servedFrom(root) {
  const { pageFor, sectionsWithDynamicPages } = await import("../lib/edge/sectionPages.ts");
  const { KNOWN_ROUTE_SHAPES } = await import("../lib/workspace/knownRoutes.generated.ts");
  const sections = new Set(sectionsWithDynamicPages(KNOWN_ROUTE_SHAPES));
  return (url) => {
    const pathname = url.split(/[?#]/)[0];
    const chosen = sections.has(pathname.split("/")[1]) ? pageFor(pathname, KNOWN_ROUTE_SHAPES) : null;
    let file = path.join(root, chosen ?? pathname);
    if (!path.extname(file)) file = path.join(file, "index.html");
    return file.startsWith(root) && fs.existsSync(file) ? file : null;
  };
}

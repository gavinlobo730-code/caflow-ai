/**
 * Every page of the app/ tree as a list of path segments, a dynamic segment written ":name" (`app/clients/[id]/page.tsx`
 * is ["clients", ":id"]). The one piece of code that enumerates the route tree: generate-known-routes.js writes the page
 * shapes the Pages Functions serve from (lib/workspace/knownRoutes.generated.ts), the live page check
 * (check-live-redirects.mjs) asks the site for every one of them, and the screen snapshot and two guards read it too.
 *
 * It lived in generate-redirects.js until 19-12-2026 (POST-A-652), when the redirect file it also wrote was retired:
 * since 6-12-2026 the client, health and relationships pages are picked in code (lib/edge/sectionPages.ts).
 *
 * A catch-all segment (`[...slug]`, `[[...slug]]`) is refused rather than walked: neither the page rule nor the static
 * export has a defined shape for one, and a page nobody can reach by its address is worse than a build that stops.
 *
 * Usage:
 *   import { walkPages } from "./walk-pages.mjs"
 */
import fs from "node:fs";
import path from "node:path";

export function walkPages(dir, segments = []) {
  const routes = [];
  // A directory's own page.tsx is normally captured by its PARENT's
  // iteration below — except the very first call, whose "parent" is
  // whoever called walkPages(). Check it explicitly so e.g. app/page.tsx
  // (the "/" route) isn't silently dropped from the walk.
  if (fs.existsSync(path.join(dir, "page.tsx"))) {
    routes.push(segments);
  }
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;
    const name = entry.name;
    if (name.startsWith("[...") || name.startsWith("[[...")) {
      throw new Error(
        `walk-pages: catch-all segment "${name}" in ${dir} has no defined page shape yet — add explicit handling before this route ships.`
      );
    }
    const isDynamic = name.startsWith("[") && name.endsWith("]");
    const segment = isDynamic ? `:${name.slice(1, -1)}` : name;
    const childDir = path.join(dir, name);
    const childSegments = [...segments, segment];
    routes.push(...walkPages(childDir, childSegments));
  }
  return routes;
}

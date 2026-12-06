// Cloudflare Pages runs this for every address under /relationships/ (POST-B-055, decision D26): it answers a page under a dynamic
// segment with its pre-built file and adds the site's security headers, which Cloudflare does not apply to a Function's
// response. The rule is lib/edge/sectionPages.ts and the serving is lib/edge/serveSectionPage.ts; this file only wires them.
// The security headers are read at run time from the rules the build publishes beside out/_headers (lib/edge/serveSectionPage.ts).
import { serveSectionPage } from "../../lib/edge/serveSectionPage.ts";
import { KNOWN_ROUTE_SHAPES } from "../../lib/workspace/knownRoutes.generated.ts";

export const onRequest = ({ request, env }) => serveSectionPage(request, env.ASSETS, KNOWN_ROUTE_SHAPES);

// sweep-misc-tools-13: /ai-assistant rendered a page-level "&larr; Dashboard"
// breadcrumb above its heading; its sibling in the same AI section, /copilot,
// has never had an equivalent one. The shell rail already provides a way
// back to Home on every page (the one-shell decision), so the fix removes
// the outlier rather than adding a matching breadcrumb to /copilot.
//
// Run with:
//   node --experimental-strip-types --test scripts/the-ai-section-pages-dont-duplicate-shell-navigation.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { stripComments } from "./stripComments.ts";

const AI_ASSISTANT_PAGE = "app/ai-assistant/page.tsx";
const COPILOT_PAGE = "app/copilot/page.tsx";

test("neither AI-section page links back to \"/\" as its own breadcrumb", () => {
  for (const page of [AI_ASSISTANT_PAGE, COPILOT_PAGE]) {
    const src = stripComments(readFileSync(page, "utf8"));
    assert.doesNotMatch(
      src,
      /href="\/"/,
      `${page} carries a page-level link back to "/" — the shell rail ` +
        "already provides that, and its sibling in the AI section has none",
    );
    assert.doesNotMatch(
      src,
      /Dashboard/,
      `${page} still mentions a "Dashboard" breadcrumb`,
    );
  }
});

test("the /ai-assistant page uses next/link only for the way into a client's own AI, not for a breadcrumb", () => {
  // The breadcrumb went; since POST-A-677 the one link is to the AI inside the chosen client's workspace.
  const src = readFileSync(AI_ASSISTANT_PAGE, "utf8");
  const links = src.match(/<Link\b/g) ?? [];
  assert.equal(links.length, 1, `${AI_ASSISTANT_PAGE} has a link besides the one into a client's AI`);
  assert.match(src, /<Link href=\{`\/clients\/\$\{encodeURIComponent\(clientId\)\}\/ai-insights\/`\}/);
});

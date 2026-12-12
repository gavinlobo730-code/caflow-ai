// An AI reply is drawn, not shown as typed, and the model's own citation is not shown (POST-A-677, the owner's decision of
// 7-12-2026, IST). This replaces the ai-18 guard that pinned the opposite: the assistant used to show the "Source:" line the
// model wrote, and one night it cited "Companies Act 2013, Section 129" for a figure it never worked out. A citation the
// product did not supply is a claim nobody checked, so only a source the product supplies may be shown; the assistant route
// supplies none, and its own test holds that it returns the answer alone.
//
// Run with: node --experimental-strip-types --test scripts/an-ai-reply-is-drawn-and-shows-no-citation-the-model-wrote.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { stripComments } from "./stripComments.ts";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (p: string) => stripComments(fs.readFileSync(path.join(WEB, p), "utf8"));
const PAGES: Array<[string, RegExp]> = [
  ["app/copilot/page.tsx", /<ReplyText text=\{msg\.content\} \/>/],
  ["components/ai/ClientAiChat.tsx", /<ReplyText text=\{t\.content\} \/>/],
];

for (const [page, drawn] of PAGES) {
  test(`${page} draws a reply through the one reader, so no bold mark shows as typed`, () => {
    assert.match(read(page), drawn);
  });
}

test("the client's AI neither reads nor shows a citation the model wrote", () => {
  const src = read("components/ai/ClientAiChat.tsx");
  assert.doesNotMatch(src, /json\.data\.source|msg\.source|No citation given/);
  assert.doesNotMatch(src, /cite relevant sections .* in every answer/i, "the page no longer promises a citation it does not show");
});

test("the reader hands the page text, never HTML", () => {
  assert.doesNotMatch(read("components/ai/ReplyText.tsx"), /dangerouslySetInnerHTML/);
});

test("a chat about one client opens in that client's own AI from the Copilot's list, never answered in the Copilot (POST-A-677)", () => {
  const src = read("app/copilot/page.tsx");
  assert.match(src, /conv\.context_type === "client" && conv\.context_id \? \(/);
  assert.match(src, /href=\{`\/clients\/\$\{encodeURIComponent\(conv\.context_id\)\}\/ai-insights\/`\}/);
});

test("a long line wraps inside the answer's card: the text beside a bullet or a number may shrink and break", () => {
  // The owner's screenshot of 12-12-2026 (IST): on an iPhone a numbered line with a bold run ran past the card's right edge.
  const src = read("components/ai/ReplyText.tsx");
  assert.match(src, /const TEXT = `min-w-0 flex-1 \$\{WRAP\}`/);
  assert.match(src, /const WRAP = "\[overflow-wrap:anywhere\]"/);
  assert.equal((src.match(/className=\{TEXT\}/g) || []).length, 2, "the bullet's and the number's text both take it");
  const look = read("components/ai/ChatLook.tsx");
  for (const b of ["BUBBLE_USER", "BUBBLE_AI"]) assert.match(look, new RegExp(`${b} = "min-w-0[^"]*\\[overflow-wrap:anywhere\\]"`));
});

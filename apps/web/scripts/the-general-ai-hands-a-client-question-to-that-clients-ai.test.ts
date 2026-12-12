// The general AI hands a question about one client to that client's own AI (the owner's design, 12-12-2026, IST). Run with:
//   node --experimental-strip-types --test scripts/the-general-ai-hands-a-client-question-to-that-clients-ai.test.ts
//
// The general AI sees only the firm's counts; a client's own AI reads that client's books. When the server says a question
// named a client (`ask_inside_client`), the reply carries one button ("Ask inside <client>") that opens that client's AI with the question already
// typed in. The question is never sent for the person: they read it there and press Send, because sending is what takes
// their client's data to the AI service, and the notice says so before the click.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.join(import.meta.dirname, "..");
const read = (p: string) => fs.readFileSync(path.join(WEB, p), "utf8");

test("the hand-over is a main button to that client's AI, carrying the question in the address", () => {
  const src = read("app/copilot/page.tsx");
  const card = src.slice(src.indexOf("function AskInsideClient("), src.indexOf("// ── Constants"));
  assert.match(card, /\/clients\/\$\{encodeURIComponent\(chosen\)\}\/ai-insights\/\$\{question \? `\?q=\$\{encodeURIComponent\(question\)\}` : ""\}/);
  assert.match(card, /bg-gold[^"]*text-brand-dark/, "the button wears the main action's gold with its dark ink");
  assert.match(card, /Ask inside \{name\}/);
  assert.match(card, /press Send there/, "the card says the question is not sent for them");
  assert.match(src, /question=\{i > 0 && messages\[i - 1\]\.role === "user" \? messages\[i - 1\]\.content : undefined\}/,
    "the question carried is the person's own message the reply answers");
});

test("the client's AI types a handed-over question in and never sends it by itself", () => {
  const page = read("app/clients/[id]/ai-insights/page.tsx");
  assert.match(page, /const handedOver = params\.get\("q"\) \?\? undefined;/);
  assert.match(page, /<ClientAiChat key=\{handedOver \?\? ""\} clientId=\{clientId\} initialQuestion=\{handedOver\} \/>/);
  const chat = read("components/ai/ClientAiChat.tsx");
  assert.match(chat, /useState\(\(\) => \(initialQuestion \?\? ""\)\.slice\(0, 4000\)\)/, "the question only fills the box");
  // Nothing calls send() from an effect: sending stays the person's click.
  const effects = chat.match(/useEffect\(\(\) => \{[\s\S]*?\}, \[[^\]]*\]\)/g) ?? [];
  for (const e of effects) assert.doesNotMatch(e, /\bsend\(\)/, "an effect sends the handed-over question");
  assert.doesNotMatch(chat, /initialQuestion[^\n]*send\(/);
});

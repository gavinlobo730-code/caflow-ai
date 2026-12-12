// What a screen tells the CA before it sends content to an AI service (PRE-A-006, POST-A-641).
// Run with: node --experimental-strip-types --test lib/ai/disclosure.test.ts
//
// This holds the WORDS. That the services listed are the ones the backend really
// calls is held from the Python side
// (apps/api/tests/test_the_ai_disclosure_names_the_providers_the_code_calls.py),
// and that every screen which sends content renders one is held by
// scripts/a-screen-that-sends-content-to-ai-says-so-before-the-click.test.ts.
import test from "node:test";
import assert from "node:assert/strict";
import {
  AI_DISCLOSURES,
  AI_PROVIDER_NAMES,
  PROVIDER_TERMS,
  type AiDisclosureSurface,
  type AiProvider,
} from "./disclosure.ts";

const SURFACES = Object.keys(AI_DISCLOSURES) as (keyof typeof AI_DISCLOSURES)[];
const PROVIDERS = Object.keys(AI_PROVIDER_NAMES) as AiProvider[];

/** The vocabulary of a claim about what a service does AFTER receiving the content: training, keeping, deleting, privacy,
 *  security. The only such claims a sentence may make are the services' own terms clauses (`PROVIDER_TERMS`, read from their
 *  pages on 9-12-2026, IST), so the test below takes those out first and finds nothing else. */
const CLAIM_ABOUT_WHAT_THE_PROVIDER_DOES_NEXT =
  /\b(train\w*|retain\w*|retention|stor(?:e|es|ed|ing|age)|kept|keep(?:s|ing)?|delet\w*|erase\w*|purge\w*|private|privacy|confidential\w*|secur(?:e|ed|ely|ity)|safe(?:ly)?|safety|protect\w*|encrypt\w*|anonymi[sz]\w*|never (?:used|shared|logged))\b/i;

test("every surface lists the services its content goes to, by the ids the backend uses", () => {
  assert.deepEqual([...PROVIDERS].sort(), ["gemini", "groq"]);
  assert.ok(SURFACES.length >= 5, "invoice, statement scan, notice, assistant, copilot");
  for (const s of SURFACES) {
    const { providers } = AI_DISCLOSURES[s];
    assert.ok(providers.length > 0, `${s} lists no service`);
    assert.equal(new Set(providers).size, providers.length, `${s} repeats a service`);
    for (const p of providers) assert.ok(PROVIDERS.includes(p), `${s}: unknown service ${p}`);
  }
});

test("no sentence names a provider (POST-A-641)", () => {
  // The owner's decision of 6-7 December 2026 (IST): no screen a CA works in names the provider. The names stay in the footer's
  // privacy summary and on Settings > AI status.
  for (const s of SURFACES) {
    const { sentence } = AI_DISCLOSURES[s];
    for (const p of PROVIDERS) assert.ok(!sentence.includes(AI_PROVIDER_NAMES[p]), `${s} names ${AI_PROVIDER_NAMES[p]}`);
    assert.doesNotMatch(sentence, /\b(groq|gemini|google|openai|llama)\b/i, `${s} names a provider or a model`);
  }
});

test("a sentence carries, word for word, the terms clause of every service it lists and of no other", () => {
  for (const s of SURFACES) {
    const { sentence, providers } = AI_DISCLOSURES[s];
    for (const p of PROVIDERS) {
      if (providers.includes(p)) assert.ok(sentence.includes(PROVIDER_TERMS[p]), `${s} does not say what ${p}'s terms say happens`);
      else assert.ok(!sentence.includes(PROVIDER_TERMS[p]), `${s} carries the terms of ${p}, which does not receive its content`);
    }
  }
});

test("every sentence says the content leaves India", () => {
  // The fact the public site already states (an AI provider outside India),
  // pinned in tests/test_the_facts_behind_the_marketing_claims.py.
  for (const s of SURFACES) {
    assert.match(AI_DISCLOSURES[s].sentence, /outside India/, `${s} does not say where it goes`);
  }
});

test("no sentence makes a claim about training, retention or security beyond the services' own terms", () => {
  for (const s of SURFACES) {
    let rest = AI_DISCLOSURES[s].sentence;
    for (const p of PROVIDERS) rest = rest.split(PROVIDER_TERMS[p]).join(" ");
    const hit = rest.match(CLAIM_ABOUT_WHAT_THE_PROVIDER_DOES_NEXT);
    assert.equal(hit, null, `${s} says "${hit?.[0]}", a claim about what the service does next that no stored terms page supports`);
  }
});

test("each terms clause is the provider's own page, as stored", async () => {
  // The words are a summary of a page, so each clause names what it rests on: the stored copy carries the sentence it summarises.
  const { readFileSync } = await import("node:fs");
  const { join } = await import("node:path");
  const dir = join(import.meta.dirname, "..", "..", "..", "..", "docs", "compliance", "sources", "ai-providers");
  const squash = (t: string) => t.replace(/\s+/g, " ");
  const groq = squash(readFileSync(join(dir, "groq-your-data-in-groqcloud-read-2026-12-09.txt"), "utf8"));
  assert.match(groq, /When ZDR is enabled, Groq will not retain customer data for system reliability and abuse monitoring/);
  assert.match(groq, /By default, Groq does not retain customer data for inference requests/);
  const gemini = squash(readFileSync(join(dir, "gemini-api-additional-terms-read-2026-12-09.txt"), "utf8"));
  assert.match(gemini, /doesn't use your prompts .* or responses to improve our products/);
  assert.match(gemini, /logs prompts and responses for a limited period of time, solely for detecting and preventing violations/);
});

test("the detector for that vocabulary is not vacuous", () => {
  for (const claim of [
    "Your file is never used to train a model.",
    "Groq does not retain what you send.",
    "The pages are stored for 30 days.",
    "Your data is kept private.",
    "Sent over a secure connection.",
    "The file is deleted afterwards.",
    "Names are anonymised first.",
    "Your content is encrypted in transit.",
    "It is safe to send.",
    "Nothing is retained.",
  ]) {
    assert.match(claim, CLAIM_ABOUT_WHAT_THE_PROVIDER_DOES_NEXT, claim);
  }
  // …and does not catch what a disclosure legitimately says.
  assert.doesNotMatch(
    "Extract sends the file to an AI service outside India; a PDF with readable text is not sent as an image.",
    CLAIM_ABOUT_WHAT_THE_PROVIDER_DOES_NEXT);
});

test("a sentence is one plain sentence-case line a person can read", () => {
  for (const s of SURFACES) {
    const { sentence } = AI_DISCLOSURES[s];
    assert.equal(sentence, sentence.trim());
    assert.ok(!/\n/.test(sentence), `${s} spans lines`);
    assert.ok(/[.]$/.test(sentence), `${s} does not end in a full stop`);
    assert.ok(sentence.length >= 60 && sentence.length <= 450, `${s}: ${sentence.length} characters`);
  }
});

test("what is said about identifiers matches what the redactor does", () => {
  // domain/ai/redaction replaces a PAN or GSTIN shape and does NOT replace a name.
  // The two chat surfaces say so; the two document readers are exempt by name (the
  // supplier's GSTIN is printed on the invoice being read) and must not claim a
  // replacement they do not make.
  for (const chat of ["assistant", "copilot"] as const) {
    assert.match(AI_DISCLOSURES[chat].sentence, /PAN or a GSTIN is replaced/);
    assert.match(AI_DISCLOSURES[chat].sentence, /as written/, `${chat}: what is typed is sent as written`);
  }
  assert.doesNotMatch(AI_DISCLOSURES.invoice_extraction.sentence, /replaced/);
  assert.match(AI_DISCLOSURES.invoice_extraction.sentence, /GSTIN/);
  assert.doesNotMatch(AI_DISCLOSURES.notice_extraction.sentence, /replaced/);
  assert.match(AI_DISCLOSURES.notice_extraction.sentence, /as written/);
});

test("a chat screen's one line still says it leaves India and what the service's terms say, word for word", async () => {
  // The owner's request of 12-12-2026 (IST): the full notice under a chat box was too long to read every time. The line that
  // replaces it on the two chat screens keeps the two facts a CA is owed before the click; the full sentence is under Details.
  const { AI_DISCLOSURE_SHORT } = await import("./disclosure.ts");
  const chats = Object.keys(AI_DISCLOSURE_SHORT) as AiDisclosureSurface[];
  assert.deepEqual(chats.sort(), ["assistant", "copilot"], "only the two chat screens carry a one-line notice");
  for (const s of chats) {
    const line = AI_DISCLOSURE_SHORT[s]!;
    assert.match(line, /outside India/, `${s}'s line does not say where it goes`);
    for (const p of AI_DISCLOSURES[s].providers) assert.ok(line.includes(PROVIDER_TERMS[p]), `${s}'s line drops ${p}'s terms`);
    assert.ok(!/\n/.test(line) && /[.]$/.test(line), `${s}'s line is not one plain sentence`);
    assert.ok(line.length < AI_DISCLOSURES[s].sentence.length, `${s}'s line is not shorter than the full sentence`);
  }
});

// A screen speaks a CA's words: no table or column name, no "token" meaning a model's unit or a link's secret, no
// row-level security, request id, provider plumbing or raw error code in what a person reads (POST-A-644).
//
// The owner's request of the night of 6 to 7 December 2026 (IST), after seeing "tokens", a provider's name and the row-level
// switches on screens a CA uses. The rule reads every screen with the TypeScript parser and looks at what a person can read:
// JSX text, and a string literal handed to JSX directly or as a title, placeholder, label, description, message or alt. A word
// on the list below is allowed only where it is the CA's own word too (a DSC "token", the e-filing portal's "Token / PRN"), a
// file's own column headings, or a letter template's placeholders, each named here with its reason. Something a person
// diagnosing a failure needs goes under a closed "Technical details" (components/ai/TechnicalDetails.tsx), which this rule
// does not read.
//
// Run with:  node --experimental-strip-types --test scripts/a-screen-speaks-a-cas-words.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

const WEB = path.join(import.meta.dirname, "..");

/** The words a CA does not use: plumbing, and any snake_case name (a table or a column). */
const WORDS = /\b(tokens?|RLS|row[- ]level|request[ _-]?id|UUID|Supabase|PostgREST|JWT|endpoint|undefined|stack trace|PGRST\d+|HTTP \d{3}|status code|[a-z]+_[a-z_]+)\b/i;

/** Where a listed word is the CA's own, keyed "file :: words it starts with", with why. Shrinks; a stale entry fails. */
const ALLOWED: Record<string, string> = {
  "app/accounting/coa-import/page.tsx :: account_code, account_name": "the chart-of-accounts file's own column headings, which the CA's file must carry",
  "app/accounting/coa-import/page.tsx :: account_type": "the same file's column heading, named in the instructions",
  "app/engagements/page.tsx :: {{client_name}}": "the engagement-letter template's placeholders, which the CA types into a template",
  "app/settings/dsc-tracker/page.tsx :: Token serial": "a DSC is kept on a USB token: the CA's own word for the device",
  "app/settings/dsc-tracker/page.tsx :: Everyone in the firm who can open this page sees every certificate": "the DSC token again",
  "app/tds/returns/page.tsx :: Token / PRN from the e-filing portal": "the e-filing portal's own name for the acknowledgement",
  "app/clients/[id]/compliance/tds/page.tsx :: [{\"pan\":": "the shape of the deductee rows this reconciliation takes; replacing the paste with a form is POST-A-668",
  "components/settings/AiUsagePanel.tsx :: What this firm": "the AI usage allowance is counted in tokens, and the sentence says what one is",
  "components/settings/AiUsagePanel.tsx :: Tokens": "the column of that count, under the sentence that explains it",
  "components/settings/AiUsagePanel.tsx :: Monthly token limit": "the limit is set in the same unit",
};

function screens(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) screens(p, out);
    else if (p.endsWith(".tsx") && !p.endsWith(".test.tsx")) out.push(p);
  }
  return out;
}

/** Every listed word a person can read in one source, as "file:line [word] text". Technical details are not read. */
export function found(file: string, code: string): { where: string; text: string; word: string }[] {
  const src = ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const out: { where: string; text: string; word: string }[] = [];
  const visit = (n: ts.Node): void => {
    if (ts.isJsxElement(n) && n.openingElement.tagName.getText(src) === "TechnicalDetails") return;
    let text: string | null = null;
    if (ts.isJsxText(n)) text = n.getText(src);
    else if ((ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n)) && n.parent
      && (ts.isJsxExpression(n.parent) || ts.isJsxAttribute(n.parent))) {
      const attr = ts.isJsxAttribute(n.parent) ? n.parent.name.getText(src) : "";
      if (!attr || /^(title|placeholder|aria-label|label|description|message|alt)$/.test(attr)) text = n.text;
    }
    if (text && text.trim().length > 2) {
      const m = WORDS.exec(text);
      if (m) {
        const { line } = src.getLineAndCharacterOfPosition(n.getStart(src));
        out.push({ where: `${file}:${line + 1}`, text: text.replace(/\s+/g, " ").trim(), word: m[0] });
      }
    }
    ts.forEachChild(n, visit);
  };
  visit(src);
  return out;
}

const allowedKey = (file: string, text: string) =>
  Object.keys(ALLOWED).find((k) => { const [f, start] = k.split(" :: "); return f === file && text.startsWith(start); });

test("no screen shows a person a developer's word", () => {
  const files = [...screens(path.join(WEB, "app")), ...screens(path.join(WEB, "components"))];
  assert.ok(files.length > 300, `only ${files.length} screen files found`);
  const used = new Set<string>();
  const bad: string[] = [];
  for (const f of files) {
    const rel = path.relative(WEB, f).split(path.sep).join("/");
    for (const hit of found(rel, fs.readFileSync(f, "utf8"))) {
      const key = allowedKey(rel, hit.text);
      if (key) used.add(key);
      else bad.push(`${hit.where} [${hit.word}] ${hit.text.slice(0, 110)}`);
    }
  }
  assert.deepEqual(bad, [], "say it in a CA's words, or put it under Technical details");
  assert.deepEqual(Object.keys(ALLOWED).filter((k) => !used.has(k)), [], "an allowance names text that is gone: take it off");
});

test("the rule sees the shapes it is about and leaves Technical details alone", () => {
  const probe = [
    'export const A = <p>Account classification follows account_subtype mapping.</p>;',
    'export const B = <input placeholder="the request id" />;',
    'export const C = <TechnicalDetails><p>12 tokens</p></TechnicalDetails>;',
    'export const D = <p>Each account is placed by its type.</p>;',
  ].join("\n");
  assert.deepEqual(found("probe.tsx", probe).map((h) => h.word), ["account_subtype", "request id"]);
});

// A source file as a person reads it: the product's name filled in where the code reads lib/brand.ts (POST-A-508).
//
// The guards that check a sentence a person is shown (the XBRL screen's "PracticeSync's own check", the AI label, the guide's list of screens)
// read source text, and since every such sentence names the product through PRODUCT_NAME or AI_NAME, a guard that read the raw text would
// see `{PRODUCT_NAME}` where a person sees "PracticeSync". `asRead` puts the name back, in the shapes the rewrite left: a JSX attribute
// (`title={AI_NAME}`), a template literal (`Passed ${PRODUCT_NAME} check`), a JSX child (`{PRODUCT_NAME} does not`) and a bare value
// (`title: AI_NAME`). A template literal whose only substitutions were the name becomes the plain string it reads as. Import lines are left
// alone. apps/api's core/brand.as_read is the same function for the guards written in Python.
import { AI_NAME, PRODUCT_NAME } from "../lib/brand.ts";

const VALUES: Record<string, string> = { AI_NAME, PRODUCT_NAME };
const NAMES = "AI_NAME|PRODUCT_NAME";

export function asRead(src: string): string {
  let s = src.replace(new RegExp(`=\\{(${NAMES})\\}`, "g"), (_m, n) => `="${VALUES[n]}"`);
  s = s.replace(/(=\{)?`([^`]*)`(\})?/g, (m, open, body, close) => {
    if (!new RegExp(`\\$\\{(${NAMES})\\}`).test(body)) return m;
    const filled = body.replace(new RegExp(`\\$\\{(${NAMES})\\}`, "g"), (_x: string, n: string) => VALUES[n]);
    const plain = !filled.includes("${") && !filled.includes('"') && !filled.includes("\n");
    if (!plain) return `${open ?? ""}\`${filled}\`${close ?? ""}`;
    return open && close ? `="${filled}"` : `${open ?? ""}"${filled}"${close ?? ""}`;
  });
  s = s.replace(new RegExp(`\\$?\\{(${NAMES})\\}`, "g"), (_m, n) => VALUES[n]);
  return s
    .split("\n")
    .map((line) => (/^\s*import\b/.test(line) ? line : line.replace(new RegExp(`\\b(${NAMES})\\b`, "g"), (_m, n) => `"${VALUES[n]}"`)))
    .join("\n");
}

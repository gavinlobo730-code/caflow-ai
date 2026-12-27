/** The papers kept with an employee's record, as the screen reads them (POST-A-736). Pure: no React and no request. */
import { arrayOrEmpty, objectOrNull } from "../api/shape.ts";

export interface EmployeePaper { id: string; kindWords: string; name: string; addedAt: string | null }
export interface EmployeePapers { papers: EmployeePaper[]; kinds: { key: string; words: string }[] }

const text = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);

/** The server's answer, or null when it is not one: an unread list is never drawn as an empty one. */
export function readEmployeePapers(data: unknown): EmployeePapers | null {
  const o = objectOrNull<Record<string, unknown>>(data);
  if (!o || !Array.isArray(o.papers) || !Array.isArray(o.kinds)) return null;
  const papers: EmployeePaper[] = [];
  for (const raw of arrayOrEmpty<unknown>(o.papers)) {
    const p = objectOrNull<Record<string, unknown>>(raw);
    const id = text(p?.id), name = text(p?.name), kindWords = text(p?.kind_words);
    if (!p || !id || !name || !kindWords) return null;
    papers.push({ id, name, kindWords, addedAt: text(p.added_at) });
  }
  const kinds = arrayOrEmpty<unknown>(o.kinds).flatMap((raw) => {
    const k = objectOrNull<Record<string, unknown>>(raw), key = text(k?.key), words = text(k?.words);
    return key && words ? [{ key, words }] : [];
  });
  return { papers, kinds };
}

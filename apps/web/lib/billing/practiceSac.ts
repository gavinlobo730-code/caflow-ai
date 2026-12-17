/**
 * The service code (SAC) on the practice's own fee invoices, as a screen reads it (POST-A-606).
 *
 * The codes, their descriptions and the sentence a schedule with no code shows are the server's (`GET /api/billing/sac-options`,
 * from `apps/api/domain/billing/practice_sac.py`, which says why there is no default). This module only reads that answer without
 * trusting its shape, and words a stored code with its description. A payload that is not the answer reads as null, which a screen
 * says as "could not be read", never as an empty list.
 *
 * Pure: no React and no request.
 */
import { arrayOrEmpty, objectOrNull } from "../api/shape.ts";

export interface SacOption {
  code: string;
  description: string;
}

export interface SacOptions {
  options: SacOption[];
  /** The server's sentence for a schedule with no code yet. */
  needsACode: string;
}

const text = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);

export function readSacOptions(data: unknown): SacOptions | null {
  const obj = objectOrNull<Record<string, unknown>>(data);
  const needsACode = text(obj?.needs_a_code);
  if (!obj || !Array.isArray(obj.options) || !needsACode) return null;
  const options: SacOption[] = [];
  for (const raw of arrayOrEmpty<unknown>(obj.options)) {
    const row = objectOrNull<Record<string, unknown>>(raw);
    const code = text(row?.code), description = text(row?.description);
    if (!code || !description) return null;     // one unreadable code makes the list unreadable: a short list hides a choice
    options.push({ code, description });
  }
  return options.length ? { options, needsACode } : null;
}

/** "998222 · Accounting and bookkeeping services"; a code the list does not hold is shown as itself, never given a description. */
export function sacLabel(options: readonly SacOption[] | null, code: string | null | undefined): string | null {
  const c = text(code);
  if (!c) return null;
  const hit = options?.find((o) => o.code === c);
  return hit ? `${hit.code} · ${hit.description}` : c;
}

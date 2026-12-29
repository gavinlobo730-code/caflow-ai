/**
 * What the GST rate list says of the codes on a screen (POST-B-107): this module builds the question and reads the answer.
 *
 * The rule and every sentence are the server's (`apps/api/domain/gst/rate_list`, asked at `GET /api/hsn/rate-list`). A row of the list speaks
 * only once a person has checked it, so an answer with nothing in it is the ordinary one. It is a hint: a rate changes on a click and never by
 * itself, and no amount is worked from it.
 */
import { gstRateToPercent } from "../invoices/gst.ts";

export interface RateEntry { notification_no: string; schedule: string; serial_no: string; description: string; reach: string }
export interface ListedRate { rate_bps: number; reach: string; entries: RateEntry[]; more: number }
export interface RateSaid { hsn: string; rate_bps: number | null; rates: ListedRate[]; warning: string | null; note: string | null }

/** A line as a screen holds it: its rate as a percentage while it is typed, in basis points once it is saved. */
export interface RatedLine { hsn_sac?: string | null; gst_rate?: number | null; gst_rate_bps?: number | null }

const digits = (code: string | null | undefined) => (code ?? "").replace(/\D/g, "");

/** "3305:1800": a line's code and rate, or null where there is nothing to ask (no code, a service, or a line at nil). An item with no rate
 *  yet is asked by its code alone (`bare`), because what it can carry is the question. */
export function askedOf(line: RatedLine, bare = false): string | null {
  const code = digits(line.hsn_sac);
  if (code.length < 2 || code.startsWith("99")) return null;
  const bps = line.gst_rate_bps ?? Math.round((line.gst_rate ?? 0) * 100);
  return bps > 0 ? `${code}:${bps}` : bare ? code : null;
}

/** The query string for the lines of a document, each pair once; null when there is nothing to ask or the day is not whole. */
export function rateQuestion(on: string, asked: readonly (string | null)[]): string | null {
  const pairs = Array.from(new Set(asked.filter((a): a is string => a !== null)));
  if (pairs.length === 0 || !/^\d{4}-\d{2}-\d{2}$/.test(on)) return null;
  const q = new URLSearchParams({ on });
  for (const p of pairs) q.append("line", p);
  return q.toString();
}

const text = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);

/** The answer, read: what is not of its shape reads as nothing said, because this is advice. */
export function ratesSaid(data: unknown): RateSaid[] {
  const lines = data !== null && typeof data === "object" ? (data as { lines?: unknown }).lines : null;
  if (!Array.isArray(lines)) return [];
  return lines.flatMap((l: unknown) => {
    if (l === null || typeof l !== "object") return [];
    const row = l as Record<string, unknown>;
    const rates = Array.isArray(row.rates) ? (row.rates as ListedRate[]).filter((r) => typeof r?.rate_bps === "number" && Array.isArray(r.entries)) : [];
    return [{ hsn: String(row.hsn ?? ""), rate_bps: typeof row.rate_bps === "number" ? row.rate_bps : null, rates, warning: text(row.warning), note: text(row.note) }];
  });
}

/** What was said of one line, matched by what was asked of it. */
export function saidOf(line: RatedLine, said: readonly RateSaid[], bare = false): RateSaid | null {
  const asked = askedOf(line, bare);
  return asked === null ? null : said.find((s) => (s.rate_bps === null ? s.hsn : `${s.hsn}:${s.rate_bps}`) === asked) ?? null;
}

/** The rates the code's own entries give, to offer: the residual rate is the rest of the code and is offered last. */
export function offered(said: RateSaid): { percent: number; words: string }[] {
  return said.rates.map((r) => ({
    percent: gstRateToPercent(r.rate_bps),
    words: r.reach === "rest" ? "anything else of this code" : `${r.entries.map((e) => e.description).join("; ")}${r.more > 0 ? ` and ${r.more} more` : ""}`,
  }));
}

/**
 * What the firm has recorded as the GST rate of the codes on an invoice, set beside the rates typed (POST-B-200).
 *
 * The server says what is recorded for the date (`GET /api/firm-hsn-rate-history/resolve`); this only finds the lines it differs from. It is a hint:
 * the rate changes when the CA clicks, and nothing is said about a line whose rate is one of those recorded.
 */
export interface RecordedForCode { hsn_code: string; rates: { gst_rate_pct: number | string; effective_from: string }[] }
export interface RateHint { line: number; code: string; typed: number; recorded: number[]; from: string }

export function codesOf(lines: readonly { hsn_sac: string; chargeKind?: unknown }[]): string[] {
  return [...new Set(lines.flatMap((l) => (!l.chargeKind && l.hsn_sac.trim() ? [l.hsn_sac.trim()] : [])))].sort();
}

export function rateHints(lines: readonly { hsn_sac: string; gst_rate: number | null; chargeKind?: unknown }[], recorded: readonly RecordedForCode[]): RateHint[] {
  const by = new Map(recorded.map((r) => [r.hsn_code, r]));
  return lines.flatMap((l, line) => {
    const code = l.hsn_sac.trim();
    const held = l.chargeKind ? undefined : by.get(code);
    if (!held || !held.rates.length) return [];
    const rates = [...new Set(held.rates.map((r) => Number(r.gst_rate_pct)))];
    return l.gst_rate === null || rates.includes(l.gst_rate) ? [] : [{ line, code, typed: l.gst_rate, recorded: rates, from: held.rates[0].effective_from }];
  });
}

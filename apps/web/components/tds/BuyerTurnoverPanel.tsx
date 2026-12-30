"use client";

/**
 * Whether the client is a "buyer" under section 194Q, and the turnover that decides it (POST-A-612).
 *
 * Section 194Q charges only a buyer: a person whose total sales, gross receipts or turnover from the business exceeded ten crore
 * rupees in the year BEFORE the purchase (the Explanation to s.194Q(1); s.402(6), Table Sl. No. 1 of the 2025 Act). The turnover is
 * the CA's statement, recorded here per year; nothing on this screen works it out or compares it with anything. The server reads
 * the recorded figure, says in its own sentence whether the client is a buyer in the year asked, and applies that to every purchase
 * bill marked 194Q. A year with nothing recorded is said as not recorded, never as nil.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { formatPaise } from "@/lib/services/formatting";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import type { Body } from "@/lib/api/contract";

type Envelope = { success: boolean; data?: unknown; error?: string | null };
type Fetcher = (path: string, opts?: RequestInit) => Promise<Envelope>;

interface YearRow { financial_year: string; turnover_paise: number; note: string | null }
interface Reading {
  financial_year: string;
  preceding_year: string;
  is_buyer: boolean | null;
  sentence: string;
  notified_exclusion: string;
  years: YearRow[];
}

function readReading(data: unknown): Reading | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  if (typeof d.sentence !== "string" || typeof d.preceding_year !== "string" || !Array.isArray(d.years)) return null;
  const years = (d.years as unknown[]).filter((y): y is YearRow =>
    !!y && typeof y === "object" && typeof (y as YearRow).financial_year === "string" && typeof (y as YearRow).turnover_paise === "number");
  return {
    financial_year: String(d.financial_year ?? ""), preceding_year: d.preceding_year,
    is_buyer: typeof d.is_buyer === "boolean" ? d.is_buyer : null, sentence: d.sentence,
    notified_exclusion: typeof d.notified_exclusion === "string" ? d.notified_exclusion : "", years,
  };
}

export function BuyerTurnoverPanel({ clientId, apiFetch, mayRecord }: { clientId: string; apiFetch: Fetcher; mayRecord: boolean }) {
  const years = financialYearChoicesAround();
  const [purchaseYear, setPurchaseYear] = useState(years[0]);
  const [state, setState] = useState<{ kind: "loading" } | { kind: "failed"; why: string } | { kind: "ready"; reading: Reading }>({ kind: "loading" });
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);

  const load = useCallback(async (live: () => boolean = () => true) => {
    setState({ kind: "loading" });
    const r = await apiFetch(`/api/tds-workspace/buyer-turnover?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(purchaseYear)}`)
      .catch((e: unknown) => ({ success: false, error: e instanceof Error ? e.message : "The request did not complete" }) as Envelope);
    if (!live()) return;
    const reading = r.success ? readReading(r.data) : null;
    if (!reading) {
      setState({ kind: "failed", why: r.error ?? "The answer came back in a form this screen cannot read" });
      return;
    }
    setState({ kind: "ready", reading });
  }, [apiFetch, clientId, purchaseYear]);

  useEffect(() => {
    let live = true;
    void load(() => live);
    return () => { live = false; };
  }, [load]);

  const preceding = state.kind === "ready" ? state.reading.preceding_year : null;

  async function save() {
    if (busyRef.current || !preceding) return;
    setSaved(null);
    const paise = paiseFromRupeeInput(amount.trim());
    if (paise === null || paise < 0) {
      setSaveError("Type the turnover as an amount in rupees, for example 12,50,00,000.");
      return;
    }
    busyRef.current = true;
    setBusy(true);
    setSaveError(null);
    try {
      const r = await apiFetch("/api/tds-workspace/buyer-turnover", {
        method: "PUT",
        body: JSON.stringify({ client_id: clientId, financial_year: preceding, turnover_paise: paise, note: note.trim() || null } satisfies Body<"PUT /api/tds-workspace/buyer-turnover">),
      });
      if (!r.success) {
        setSaveError(r.error ?? "The turnover was not recorded.");
        return;
      }
      setAmount("");
      setNote("");
      setSaved(`Turnover for ${preceding} recorded.`);
      await load();
    } catch (e: unknown) {
      setSaveError(e instanceof Error ? e.message : "The turnover was not recorded.");
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="buyer-test-heading" className="rounded border p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="buyer-test-heading" className="text-sm font-semibold text-ps-ink">Section 194Q: is the client a buyer?</h3>
        <label className="flex items-center gap-2 text-xs text-ps-label">
          Purchases in
          {/* Held while a turnover is being saved: the save re-reads the year it was made for, and a year changed meanwhile would
              have that re-read draw the old year's answer over the new one (the review of 18-12-2026). */}
          <Select id="buyer-purchase-year" value={purchaseYear} disabled={busy}
            onChange={(e) => { setSaved(null); setPurchaseYear(e.target.value); }}
            size="sm" className="text-ps-body bg-ps-surface pl-2 py-1 w-auto">
            {years.map((y) => <option key={y} value={y}>{y}</option>)}
          </Select>
        </label>
      </div>

      {state.kind === "loading" && <LoadingRegion label="Reading the client's recorded turnover"><SkeletonText lines={2} /></LoadingRegion>}
      {state.kind === "failed" && (
        <Callout tone="attention" title="The buyer test could not be read">
          {state.why}. Until it can be read, every purchase bill marked 194Q withholds as the supplier is marked.
        </Callout>
      )}
      {state.kind === "ready" && (
        <>
          <p role="status" className={`text-sm ${state.reading.is_buyer === null ? "text-state-attention" : "text-ps-body"}`}>{state.reading.sentence}</p>
          {state.reading.notified_exclusion && <p className="text-xs text-ps-label">{state.reading.notified_exclusion}</p>}

          {state.reading.years.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <caption className="sr-only">Turnover recorded for the client, by year</caption>
                <thead>
                  <tr className="text-left text-ps-label bg-ps-bg">
                    <th scope="col" className="py-1 pr-3 font-medium">Year</th>
                    <th scope="col" className="py-1 pr-3 font-medium text-right">Turnover recorded</th>
                    <th scope="col" className="py-1 pr-3 font-medium">Note</th>
                  </tr>
                </thead>
                <tbody>
                  {state.reading.years.map((y) => (
                    <tr key={y.financial_year} className="border-t">
                      <td className="py-1 pr-3">{y.financial_year}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{formatPaise(y.turnover_paise)}</td>
                      <td className="py-1 pr-3 text-ps-label">{y.note ?? ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {mayRecord ? (
            <div className="space-y-2">
              <p className="text-xs text-ps-label">
                Record the client&apos;s total sales, gross receipts or turnover from the business for {state.reading.preceding_year}, as the CA
                states it. A later entry for the same year replaces it.
              </p>
              <div className="flex flex-wrap items-end gap-2">
                <label className="flex flex-col text-xs text-ps-label">
                  Turnover for {state.reading.preceding_year} (₹)
                  <Input id="buyer-turnover-amount" inputMode="decimal" value={amount} onChange={(e) => { setSaved(null); setAmount(e.target.value); }}
                    className="text-ps-body w-44 bg-ps-surface px-2 py-1" />
                </label>
                <label className="flex flex-col text-xs text-ps-label">
                  Note (optional)
                  <Input id="buyer-turnover-note" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)}
                    className="text-ps-body w-56 bg-ps-surface px-2 py-1" />
                </label>
                <Button size="sm" onClick={save} disabled={busy || amount.trim() === ""}>{busy ? "Saving…" : "Record turnover"}</Button>
              </div>
              {saveError && <p role="alert" className="text-xs text-state-problem">{saveError}</p>}
              {saved && <p role="status" className="text-xs text-state-ready">{saved}</p>}
            </div>
          ) : (
            <p className="text-xs text-ps-label">Recording the turnover needs the TDS compute permission.</p>
          )}
        </>
      )}
    </section>
  );
}

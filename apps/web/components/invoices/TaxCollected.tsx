"use client";

/**
 * THE INCOME TAX THIS INVOICE COLLECTS FROM ITS BUYER (TCS; Income-tax Act 2025, section 394; POST-A-590). A person says what is sold and, where the rate is not the
 * ordinary one, why. The server says what can be collected on, at what rate, on what sum, who is left out, and what the buyer then owes, by the rule the save uses.
 */
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { STATES_A_RATE, tcsAsked, tcsProblem, type TcsChoices, type TcsPreview, type TcsQuestion, type TcsReason, type TcsState } from "@/lib/invoices/tcs";
import type { InvoiceDetail } from "@/lib/invoices/gst";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatPaise } from "@/lib/money/format";
import { Input, Select } from "@/components/ui/field";

interface Answered {
  /** What the server worked out for exactly what is on the form now; null while it is being asked, or where it refused. */
  worked: TcsPreview | null;
  /** Why there is no figure, in words: a box that cannot be read, or the server's refusal. */
  problem: string | null;
}

export interface TaxCollectedAnswer extends Answered {
  /** The tax itself: an issued invoice's own, or the server's answer for the form; null where there is none yet. */
  figure: { rateBps: number; basePaise: number; taxPaise: number } | null;
  /** What the buyer owes with the tax added, and its rounding. Null while that is not known, so no total is shown that leaves the tax out. */
  owed: { total: number; roundOff: number } | null;
}

/** The tax on the invoice on the form, and what the buyer then owes. An ISSUED invoice's are its stored figures and nothing is asked. */
export function useTaxCollected(state: TcsState, about: Omit<TcsQuestion, "tcs">, totals: { grand_total_paise: number; round_off_paise: number },
                                issued: InvoiceDetail | null): TaxCollectedAnswer {
  const answer = useAnswer(state, issued || !state.kind ? null : about);
  if (!state.kind) return { ...answer, figure: null, owed: { total: totals.grand_total_paise, roundOff: totals.round_off_paise } };
  if (issued) {
    return { ...answer, figure: { rateBps: issued.tcs_rate_bps ?? 0, basePaise: issued.tcs_base_paise ?? 0, taxPaise: issued.tcs_paise ?? 0 },
             owed: { total: issued.total_paise, roundOff: issued.round_off_paise ?? 0 } };
  }
  const { worked } = answer;
  return { ...answer, figure: worked && { rateBps: worked.rate_bps, basePaise: worked.base_paise, taxPaise: worked.tax_paise },
           owed: worked && { total: worked.total_paise, roundOff: worked.round_off_paise } };
}

/** Asks the server as the invoice is typed; `about` is null where nothing is to be asked. */
function useAnswer(state: TcsState, about: Omit<TcsQuestion, "tcs"> | null): Answered {
  const unread = about ? tcsProblem(state) : null;
  const tcs = about && !unread ? tcsAsked(state) : null;
  const waitsFor = about && tcs && !about.customer_id ? "Choose the customer, and the tax is worked out." : about && tcs && !about.payable_paise ? "Enter the lines, and the tax is worked out." : null;
  const question = about && tcs && !waitsFor ? JSON.stringify({ ...about, tcs } satisfies TcsQuestion) : null;
  const [answer, setAnswer] = useState<{ question: string } & Answered | null>(null);

  useEffect(() => {
    if (!question) return;
    let cancelled = false;
    const timer = setTimeout(async () => {
      let said: Answered;
      try {
        const res = await api.salesInvoices.tcsPreview(JSON.parse(question) as TcsQuestion);
        said = res.success && res.data ? { worked: res.data, problem: null } : { worked: null, problem: res.error ?? "The tax could not be worked out." };
      } catch (e) {
        said = { worked: null, problem: failureSentence(e, "The tax could not be worked out. It is worked out again when the invoice is saved.", "read") };
      }
      if (!cancelled) setAnswer({ question, ...said });
    }, 400);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [question]);

  if (unread || waitsFor) return { worked: null, problem: unread ?? waitsFor };
  return question && answer?.question === question ? { worked: answer.worked, problem: answer.problem } : { worked: null, problem: null };
}

const percent = (bps: number) => `${Number((bps / 100).toFixed(2))}%`;

export function TaxCollected({ state, onChange, answer, invoiceDate, locked }: {
  state: TcsState; onChange: (next: TcsState) => void; answer: TaxCollectedAnswer; invoiceDate: string; locked: boolean;
}) {
  const [choices, setChoices] = useState<{ on: string; said: TcsChoices | null; failed: string | null } | null>(null);
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await api.salesInvoices.tcsChoices(invoiceDate);
        if (!cancelled) setChoices({ on: invoiceDate, said: res.success ? res.data : null, failed: res.success ? null : res.error ?? "The kinds of sale could not be read." });
      } catch (e) {
        if (!cancelled) setChoices({ on: invoiceDate, said: null, failed: failureSentence(e, "The kinds of sale could not be read. Reopen the invoice to try again.", "read") });
      }
    })();
    return () => { cancelled = true; };
  }, [invoiceDate]);

  const kinds = choices?.said?.kinds ?? [];
  const chosen = kinds.find((k) => k.kind === state.kind);
  const allowed: readonly string[] = chosen?.reasons ?? [];
  const reasons = (choices?.said?.reasons ?? []).filter((r) => allowed.includes(r.reason) || r.reason === state.reason);
  const set = (change: Partial<TcsState>) => onChange({ ...state, ...change });
  const { figure } = answer;

  return (
    <div className="mt-3 grid grid-cols-1 gap-3 border-t border-ps-border pt-3 lg:grid-cols-3" data-tax-collected>
      <div className="lg:col-span-2">
        <label htmlFor="inv-tcs-kind" className="block text-xs font-medium text-ps-label mb-1">Collect income tax from the buyer (TCS)?</label>
        <Select id="inv-tcs-kind" value={state.kind} disabled={locked || (!kinds.length && !state.kind)} size="sm"
          onChange={(e) => onChange({ kind: e.target.value, part: "", reason: "", rate: "", certificateNo: "" })}>
          <option value="">No</option>
          {kinds.map((k) => <option key={k.kind} value={k.kind}>{k.label} ({percent(k.rate_bps)})</option>)}
          {state.kind && !chosen && <option value={state.kind}>{choices ? "A kind not offered on this date" : "Reading the kinds of sale…"}</option>}
        </Select>
        <p className="mt-1 text-3xs text-ps-hint">
          {locked ? "Fixed once issued." : choices?.failed ?? choices?.said?.not_offered_because ?? (chosen ? chosen.who_is_left_out : "Scrap, timber, liquor, minerals, motor vehicles above ₹10 lakh and a few others. Income-tax Act 2025, s.394.")}
        </p>
      </div>
      {state.kind && (
        <>
          <div>
            <label htmlFor="inv-tcs-part" className="block text-xs font-medium text-ps-label mb-1">Only part of this invoice? (₹)</label>
            <Input id="inv-tcs-part" type="text" inputMode="decimal" value={state.part} disabled={locked} size="sm" placeholder="Whole invoice"
              onChange={(e) => set({ part: e.target.value })} />
            <p className="mt-1 text-3xs text-ps-hint">With its GST. Leave empty where every line is of this kind.</p>
          </div>
          <div className="lg:col-span-2">
            <label htmlFor="inv-tcs-reason" className="block text-xs font-medium text-ps-label mb-1">A different rate?</label>
            <Select id="inv-tcs-reason" value={state.reason} disabled={locked} size="sm"
              onChange={(e) => set({ reason: e.target.value as TcsReason, rate: "", certificateNo: "" })}>
              <option value="">No, the ordinary rate</option>
              {reasons.map((r) => <option key={r.reason} value={r.reason}>{r.label}</option>)}
            </Select>
          </div>
          {STATES_A_RATE.includes(state.reason) && (
            <div>
              <label htmlFor="inv-tcs-rate" className="block text-xs font-medium text-ps-label mb-1">The rate it gives (%)</label>
              <Input id="inv-tcs-rate" type="text" inputMode="decimal" value={state.rate} disabled={locked} size="sm" onChange={(e) => set({ rate: e.target.value })} />
            </div>
          )}
          {state.reason === "A" && (
            <div>
              <label htmlFor="inv-tcs-certificate" className="block text-xs font-medium text-ps-label mb-1">Certificate number</label>
              <Input id="inv-tcs-certificate" type="text" value={state.certificateNo} disabled={locked} maxLength={15} size="sm" className="font-mono"
                onChange={(e) => set({ certificateNo: e.target.value.toUpperCase().replace(/\s/g, "") })} />
            </div>
          )}
          <div className="lg:col-span-3 text-xs" aria-live="polite">
            {figure
              ? <p className="text-ps-body">{percent(figure.rateBps)} on {formatPaise(figure.basePaise)} is <span className="font-semibold">{formatPaise(figure.taxPaise)}</span>. It is added to what the buyer owes.</p>
              : answer.problem ? <p className="text-state-attention">{answer.problem}</p> : !locked && <p className="text-ps-hint">Working out the tax…</p>}
            {answer.worked?.reason_label && answer.worked.reason === "C" && <p className="mt-1 text-state-attention">{answer.worked.reason_label}.</p>}
            {(answer.worked?.notes ?? []).map((n) => <p key={n} className="mt-1 text-ps-label">{n}</p>)}
          </div>
        </>
      )}
    </div>
  );
}

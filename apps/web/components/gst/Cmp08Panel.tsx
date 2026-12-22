"use client";

/**
 * FORM GST CMP-08 — a composition registration's quarterly statement under
 * CGST Act s.10 (GST-25).
 *
 * WHY IT LIVES ON THE REGISTRATION ROW AND NOWHERE ELSE
 *
 *   A composition registration files CMP-08 quarterly and GSTR-4 annually,
 *   never GSTR-1 or GSTR-3B (`other_return_form` already says so on this same
 *   row) — so offering this panel anywhere a return picker lives would put a
 *   form this registration must not file next to the one it must.
 *
 * IT DECIDES NOTHING. `domain/gst/composition.py` computes the four lines;
 * this fetches and renders. Row 1 (outward supplies) and row 2 (inward
 * reverse-charge supplies) are read from the SAME posted documents the
 * client's ordinary returns would read if it filed them — see
 * `services.gst_return_service.cmp08_statement`. Row 4 (interest) is the CA's
 * own figure: how late a payment actually was is not something this
 * computation can see.
 *
 * Rates are `[S]`-graded (`composition_rates_verified` says so on every
 * answer) — a caveat, never hidden, because a confident-looking rate that has
 * not been checked against Rule 7's own table is exactly the failure this
 * field exists to name.
 *
 * Prepare-only. Nothing here is transmitted or stored — CMP-08 has no row of
 * its own in this product, the same posture as the IFF panel beside it.
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
 */
import { useCallback, useState } from "react";
import { Loader2 } from "lucide-react";
import { api, type Cmp08Working } from "@/lib/api";
import { Callout, GapList } from "@/components/ui/callout";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, unreadableBoxesSentence } from "@/lib/money/rupeeInput";
import { objectOrNull } from "@/lib/api/shape";
import { istToday } from "@/lib/dateMath";

function todayPeriod(): string {
  const d = istToday();
  return `${String(d.getMonth() + 1).padStart(2, "0")}${d.getFullYear()}`;
}

function Cmp08LineRow({ label, line }: { label: string; line: Cmp08Working["outward_supplies"] }) {
  return (
    <tr className="border-b border-ps-border last:border-0">
      <td className="py-1.5 pr-3 text-ps-body">{label}</td>
      <td className="py-1.5 pr-3 text-right font-mono">{formatPaise(line.taxable_value_paise)}</td>
      <td className="py-1.5 pr-3 text-right font-mono">{formatPaise(line.igst_paise)}</td>
      <td className="py-1.5 pr-3 text-right font-mono">{formatPaise(line.cgst_paise)}</td>
      <td className="py-1.5 pr-3 text-right font-mono">{formatPaise(line.sgst_paise)}</td>
      <td className="py-1.5 text-right font-mono font-medium">{formatPaise(line.tax_paise)}</td>
    </tr>
  );
}

export function Cmp08Panel({ clientId, gstin }: { clientId: string; gstin: string }) {
  const [period, setPeriod] = useState(todayPeriod());
  const [interestInput, setInterestInput] = useState("");
  const [data, setData] = useState<Cmp08Working | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!clientId || !/^\d{6}$/.test(period)) return;
    // Interest that is typed and cannot be read is not nil interest: the statement would be prepared without it and say nothing (POST-A-571).
    const unreadable = unreadableBoxesSentence([["Interest", interestInput]]);
    if (unreadable) { setData(null); setError(unreadable.replace(" Nothing was sent.", " Nothing was prepared.")); return; }
    setLoading(true);
    setError(null);
    const interestPaise = paiseFromRupeeInput(interestInput) ?? 0;
    try {
      const res = await api.cmp08.compute(clientId, period, gstin, interestPaise);
      // objectOrNull, not a cast — a payload missing a field must not read as
      // present just because TypeScript was told it would be.
      setData(objectOrNull<Cmp08Working>(res.success ? res.data : null));
      if (!res.success) setError(res.error ?? "Couldn't prepare CMP-08.");
    } catch (e) {
      setData(null);
      setError(e instanceof Error ? e.message : "Couldn't prepare CMP-08.");
    } finally {
      setLoading(false);
    }
  }, [clientId, gstin, period, interestInput]);

  return (
    <div className="mt-2 border border-ps-border rounded-lg p-3 space-y-3 bg-ps-bg/40">
      <div>
        <h5 className="text-xs font-semibold text-ps-ink">Prepare FORM GST CMP-08</h5>
        <p className="text-3xs text-ps-hint mt-0.5">
          CGST Act s.10, Rule 62 — the quarterly self-assessed statement a
          composition dealer pays with, in lieu of GSTR-1 and GSTR-3B.
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-2">
        <label className="text-2xs">
          <span className="block text-ps-body font-medium mb-1">Any month of the quarter</span>
          <input value={period} inputMode="numeric" placeholder="MMYYYY"
            onChange={(e) => { setPeriod(e.target.value.replace(/\D/g, "").slice(0, 6)); setData(null); }}
            className="px-2 py-1 border border-ps-border rounded w-24 font-mono" />
        </label>
        <label className="text-2xs">
          <span className="block text-ps-body font-medium mb-1">Interest paid, if any (₹)</span>
          <input value={interestInput} inputMode="decimal" placeholder="0"
            onChange={(e) => setInterestInput(e.target.value)}
            className="px-2 py-1 border border-ps-border rounded w-28" />
        </label>
        <button onClick={load} disabled={loading || !/^\d{6}$/.test(period)}
          className="text-2xs px-3 py-1.5 rounded-lg font-medium text-brand-dark bg-gold hover:bg-gold-hover disabled:opacity-40 inline-flex items-center gap-1.5">
          {loading && <Loader2 size={11} className="animate-spin" />}
          Compute
        </button>
      </div>

      {error && (
        <Callout tone="problem" title="Couldn't prepare CMP-08">{error}</Callout>
      )}

      {data && (
        <div className="space-y-2">
          <p className="text-2xs text-ps-hint">
            {data.quarter} · {data.financial_year} · {gstin}
          </p>

          {!data.composition_rates_verified && (
            <Callout tone="note" title="State half of the rate not checked">
              {data.composition_rates_note ??
                "The central half of the rate is read off Rule 7 of the CGST Rules; the State half is not held here and is taken at the same rate. Check it against the State's rules."}
            </Callout>
          )}

          <GapList gaps={data.gaps} tone="attention" title="Cannot be computed in full" />

          {data.late_fee_note && <p className="text-2xs text-ps-hint">{data.late_fee_note}</p>}

          <div className="overflow-x-auto">
            <table className="w-full text-2xs">
              <thead>
                <tr className="text-ps-label text-left border-b border-ps-border bg-ps-bg">
                  <th className="py-1.5 pr-3 font-semibold">Row</th>
                  <th className="py-1.5 pr-3 font-semibold text-right">Taxable value</th>
                  <th className="py-1.5 pr-3 font-semibold text-right">IGST</th>
                  <th className="py-1.5 pr-3 font-semibold text-right">CGST</th>
                  <th className="py-1.5 pr-3 font-semibold text-right">SGST</th>
                  <th className="py-1.5 font-semibold text-right">Tax</th>
                </tr>
              </thead>
              <tbody>
                <Cmp08LineRow label="1. Outward supplies (incl. exempt)" line={data.outward_supplies} />
                <Cmp08LineRow label="2. Inward supplies under reverse charge" line={data.inward_rcm_supplies} />
                <Cmp08LineRow label="3. Tax payable (1 + 2)" line={data.tax_paid} />
              </tbody>
            </table>
          </div>

          {data.outward_rows && (
            // FORM GST CMP-08 from 1 November 2026 (POST-A-748): row 1 above is split by value into goods and services, and the
            // e-commerce row is said to be unread. The figures and the sentences are the server's.
            <div className="border border-ps-border rounded-lg p-3 space-y-1.5" aria-label="Outward rows from 1 November 2026">
              <p className="text-2xs font-semibold text-ps-body">Row 1 as the form has it from 1 November 2026</p>
              <div className="ps-table-scroll">
                <table className="w-full text-2xs">
                  <tbody>
                    <tr><td className="py-1 pr-3 text-ps-body">1. Outward supplies of goods (incl. exempt)</td>
                      <td className="py-1 text-right font-mono">{formatPaise(data.outward_rows.goods_paise)}</td></tr>
                    <tr><td className="py-1 pr-3 text-ps-body">1(a). Outward supplies of services (incl. exempt), not through an operator under s.9(5)</td>
                      <td className="py-1 text-right font-mono">{formatPaise(data.outward_rows.services_paise)}</td></tr>
                    <tr><td className="py-1 pr-3 text-ps-body">1(b). Services through an e-commerce operator who pays the tax under s.9(5)</td>
                      <td className="py-1 text-right font-mono">
                        {data.outward_rows.services_through_an_operator_paise === null ? "not read" : formatPaise(data.outward_rows.services_through_an_operator_paise)}
                      </td></tr>
                    {data.outward_rows.unclassified_paise !== 0 && (
                      <tr><td className="py-1 pr-3 text-state-attention">Not told goods or services</td>
                        <td className="py-1 text-right font-mono text-state-attention">{formatPaise(data.outward_rows.unclassified_paise)}</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
              {data.outward_rows.notes.map((n, i) => <p key={i} className="text-2xs text-ps-label">{n}</p>)}
            </div>
          )}

          <p className="text-2xs text-ps-body">
            4. Interest paid, if any: <span className="font-mono font-medium">{formatPaise(data.interest_paise)}</span>
          </p>
        </div>
      )}
    </div>
  );
}

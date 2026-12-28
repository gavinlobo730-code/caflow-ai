"use client";

/**
 * The TDS on what a payment pays before any bill, drawn under the payment form (POST-B-136): the tax, what the supplier is sent, and what leaves the bank, all
 * the server's own figures. Nothing is drawn where no part of the payment is an advance that a section reaches.
 */
import type { ReactNode } from "react";
import type { AdvanceTaxState } from "@/lib/purchases/advanceTax";
import { formatMoney } from "@/lib/services/formatting";
import { fmt } from "@/components/purchases/purchasesShared";

export function AdvanceTaxPanel({ tax, rateFields }: { tax: AdvanceTaxState; rateFields: ReactNode }) {
  const { data, error, loading } = tax;
  const charged = !!data?.tds_section;
  if (!charged && !error && !rateFields) return null;
  const foreign = !!data && data.currency !== "INR";
  const own = (minor: number) => (data && foreign ? formatMoney(minor, data.currency, data.minor_unit) : fmt(minor));
  return (
    <section aria-label="TDS on this payment" className="border border-ps-border rounded-lg p-3 space-y-2 text-xs">
      <p className="font-semibold text-ps-body">TDS on what is paid before a bill{loading ? " …" : ""}</p>
      {error && <p role="alert" className="text-2xs text-state-problem bg-state-problem-surface rounded px-2 py-1.5">{error}</p>}
      {!error && data && charged && (
        <dl className="space-y-1">
          <Figure label="Paid in advance" value={own(data.advance)} />
          <Figure label={`TDS §${data.tds_section} @ ${((data.tds_rate_bps ?? 0) / 100).toFixed(2)}%`}
            value={foreign ? `${fmt(data.tds_paise)} (${own(data.withheld)})` : fmt(data.tds_paise)} />
          <Figure label="The supplier receives" value={own(data.supplier_receives)} strong />
          {foreign && <Figure label="Leaves the bank, at the cash exchange rate" value={fmt(data.leaves_bank_paise)} />}
        </dl>
      )}
      {rateFields}
      {!error && data && charged && data.why && <p className="text-3xs text-ps-hint">{data.why}</p>}
    </section>
  );
}

function Figure({ label, value, strong = false }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-ps-label">{label}</dt>
      <dd className={`tabular-nums text-right ${strong ? "font-semibold text-ps-ink" : "text-ps-body"}`}>{value}</dd>
    </div>
  );
}

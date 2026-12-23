"use client";

/**
 * SUPPLIERS PUTTING CREDIT AT RISK, ACROSS THE PRACTICE'S CLIENTS (POST-B-105).
 *
 * One row for each supplier, with the clients affected and the input tax credit at risk: bills the supplier has not filed, bills filed for
 * less than the bill, and the months a member recorded their GSTR-3B as not filed. Every figure is the server's sum over the clients this
 * member may see, and the page says how each is counted and how many of those clients had a GSTR-2B to count from. It changes nothing:
 * the bills are chased from the client's own GSTR-2B reconciliation, which each client's name opens.
 */
import { Fragment, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ChevronDown, ChevronRight } from "lucide-react";
import { Callout } from "@/components/ui/callout";
import { PageHeader } from "@/components/ui/page-header";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { api, type SupplierAtRisk, type SupplierReliability } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { formatPaise } from "@/lib/money/format";

const many = (n: number, one: string, more = `${one}s`) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : more}`;

/** What a supplier did, in the figures the server counted; a zero is left out because nothing of that kind was found. */
function reasons(s: { unfiled_count: number; unfiled_paise: number; short_count: number; short_paise: number; unpaid_months: number; unpaid_paise: number }): string[] {
  return [
    s.unfiled_count > 0 ? `${many(s.unfiled_count, "bill")} not filed, ${formatPaise(s.unfiled_paise)}` : "",
    s.short_count > 0 ? `${many(s.short_count, "bill")} filed for less, ${formatPaise(s.short_paise)} short` : "",
    s.unpaid_months > 0 ? `GSTR-3B not filed for ${many(s.unpaid_months, "month")}, ${formatPaise(s.unpaid_paise)}` : "",
  ].filter(Boolean);
}

export default function SuppliersAtRiskPage() {
  const [years] = useState(() => financialYearChoicesAround());
  const [year, setYear] = useState(() => years[0] ?? "");
  const [view, setView] = useState<SupplierReliability | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  const load = useCallback(async (fy: string, wanted: () => boolean) => {
    setView(null); setError(null); setOpen(null);
    try {
      const res = await api.itcReversals.supplierReliability(fy);
      if (!wanted()) return;
      if (!res.success || !res.data) throw new Error(res.error ?? "The suppliers could not be read.");
      setView(objectWithLists<SupplierReliability>(res.data, "suppliers", "how_it_is_counted"));
    } catch (e) {
      if (wanted()) setError(failureSentence(e, "The suppliers could not be read.", "read"));
    }
  }, []);
  useEffect(() => {
    let live = true;
    if (year) void load(year, () => live);
    return () => { live = false; };
  }, [year, load]);

  return (
    <div className="p-4 sm:p-6 space-y-5">
      <PageHeader title="Suppliers putting credit at risk" subtitle="Input tax credit your clients may lose because of what a supplier did not file, added up across the clients you work on." />
      <label className="inline-flex items-center gap-2 text-sm text-ps-label">Bills of
        <select value={year} onChange={(e) => setYear(e.target.value)} className="border border-ps-border rounded-lg px-2 py-1.5 text-sm text-ps-ink bg-white">
          {years.map((y) => <option key={y} value={y}>FY {y}</option>)}
        </select>
      </label>

      {error && <Callout tone="problem">{error}</Callout>}
      {!view && !error && <LoadingRegion label="Adding up the suppliers"><SkeletonText lines={6} /></LoadingRegion>}
      {view && (
        <>
          <p className="text-sm text-ps-body">
            {view.clients_reconciled === 0
              ? `None of your ${many(view.clients_in_scope, "client")} has a GSTR-2B reconciled for this year, so there is nothing to count from yet. Upload one from a client's GST tab.`
              : <>{many(view.supplier_count, "supplier")} with <strong className="tabular-nums">{formatPaise(view.at_risk_paise)}</strong> of credit at risk. A GSTR-2B has been reconciled in this year for {view.clients_reconciled} of {many(view.clients_in_scope, "client")}{view.scoped ? " you are assigned to" : ""}.</>}
          </p>
          {view.no_gstin.bill_count > 0 && (
            <Callout tone="attention">{many(view.no_gstin.bill_count, "more bill")} with {formatPaise(view.no_gstin.credit_paise)} of credit not filed: the bill carries no GSTIN for the supplier, so it cannot be put to one. Add the GSTIN on the client&apos;s supplier list.</Callout>
          )}
          {view.suppliers.length > 0 && (
            <section className="bg-white border border-ps-border rounded-xl shadow-sm overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-ps-label bg-ps-bg">
                  <tr>
                    <th className="px-4 py-2 font-medium">Supplier</th>
                    <th className="px-4 py-2 font-medium max-sm:hidden">What they did</th>
                    <th className="px-4 py-2 font-medium text-right max-sm:hidden">Clients</th>
                    <th className="px-4 py-2 font-medium text-right">Credit at risk</th>
                  </tr>
                </thead>
                <tbody>
                  {view.suppliers.map((s) => <SupplierRow key={s.supplier_gstin} supplier={s} shown={open === s.supplier_gstin}
                    onToggle={() => setOpen(open === s.supplier_gstin ? null : s.supplier_gstin)} />)}
                </tbody>
              </table>
            </section>
          )}
          {view.list_is_cut && <p className="text-xs text-ps-label">The first {view.shown} suppliers are listed, the largest credit at risk first. The total above counts all {many(view.supplier_count, "supplier")}.</p>}
          <section className="text-xs text-ps-label space-y-1">
            <h2 className="font-medium text-ps-body">How it is counted</h2>
            <ul className="list-disc pl-4 space-y-0.5">{view.how_it_is_counted.map((h) => <li key={h}>{h}</li>)}</ul>
          </section>
        </>
      )}
    </div>
  );
}

function SupplierRow({ supplier: s, shown, onToggle }: { supplier: SupplierAtRisk; shown: boolean; onToggle: () => void }) {
  const did = reasons(s);
  return (
    <Fragment>
      <tr className="border-t border-ps-border align-top">
        <td className="px-4 py-2.5">
          <button type="button" aria-expanded={shown} onClick={onToggle} className="flex items-start gap-1 text-left text-ps-ink hover:text-link">
            {shown ? <ChevronDown size={14} className="mt-0.5 shrink-0" /> : <ChevronRight size={14} className="mt-0.5 shrink-0" />}
            <span className="break-words">{s.supplier_name ?? "Name not recorded"}<span className="block font-mono text-2xs text-ps-hint">{s.supplier_gstin}</span></span>
          </button>
          <ul className="sm:hidden mt-1 pl-5 text-xs text-ps-label">{did.map((d) => <li key={d}>{d}</li>)}<li>{many(s.client_count, "client")}</li></ul>
        </td>
        <td className="px-4 py-2.5 text-xs text-ps-body max-sm:hidden">
          <ul>{did.map((d) => <li key={d}>{d}</li>)}</ul>
          {s.furnished_later_count > 0 && <p className="text-ps-hint">{many(s.furnished_later_count, "bill")} filed in a later month, not counted here</p>}
        </td>
        <td className="px-4 py-2.5 text-right tabular-nums max-sm:hidden">{s.client_count}</td>
        <td className="px-4 py-2.5 text-right tabular-nums font-medium">{formatPaise(s.at_risk_paise)}</td>
      </tr>
      {shown && (
        <tr className="bg-ps-bg">
          <td colSpan={4} className="px-4 py-3">
            <ul className="space-y-1.5 text-xs">
              {(s.clients ?? []).map((c) => (
                <li key={c.client_id} className="flex flex-wrap items-baseline justify-between gap-x-4">
                  <span><Link href={`/clients/${c.client_id}/compliance/gst?tab=gstr2b`} className="text-link hover:text-link-hover underline">{c.client_name}</Link>
                    <span className="block text-ps-label">{reasons(c).join("; ")}</span></span>
                  <span className="tabular-nums text-ps-ink">{formatPaise(c.at_risk_paise)}</span>
                </li>
              ))}
            </ul>
          </td>
        </tr>
      )}
    </Fragment>
  );
}

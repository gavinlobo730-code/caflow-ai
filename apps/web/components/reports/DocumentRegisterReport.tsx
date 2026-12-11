"use client";

import { useEffect, useState } from "react";
import { api, type DocumentRegister, type DocumentRegisterRow } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatPaise } from "@/lib/money/format";
import { formatMonthYear } from "@/lib/dates/format";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { Callout } from "@/components/ui/callout";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

/** A client's sales register (its invoices) or purchase register (its bills) for a financial year: by month or by customer or
 *  supplier, with the year's totals. Every figure, every total and the sentence saying which documents are in it are the
 *  server's (`public.document_register`, migration 820); nothing here adds up or writes. */
export default function DocumentRegisterReport({ clientId, kind, financialYear, onFinancialYearChange }: {
  clientId: string;
  kind: "sales" | "purchases";
  financialYear: string;
  onFinancialYearChange: (fy: string) => void;
}) {
  const [view, setView] = useState<"month" | "party">("month");
  const [register, setRegister] = useState<DocumentRegister | null>(null);
  const [error, setError] = useState<string | null>(null);
  const partyWord = kind === "sales" ? "customer" : "supplier";

  useEffect(() => {
    let live = true;
    setRegister(null); setError(null);
    api.accounting.documentRegister(kind, clientId, financialYear)
      .then((res) => {
        if (!live) return;
        const data = objectOrNull<DocumentRegister>(res.data);
        // The year's totals are the register's own line: an answer without them is not a register, and is said, never drawn
        // as nils.
        const totals = objectOrNull<DocumentRegisterRow>(data?.totals);
        if (!res.success || !data || !totals) { setError(res.error || "The register could not be read."); return; }
        setRegister({ ...data, totals, by_month: arrayOrEmpty(data.by_month), by_party: arrayOrEmpty(data.by_party) });
      })
      .catch((e) => { if (live) setError(e instanceof Error ? e.message : "The register could not be read."); });
    return () => { live = false; };
  }, [clientId, kind, financialYear]);

  // A year with no cess shows no Cess column: a column of nils is width the totals need on a laptop.
  const showCess = (register?.totals?.cess_paise ?? 0) !== 0;
  const rows: { key: string; label: string; figures: DocumentRegisterRow }[] = !register ? []
    : view === "month"
      ? register.by_month.map((m) => ({ key: m.month, label: formatMonthYear(`${m.month}-01`), figures: m }))
      : register.by_party.map((p) => ({ key: p.party_id ?? "none", label: p.party_name ?? `No ${partyWord} named`, figures: p }));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <FinancialYearPicker value={financialYear} onChange={onFinancialYearChange}
          ariaLabel={`${kind === "sales" ? "Sales" : "Purchase"} register financial year`} />
        <div role="group" aria-label="Show the register" className="flex rounded border border-ps-border overflow-hidden text-xs">
          <button type="button" aria-pressed={view === "month"} onClick={() => setView("month")}
            className={`px-3 py-1 font-medium transition-colors ${view === "month" ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>By month</button>
          <button type="button" aria-pressed={view === "party"} onClick={() => setView("party")}
            className={`px-3 py-1 font-medium border-l border-ps-border transition-colors ${view === "party" ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>
            By {partyWord}
          </button>
        </div>
      </div>

      {error ? (
        <Callout tone="problem">{error}</Callout>
      ) : !register ? (
        <LoadingRegion label="Adding up the register"><SkeletonText lines={4} /></LoadingRegion>
      ) : (
        <>
          <p className="text-xs text-ps-label">{register.covers}</p>
          {rows.length === 0 ? (
            <p className="rounded-xl border border-ps-border bg-white px-5 py-10 text-center text-sm text-ps-label">
              No {kind === "sales" ? "invoice" : "bill"} is in the register for FY {register.financial_year}.
            </p>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
              <table className="w-full text-sm">
                <thead>
                  <tr className="bg-ps-bg text-left text-xs font-medium text-ps-label">
                    <th className="px-3 py-2.5">{view === "month" ? "Month" : partyWord[0].toUpperCase() + partyWord.slice(1)}</th>
                    <th className="px-3 py-2.5 text-right max-sm:hidden">{kind === "sales" ? "Invoices" : "Bills"}</th>
                    <th className="px-3 py-2.5 text-right max-sm:hidden">Taxable value</th>
                    <th className="px-3 py-2.5 text-right max-sm:hidden">CGST</th>
                    <th className="px-3 py-2.5 text-right max-sm:hidden">SGST</th>
                    <th className="px-3 py-2.5 text-right max-sm:hidden">IGST</th>
                    {showCess && <th className="px-3 py-2.5 text-right max-sm:hidden">Cess</th>}
                    <th className="px-3 py-2.5 text-right">Total</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ps-border">
                  {rows.map((r) => <FigureRow key={r.key} label={r.label} f={r.figures} showCess={showCess} />)}
                </tbody>
                <tfoot className="border-t border-ps-border-strong bg-ps-bg font-semibold">
                  <FigureRow label={`FY ${register.financial_year}`} f={register.totals} showCess={showCess} />
                </tfoot>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function FigureRow({ label, f, showCess }: { label: string; f: DocumentRegisterRow; showCess: boolean }) {
  return (
    <tr>
      <td className="px-3 py-2.5 text-ps-ink whitespace-nowrap">{label}</td>
      <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap max-sm:hidden">{f.documents}</td>
      <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap max-sm:hidden">{formatPaise(f.taxable_paise)}</td>
      <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap max-sm:hidden">{formatPaise(f.cgst_paise)}</td>
      <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap max-sm:hidden">{formatPaise(f.sgst_paise)}</td>
      <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap max-sm:hidden">{formatPaise(f.igst_paise)}</td>
      {showCess && <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap max-sm:hidden">{formatPaise(f.cess_paise)}</td>}
      <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap text-ps-ink">
        {formatPaise(f.total_paise)}
        {/* On a phone the taxable value's column is hidden, so it is said under the total. */}
        <span className="block text-2xs font-normal text-ps-hint sm:hidden">Taxable {formatPaise(f.taxable_paise)}</span>
      </td>
    </tr>
  );
}

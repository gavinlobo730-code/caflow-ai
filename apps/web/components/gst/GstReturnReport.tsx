"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  FilingHistoryTab, GSTR1Tab, GSTR3BTab, GSTR9Tab, GstReadOnly, apiFetch, rupees,
} from "@/components/gst/GstWorkspace";
import { buildMonthOptions } from "@/lib/gst/filingPeriod";
import { reconStatusLabel, savedReconciliationBreakdown, supplierLines } from "@/lib/gst/recon2bBuckets";
import { formatDate, formatDateTime } from "@/lib/dates/format";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import { Select } from "@/components/ui/field";

/**
 * A client's GST returns read inside Reports (the owner's rule of 11-12-2026, IST: every report opens inside Reports to be
 * read, and is approved, filed or worked in its own section). Each is the GST screen's own tab, from the same code, under
 * GstReadOnly, so nothing on it writes; one line above it says where it is worked. The GSTR-2B reconciliation is the one
 * exception: its tab on the GST screen is the upload that makes one, so here it is the reconciliation saved for a month.
 */
export type GstReturnReportKind = "gstr1" | "gstr3b" | "gstr2b" | "gstr9" | "history";

const WORKED: Record<GstReturnReportKind, { tab: string; before: string; link: string }> = {
  gstr1: { tab: "gstr1", before: "To compute a GSTR-1, approve it or record its filing,", link: "open it in Compliance → GST" },
  gstr3b: { tab: "gstr3b", before: "To compute a GSTR-3B, approve it or record its filing,", link: "open it in Compliance → GST" },
  gstr2b: { tab: "gstr2b", before: "To reconcile a new GSTR-2B file,", link: "open Compliance → GST" },
  gstr9: { tab: "gstr9", before: "To work on the annual return,", link: "open it in Compliance → GST" },
  history: { tab: "history", before: "A filing is recorded on its return:", link: "open Compliance → GST" },
};

export default function GstReturnReport({ clientId, kind }: { clientId: string; kind: GstReturnReportKind }) {
  const worked = WORKED[kind];
  return (
    <div className="space-y-4">
      <p className="rounded-lg border border-ps-border bg-ps-bg px-3 py-2 text-xs text-ps-label">
        Read only. {worked.before}{" "}
        <Link href={`/clients/${clientId}/compliance/gst?tab=${worked.tab}`} className="text-link underline hover:text-link-hover">
          {worked.link}
        </Link>.
      </p>
      <GstReadOnly.Provider value={true}>
        {kind === "gstr1" && <GSTR1Tab clientId={clientId} />}
        {kind === "gstr3b" && <GSTR3BTab clientId={clientId} />}
        {kind === "gstr9" && <GSTR9Tab clientId={clientId} />}
        {kind === "history" && <FilingHistoryTab clientId={clientId} />}
        {kind === "gstr2b" && <SavedGstr2bReconciliation clientId={clientId} />}
      </GstReadOnly.Provider>
    </div>
  );
}

/** One document of a saved reconciliation (gstr2a_records, migrations 028 and 340). */
interface Saved2BRecord {
  id?: string;
  supplier_gstin?: string | null;
  supplier_trade_name?: string | null;
  supplier_name?: string | null;
  invoice_number?: string | null;
  invoice_date?: string | null;
  taxable_value_paise?: number | null;
  igst_paise?: number | null;
  cgst_paise?: number | null;
  sgst_paise?: number | null;
  cess_paise?: number | null;
  match_status?: string | null;
}

interface Saved2B {
  reconciled?: boolean;
  reconciled_at?: string | null;
  record_count?: number;
  by_status?: Record<string, number>;
  records?: unknown;
}

/** "2026-05" (the month list's value) as the portal's MMYYYY ("052026"). */
function portalPeriod(value: string): string {
  return `${value.slice(5, 7)}${value.slice(0, 4)}`;
}

/** What the last GSTR-2B reconciliation found for a month, read only: the month is chosen, nothing is uploaded. */
function SavedGstr2bReconciliation({ clientId }: { clientId: string }) {
  const months = useMemo(() => buildMonthOptions(), []);
  const [month, setMonth] = useState(months[months.length - 1]?.value ?? "");
  const [saved, setSaved] = useState<Saved2B | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!month) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    apiFetch(`/api/gst-workspace/gstr2b/reconciliation?client_id=${encodeURIComponent(clientId)}&period=${encodeURIComponent(portalPeriod(month))}`)
      .then((r) => {
        if (cancelled) return;
        if (r.success) setSaved(objectOrNull<Saved2B>(r.data));
        else { setSaved(null); setError(r.error ?? "The saved reconciliation could not be read."); }
      })
      .catch((e: unknown) => {
        if (!cancelled) { setSaved(null); setError(e instanceof Error ? e.message : "The saved reconciliation could not be read."); }
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [clientId, month]);

  const records = arrayOrEmpty<Saved2BRecord>(saved?.records);
  const tax = (r: Saved2BRecord) => (r.igst_paise ?? 0) + (r.cgst_paise ?? 0) + (r.sgst_paise ?? 0) + (r.cess_paise ?? 0);

  const list = useList(records, {
    supplier: (r) => `${r.supplier_trade_name ?? r.supplier_name ?? ""} ${r.supplier_gstin ?? ""}`.trim(),
    document: (r) => r.invoice_number,
    date: (r) => r.invoice_date,
    taxable: (r) => r.taxable_value_paise,
    tax: (r) => tax(r),
    found: (r) => reconStatusLabel(r.match_status ?? ""),
  });
  return (
    <div className="space-y-3">
      <label className="flex flex-wrap items-center gap-2 text-xs text-ps-label">
        Month
        <Select value={month} onChange={(e) => setMonth(e.target.value)}
          size="sm" className="text-ps-body w-auto">
          {months.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
        </Select>
      </label>
      {loading ? (
        <LoadingRegion label="Reading the saved reconciliation"><SkeletonText lines={4} /></LoadingRegion>
      ) : error ? (
        <p role="alert" className="text-sm text-state-problem">{error}</p>
      ) : !saved?.reconciled ? (
        <p role="status" className="text-sm text-ps-label">
          No GSTR-2B has been reconciled for this month. A reconciliation is made by uploading the month&apos;s GSTR-2B file in
          Compliance → GST.
        </p>
      ) : (
        <>
          <p className="text-xs text-ps-label">
            Reconciled {formatDateTime(saved.reconciled_at ?? null)}: {saved.record_count ?? records.length} document(s)
            {savedReconciliationBreakdown(saved.by_status) ? ` — ${savedReconciliationBreakdown(saved.by_status)}` : ""}.
          </p>
          <ListSearch list={list} label="Search the documents of this reconciliation" of={clientId} className="px-0 pt-0" />
          <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
            <table className="w-full text-xs">
              <thead className="bg-ps-bg text-ps-label">
                <tr>
                  <SortTh list={list} by="supplier" className="px-3 py-2 text-left font-semibold">Supplier</SortTh>
                  <SortTh list={list} by="document" className="px-3 py-2 text-left font-semibold">Document</SortTh>
                  <SortTh list={list} by="date" className="px-3 py-2 text-left font-semibold">Date</SortTh>
                  <SortTh list={list} by="taxable" className="px-3 py-2 text-right font-semibold">Taxable</SortTh>
                  <SortTh list={list} by="tax" className="px-3 py-2 text-right font-semibold">Tax</SortTh>
                  <SortTh list={list} by="found" className="px-3 py-2 text-left font-semibold">Found</SortTh>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {list.rows.map((r, i) => {
                  const who = supplierLines(r.supplier_trade_name ?? r.supplier_name, r.supplier_gstin);
                  return (
                    <tr key={r.id ?? i}>
                      <td className="px-3 py-2 text-ps-ink">
                        {who.primary}
                        {who.secondary && <span className="block font-mono text-3xs text-ps-hint">{who.secondary}</span>}
                      </td>
                      <td className="px-3 py-2 font-mono">{r.invoice_number ?? "—"}</td>
                      <td className="px-3 py-2">{formatDate(r.invoice_date ?? null)}</td>
                      <td className="px-3 py-2 text-right font-mono">{rupees(r.taxable_value_paise ?? 0)}</td>
                      <td className="px-3 py-2 text-right font-mono">{rupees(tax(r))}</td>
                      <td className="px-3 py-2">{reconStatusLabel(r.match_status ?? "")}</td>
                    </tr>
                  );
                })}

                <NoMatchRow list={list} span={6} />
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

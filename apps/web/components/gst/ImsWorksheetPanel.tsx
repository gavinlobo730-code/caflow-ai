"use client";

/**
 * The IMS worksheet (POST-B-092): for each supplier document in this month's reconciled GSTR-2B, the server's suggestion for the
 * Invoice Management System on the GST portal (accept, or keep pending) and why. Prepare-only: PracticeSync does not act on IMS,
 * never suggests a rejection by itself, and states no IMS date or deadline. The CA decides and acts on the portal.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type ImsWorksheet } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatPaise } from "@/lib/services/formatting";
import { formatDate } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { LoadingRegion, Skeleton } from "@/components/ui/skeleton";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

export function ImsWorksheetPanel({ clientId, period, gstin }: { clientId: string; period: string; gstin: string | null }) {
  const [sheet, setSheet] = useState<ImsWorksheet | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const ticket = useRef(0);

  const load = useCallback(async () => {
    const mine = ++ticket.current;
    setError("");
    try {
      const res = await api.gstWorkspace.imsWorksheet(clientId, period, gstin);
      if (mine !== ticket.current) return;
      if (!res?.success) throw new Error(res?.error ?? "The IMS worksheet did not load.");
      const data = objectOrNull<ImsWorksheet>(res.data);
      setSheet(data ? { ...data, rows: arrayOrEmpty(data.rows) } : null);
    } catch (e) {
      if (mine !== ticket.current) return;
      setSheet(null);
      setError(e instanceof Error ? e.message : "The IMS worksheet did not load.");
    }
  }, [clientId, period, gstin]);

  useEffect(() => { setSheet(null); load(); }, [load]);

  async function download() {
    if (busy) return;
    setBusy(true); setError("");
    try { await api.gstWorkspace.downloadImsWorksheet(clientId, period, gstin); }
    catch (e) { setError(e instanceof Error ? e.message : "The worksheet did not download."); }
    finally { setBusy(false); }
  }

  const list = useList(sheet?.rows ?? [], {
    supplier: (r) => `${r.supplier_name ?? ""} ${r.supplier_gstin ?? ""}`.trim(),
    document: (r) => r.document_number,
    tax: (r) => r.tax_paise,
    suggestion: (r) => r.suggestion,
    why: (r) => r.reason,
  });
  return (
    <div className="border border-ps-border rounded-lg p-4">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div className="min-w-0">
          <p className="text-sm font-medium text-ps-body">IMS worksheet</p>
          <p className="text-xs text-ps-label mt-0.5 max-w-[70ch]">{sheet?.what_this_is ?? "Suggestions for the Invoice Management System, read from this month's reconciliation."}</p>
        </div>
        <Button type="button" size="sm" variant="outline" disabled={busy || !sheet?.reconciled} onClick={download}>
          Download the worksheet
        </Button>
      </div>
      {error && <p role="alert" className="mt-2 text-xs text-state-problem">{error}</p>}
      {sheet === null && !error ? (
        <LoadingRegion label="Loading the IMS worksheet" noticeClassName="mt-2">
          <Skeleton className="mt-2 h-12 w-full" />
        </LoadingRegion>
      ) : sheet && !sheet.reconciled ? (
        <p className="mt-2 text-xs text-ps-label">This month has not been reconciled yet, so there is nothing to suggest.</p>
      ) : sheet && (sheet.rows ?? []).length === 0 ? (
        <p className="mt-2 text-xs text-ps-label">This month&apos;s GSTR-2B carries no supplier document.</p>
      ) : sheet ? (
        <>
          <p className="mt-2 text-xs text-ps-body">
            {sheet.counts?.accept ?? 0} to accept · {sheet.counts?.pending ?? 0} to keep pending until the reason is settled
          </p>
          <ListSearch list={list} label="Search the documents to act on in the IMS" of={clientId} file={false} className="px-0 pt-0" />
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                  <SortTh list={list} by="supplier" className="py-1.5 pr-3 font-medium">Supplier</SortTh>
                  <SortTh list={list} by="document" className="py-1.5 pr-3 font-medium">Document</SortTh>
                  <SortTh list={list} by="tax" className="py-1.5 pr-3 font-medium text-right">Tax</SortTh>
                  <SortTh list={list} by="suggestion" className="py-1.5 pr-3 font-medium">Suggestion</SortTh>
                  <th className="py-1.5 font-medium">Why</th>
                </tr>
              </thead>
              <tbody>
                {list.rows.map((r) => (
                  <tr key={r.record_id} className="border-b border-ps-border/60 align-top">
                    <td className="py-1.5 pr-3 text-ps-body">{r.supplier_name || r.supplier_gstin}</td>
                    <td className="py-1.5 pr-3 text-ps-body">{r.document_number}{r.document_date ? ` · ${formatDate(r.document_date)}` : ""}</td>
                    <td className="py-1.5 pr-3 text-right font-mono">{formatPaise(r.tax_paise)}</td>
                    <td className={`py-1.5 pr-3 font-medium ${r.suggestion === "accept" ? "text-state-ready" : "text-ps-ink"}`}>
                      {r.suggestion === "accept" ? "Accept" : "Keep pending"}
                    </td>
                    <td className="py-1.5 text-ps-label">{r.reason}</td>
                  </tr>
                ))}

                <NoMatchRow list={list} span={5} />
              </tbody>
            </table>
          </div>
        </>
      ) : null}
    </div>
  );
}

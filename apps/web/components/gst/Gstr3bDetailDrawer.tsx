"use client";

import { useEffect, useState } from "react";
import { Drawer } from "@/components/ui/drawer";
import { TableSkeleton } from "@/components/ui/skeleton";
import { downloadCsv, toCsvRows } from "@/lib/export/csv";
import { failureSentence } from "@/lib/api/failureSentence";
import { apiFetch, rupees } from "@/components/gst/GstWorkspace";

// Moved out of the client GST screen unchanged on 11-12-2026 (IST), when the screen became a component Reports can draw
// a return from, so that file does not grow.

/**
 * The documents behind one GSTR-3B figure — the detail half of the return.
 *
 * WHY IT SHOWS THE DETAIL'S OWN TOTAL NEXT TO THE SUMMARY'S
 *   A detail report that disagrees with the summary above it is worse than no
 *   detail report: it turns one trusted figure into two untrusted ones. The
 *   endpoint reuses the return's own document fetchers and returns its own
 *   sum, and this prints both side by side. If they ever drift it is visible
 *   here rather than discovered at a notice.
 */
export function GSTR3BDetailDrawer({
  clientId, period, gstin, line, label, expectedPaise, onClose,
}: {
  clientId: string; period: string;
  /** Which registration's return the figure belongs to (GST-17). The detail
   *  resolves that registration's own filing frequency — a QRMP second
   *  registration is a quarter even where the primary is a month. */
  gstin?: string;
  line: string; label: string;
  expectedPaise: number | null; onClose: () => void;
}) {
  const [rows, setRows] = useState<Record<string, unknown>[] | null>(null);
  const [totals, setTotals] = useState<Record<string, number> | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    // Another line's or period's rows are not this one's: a read that fails leaves nothing to export (POST-A-464).
    setRows(null);
    setTotals(null);
    setError(null);
    (async () => {
      try {
        const r = await apiFetch(
          `/api/gst/gstr3b/detail?client_id=${encodeURIComponent(clientId)}` +
          `&period=${encodeURIComponent(period)}&line=${encodeURIComponent(line)}` +
          (gstin ? `&gstin=${encodeURIComponent(gstin)}` : ""));
        if (cancelled) return;
        if (!r.success) { setError(r.error ?? "Couldn't load the detail."); return; }
        const d = r.data as { rows: Record<string, unknown>[]; [k: string]: unknown };
        setRows(d.rows);
        setTotals({
          taxable: Number(d.total_taxable_paise ?? 0),
          igst: Number(d.total_igst_paise ?? 0),
          cgst: Number(d.total_cgst_paise ?? 0),
          sgst: Number(d.total_sgst_paise ?? 0),
          tax: Number(d.total_tax_paise ?? 0),
        });
      } catch (e) {
        if (!cancelled) setError(failureSentence(e, "Couldn't load the detail.", "read"));
      }
    })();
    return () => { cancelled = true; };
  }, [clientId, period, gstin, line]);

  function exportCsv() {
    if (!rows) return;
    const cols = ["document_date", "kind", "document_no", "party",
                  "taxable_paise", "igst_paise", "cgst_paise", "sgst_paise", "tax_paise"];
    downloadCsv(`gstr3b-${period}-${line}.csv`,
                toCsvRows([cols, ...rows.map((r) => cols.map((c) => r[c]))]));
  }

  const matches = expectedPaise === null || totals === null
    ? null
    : totals.tax === expectedPaise;

  return (
    // The shared side sheet (POST-A-130): named for the figure, modal, Tab kept inside, Escape closes it and focus goes back to the figure
    // it was opened from. It only reads, so nothing holds its close.
    <Drawer open title={<span className="font-sans">{label}</span>} ariaLabel={label} widthClass="sm:max-w-4xl" onClose={onClose}>
        <div className="px-5 pt-3 flex items-center justify-between gap-3">
          <p className="text-xs text-ps-label">Period {period} · the documents behind this figure</p>
          <button onClick={exportCsv} disabled={!rows?.length}
            className="text-xs px-3 py-1.5 border rounded hover:bg-ps-bg disabled:opacity-40">
            Export CSV
          </button>
        </div>

        <div className="p-5 space-y-3">
          {error && <p className="text-sm text-state-problem">{error}</p>}

          {totals && (
            <div className={`text-xs px-3 py-2 rounded ${
              matches === false ? "bg-state-attention-surface text-state-attention" : "bg-state-ready-surface text-state-ready"}`}>
              {matches === false
                ? `These documents total ${rupees(totals.tax)}, but the return shows ${rupees(expectedPaise ?? 0)}. They should agree — review before filing.`
                : `${rows?.length ?? 0} document${rows?.length === 1 ? "" : "s"}, totalling ${rupees(totals.tax)} tax — matches the return.`}
            </div>
          )}

          {rows === null && !error && <TableSkeleton rows={6} />}

          {rows && rows.length === 0 && (
            <p className="text-sm text-ps-hint">
              No documents for this line in {period}. That is a real answer, not a failure —
              nothing was posted here.
            </p>
          )}

          {rows && rows.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-ps-bg text-ps-label">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium">Date</th>
                    <th className="px-3 py-2 text-left font-medium">Type</th>
                    <th className="px-3 py-2 text-left font-medium">Number</th>
                    <th className="px-3 py-2 text-left font-medium">Party</th>
                    <th className="px-3 py-2 text-right font-medium">Taxable</th>
                    <th className="px-3 py-2 text-right font-medium">IGST</th>
                    <th className="px-3 py-2 text-right font-medium">CGST</th>
                    <th className="px-3 py-2 text-right font-medium">SGST</th>
                    <th className="px-3 py-2 text-right font-medium">Tax</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r, i) => (
                    <tr key={String(r.id ?? i)} className="border-t hover:bg-ps-bg">
                      <td className="px-3 py-1.5">{String(r.document_date ?? "")}</td>
                      <td className="px-3 py-1.5 text-ps-label">{String(r.kind ?? "")}</td>
                      <td className="px-3 py-1.5 font-mono">{String(r.document_no ?? "")}</td>
                      <td className="px-3 py-1.5">{String(r.party ?? "")}</td>
                      <td className="px-3 py-1.5 text-right font-mono">{rupees(Number(r.taxable_paise ?? 0))}</td>
                      <td className="px-3 py-1.5 text-right font-mono">{rupees(Number(r.igst_paise ?? 0))}</td>
                      <td className="px-3 py-1.5 text-right font-mono">{rupees(Number(r.cgst_paise ?? 0))}</td>
                      <td className="px-3 py-1.5 text-right font-mono">{rupees(Number(r.sgst_paise ?? 0))}</td>
                      <td className="px-3 py-1.5 text-right font-mono font-semibold">{rupees(Number(r.tax_paise ?? 0))}</td>
                    </tr>
                  ))}
                </tbody>
                {totals && (
                  <tfoot className="bg-ps-bg font-semibold">
                    <tr className="border-t-2">
                      <td className="px-3 py-2" colSpan={4}>Total</td>
                      <td className="px-3 py-2 text-right font-mono">{rupees(totals.taxable)}</td>
                      <td className="px-3 py-2 text-right font-mono">{rupees(totals.igst)}</td>
                      <td className="px-3 py-2 text-right font-mono">{rupees(totals.cgst)}</td>
                      <td className="px-3 py-2 text-right font-mono">{rupees(totals.sgst)}</td>
                      <td className="px-3 py-2 text-right font-mono">{rupees(totals.tax)}</td>
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>
          )}
        </div>
    </Drawer>
  );
}

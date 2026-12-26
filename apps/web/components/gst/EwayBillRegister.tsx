"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type EwayBillRecordRow, type EwayBillRecordWindow } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatPaise, NO_FIGURE } from "@/lib/money/format";
import { formatDate } from "@/lib/dates/format";
import { windowDescription } from "@/lib/lists/window";
import { ListWindowNotice } from "@/components/lists/ListWindowNotice";
import { Callout } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { EwayPortalFile } from "@/components/gst/EwayPortalFile";
import { PrepareEwayModal } from "@/components/invoices/ComplianceForms";
import { movementFrom, type EwayMovement } from "@/lib/einvoice/ewayMovement";
import { usePermissions } from "@/lib/auth/AuthContext";

/** The words for the four states the table allows (migration 319). This product prepares an e-way bill and records what the
 *  CA did on the NIC portal; it generates nothing itself. */
const STATE: Record<string, string> = {
  draft: "Prepared here, not recorded as generated",
  generated: "Generated on the portal",
  extended: "Extended on the portal",
  cancelled: "Cancelled",
};

/** A client's e-way bill register, newest first: each record's number, date, invoice, vehicle, distance, validity and state, as
 *  stored. The validity is the date the CA recorded off the portal; the portal remains the authority on it. A record is prepared, and its
 *  number recorded, on its invoice or its delivery challan, in Sales. Here a draft can be completed, and bills ticked for the portal's own
 *  upload file or for another vehicle (POST-B-116). */
export default function EwayBillRegister({ clientId }: { clientId: string }) {
  const [limit, setLimit] = useState<number | undefined>(undefined);
  const [win, setWin] = useState<EwayBillRecordWindow | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { can } = usePermissions();
  const mayPrepare = can("gst", "compute");
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  const [open, setOpen] = useState<EwayBillRecordRow | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [reads, setReads] = useState(0);
  const reread = useCallback(() => setReads((n) => n + 1), []);
  // Another client's ticks are another client's bills.
  useEffect(() => { setTicked(new Set()); setOpen(null); }, [clientId]);

  useEffect(() => {
    let live = true;
    setError(null);
    api.ewayBill.records(clientId, limit)
      .then((res) => {
        if (!live) return;
        const data = objectOrNull<EwayBillRecordWindow>(res.data);
        if (!res.success || !data) { setError(res.error || "The e-way bills could not be read."); return; }
        setWin({ ...data, records: arrayOrEmpty<EwayBillRecordRow>(data.records) });
      })
      .catch((e) => { if (live) setError(e instanceof Error ? e.message : "The e-way bills could not be read."); });
    return () => { live = false; };
  }, [clientId, limit, reads]);

  if (error) return <Callout tone="problem">{error}</Callout>;
  if (!win) return <LoadingRegion label="Reading the e-way bills"><SkeletonText lines={4} /></LoadingRegion>;
  if (win.records.length === 0) {
    return (
      <EmptyState className="rounded-xl border border-ps-border bg-white py-10"
        title="No e-way bill is in the register for this client"
        description="An e-way bill is prepared on its invoice or its delivery challan, in Sales, and recorded there once it is generated on the portal."
        action={
          <EmptyStateActions>
            <EmptyStateAction requires={["gst", "read"]} label="Open Sales" href={`/clients/${clientId}/sales`} variant="secondary" />
          </EmptyStateActions>
        } />
    );
  }
  const canTick = (r: EwayBillRecordRow) => r.status !== "cancelled";
  const chosen = win.records.filter((r) => ticked.has(r.id) && canTick(r));
  const tick = (id: string, on: boolean) => setTicked((was) => {
    const next = new Set(was);
    if (on) next.add(id); else next.delete(id);
    return next;
  });
  async function complete(r: EwayBillRecordRow, f: EwayMovement) {
    setSaving(true);
    setSaveError(null);
    try {
      const res = await api.ewayBill.complete(r.id, f, r.goods_description || "Goods per document");
      if (!res.success) throw new Error(res.error ?? "The e-way bill could not be saved.");
      setOpen(null);
      reread();
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : "The e-way bill could not be saved.");
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="space-y-3">
      <EwayPortalFile clientId={clientId} drafts={chosen.filter((r) => r.status === "draft").map((r) => r.id)}
        numbered={chosen.filter((r) => r.status !== "draft").map((r) => r.id)} />
      <ListWindowNotice hasMore={win.has_more} what={windowDescription(win.records.length, "e-way bills", "latest", "newest first")}
        limit={win.limit} maxLimit={win.max_limit} onShowMore={(next) => setLimit(next)} />
      <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-ps-bg text-left text-xs font-medium text-ps-label">
              {mayPrepare && <th className="w-8 px-3 py-2.5"><span className="sr-only">Tick</span></th>}
              <th className="px-3 py-2.5">E-way bill</th>
              <th className="px-3 py-2.5">Document</th>
              <th className="px-3 py-2.5 max-sm:hidden">Vehicle</th>
              <th className="px-3 py-2.5 text-right max-sm:hidden">Distance</th>
              <th className="px-3 py-2.5 text-right max-sm:hidden">Taxable value</th>
              <th className="px-3 py-2.5">Valid until</th>
              <th className="px-3 py-2.5 max-sm:hidden">State</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ps-border">
            {win.records.map((r) => (
              <tr key={r.id}>
                {mayPrepare && (
                  <td className="px-3 py-2.5">
                    {canTick(r) && (
                      <input type="checkbox" checked={ticked.has(r.id)} onChange={(e) => tick(r.id, e.target.checked)}
                        aria-label={`Tick the e-way bill of ${r.invoice_number ?? "this document"}`} />
                    )}
                  </td>
                )}
                <td className="px-3 py-2.5">
                  <span className="font-mono text-xs text-ps-ink">{r.ewb_number || "No number yet"}</span>
                  <span className="block text-2xs text-ps-hint">{r.ewb_date ? formatDate(r.ewb_date) : "Not generated"}</span>
                  <span className="block text-2xs text-ps-hint sm:hidden">{STATE[r.status] ?? r.status}</span>
                  {mayPrepare && r.status === "draft" && (
                    <Button variant="plain" size="none" className="text-2xs text-brand hover:underline" onClick={() => { setSaveError(null); setOpen(r); }}>Complete it</Button>
                  )}
                </td>
                <td className="px-3 py-2.5 text-xs text-ps-body whitespace-nowrap">
                  {r.invoice_number ?? NO_FIGURE}
                  {r.delivery_challan_id && <span className="block text-2xs text-ps-hint">Delivery challan</span>}
                </td>
                <td className="px-3 py-2.5 text-xs text-ps-body max-sm:hidden">{r.vehicle_number ?? NO_FIGURE}</td>
                <td className="px-3 py-2.5 text-right text-xs tabular-nums max-sm:hidden">{r.distance_km != null ? `${r.distance_km} km` : NO_FIGURE}</td>
                <td className="px-3 py-2.5 text-right tabular-nums max-sm:hidden">{r.taxable_value_paise != null ? formatPaise(r.taxable_value_paise) : NO_FIGURE}</td>
                <td className="px-3 py-2.5 text-xs text-ps-body whitespace-nowrap">{r.ewb_valid_upto ? formatDate(r.ewb_valid_upto) : NO_FIGURE}</td>
                <td className="px-3 py-2.5 text-xs text-ps-label max-sm:hidden">{STATE[r.status] ?? r.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {open && (
        <PrepareEwayModal busy={saving} what={open.delivery_challan_id ? "challan" : "invoice"} taxablePaise={open.taxable_value_paise ?? 0} start={movementFrom(open)}
          title={`E-way bill of ${open.invoice_number ?? "this document"}`} label="Save" error={saveError} onClose={() => { if (!saving) setOpen(null); }} onSubmit={(f) => complete(open, f)} />
      )}
    </div>
  );
}

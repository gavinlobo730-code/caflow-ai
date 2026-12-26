"use client";

/**
 * THE E-WAY BILL FOR GOODS THAT LEAVE ON A DELIVERY CHALLAN (POST-A-439). Rule 138(1) reaches a movement for reasons other than supply,
 * and goods sent to a job worker in another State whatever they are worth. Whether this challan needs one, why, and what the challan
 * cannot tell are the server's (`domain/gst/eway.assess_challan`), served with the challan; nothing is decided here.
 *
 * A record is offered on a draft too: the rule wants the bill before the goods start moving. A challan may have more than one (goods in
 * lots go out on several vehicles), so every record is listed and another can be prepared.
 *
 * PREPARE-ONLY: the bill is generated on the NIC portal by a person and recorded here. # CA REVIEW REQUIRED — recorded, not submitted.
 */
import { useCallback, useEffect, useState } from "react";
import { api, type ChallanParticulars, type EwayBillRecordRow } from "@/lib/api";
import { usePermissions } from "@/lib/auth/AuthContext";
import { readWindow } from "@/lib/lists/readWindow";
import { arrayOrEmpty } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { CancelModal, PrepareEwayModal, RecordEwayModal } from "@/components/invoices/ComplianceForms";
import { EWAY_VERDICT, ewayRecordLine } from "@/lib/einvoice/challanEway";
import { movementFrom } from "@/lib/einvoice/ewayMovement";

/** A write, and what it answers. */
type Send = () => Promise<{ success: boolean; error?: string | null }>;

const TONE = { required: "text-state-attention", not_required: "text-ps-body", undetermined: "text-state-attention" } as const;
const smallBtn = "rounded border border-ps-border px-3 py-1 text-xs text-ps-body hover:bg-ps-bg disabled:opacity-50";

export function ChallanEwayBill({ clientId, challan, hsn, verdict }: {
  clientId: string;
  challan: { id: string; document_no: string; status: string; taxable_paise: number };
  /** The first goods line's HSN, offered in the form and correctable there. */
  hsn: string;
  verdict: NonNullable<ChallanParticulars["eway"]>;
}) {
  const { can, resolved } = usePermissions();
  const [records, setRecords] = useState<EwayBillRecordRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<null | { form: "prepare" } | { form: "record" | "cancel"; id: string }>(null);

  const load = useCallback(async () => {
    const failed = "Couldn't read this challan's e-way bills. An empty list here would have meant there are none; this is not that.";
    try {
      const res = await api.ewayBill.forChallan(clientId, challan.id);
      const w = res.success ? readWindow<EwayBillRecordRow>(res.data, "records", 100) : null;
      if (!w) throw new Error(res.error ?? failed);
      setRecords(w.rows);
      setError(null);
    } catch (e) {
      setRecords(null);
      setError(e instanceof Error ? e.message : failed);
    }
  }, [clientId, challan.id]);

  useEffect(() => { void load(); }, [load]);

  async function write(send: Send, failed: string) {
    setBusy(true);
    try {
      const res = await send();
      if (!res.success) throw new Error(res.error ?? failed);
      setOpen(null);
      await load();
    } catch (e) {
      setOpen(null);
      setError(e instanceof Error ? e.message : failed);
    } finally {
      setBusy(false);
    }
  }

  const mayPrepare = can("gst", "compute");
  const mayRecord = can("gst", "approve");
  const moving = challan.status !== "cancelled";
  return (
    <section aria-label="E-way bill" className="mt-3 rounded border border-ps-border p-3">
      <h4 className="text-sm font-medium text-ps-body">E-way bill (Rule 138)</h4>
      <p className={`mt-1 text-xs ${TONE[verdict.verdict]}`}><span className="font-medium">{EWAY_VERDICT[verdict.verdict]}.</span> {verdict.reason}</p>
      {arrayOrEmpty<string>(verdict.gaps).map((g) => <p key={g} className="mt-1 text-2xs text-ps-label">{g}</p>)}
      {error && <div className="mt-2"><Callout tone="problem">{error}</Callout></div>}
      {records && records.length > 0 && (
        <ul className="mt-2 divide-y divide-ps-border border-y border-ps-border">
          {records.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2 py-2 text-xs text-ps-body">
              <span className="min-w-0 flex-1 basis-48">{ewayRecordLine(r, formatDate)}</span>
              {mayRecord && r.status === "draft" && (
                <Button variant="plain" size="none" className={smallBtn} onClick={() => setOpen({ form: "record", id: r.id })}>Record the number</Button>
              )}
              {mayRecord && r.status !== "cancelled" && (
                <Button variant="plain" size="none" className="px-1 py-1 text-xs text-state-problem hover:underline"
                  onClick={() => setOpen({ form: "cancel", id: r.id })}>Cancel</Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {records && moving && mayPrepare && (
        <Button variant="plain" size="none" className={`mt-2 ${smallBtn}`} onClick={() => setOpen({ form: "prepare" })}>
          {records.some((r) => r.status !== "cancelled") ? "Prepare another e-way bill" : "Prepare an e-way bill"}
        </Button>
      )}
      {records && moving && !mayPrepare && resolved && (
        <p className="mt-2 text-2xs text-ps-label">Preparing a record needs permission to compute GST returns, so the button is not shown to you.</p>
      )}
      {open?.form === "prepare" && (
        <PrepareEwayModal busy={busy} what="challan" taxablePaise={challan.taxable_paise} start={movementFrom({ hsn_code: hsn })} onClose={() => setOpen(null)}
          onSubmit={(f) => write(() => api.ewayBill.prepareForChallan(clientId, challan, f), "Couldn't prepare the e-way bill record.")} />
      )}
      {open?.form === "record" && (
        <RecordEwayModal busy={busy} recordId={open.id} onClose={() => setOpen(null)}
          onSubmit={(f) => write(() => api.ewayBill.recordGenerated(open.id, f), "Couldn't record the e-way bill.")} />
      )}
      {open?.form === "cancel" && (
        <CancelModal title="Cancel E-Way Bill" busy={busy} onClose={() => setOpen(null)} note="Cancel the e-way bill on the NIC portal first, then record it here."
          onSubmit={(reason) => write(() => api.ewayBill.cancel(open.id, reason), "Couldn't record the cancellation.")} />
      )}
    </section>
  );
}

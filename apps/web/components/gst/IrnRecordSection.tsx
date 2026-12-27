"use client";

/**
 * THE IRN OF ONE DOCUMENT THAT IS NOT A SALES INVOICE: a self-invoice under s.31(3)(f) (POST-A-711), and a credit or debit note to a
 * customer (POST-A-067). It shows the document's record, prepares one, records the IRN the CA obtained on the IRP and records its
 * cancellation. It is inline on the document's own side sheet and not a dialog: a dialog there would be a second modal layer.
 *
 * Whether the document OWES an IRN is the server's answer on the missing-IRN list and is not decided here.
 *
 * Preparing asks `gst` `compute` and recording or cancelling asks `gst` `approve`, as the routes do; a member who may not is told so.
 *
 * PREPARE-ONLY: nothing here generates an IRN or reaches a portal. # CA REVIEW REQUIRED — recorded, not submitted.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, type ApiResp, type EInvoiceRecord } from "@/lib/api";
import type { RecordsOf } from "@/lib/einvoice/invoiceRecords";
import { usePermissions } from "@/lib/auth/AuthContext";
import { readWindow } from "@/lib/lists/readWindow";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { formatDate, todayIstISO } from "@/lib/dates/format";

/** A write, and what it answers. */
type Send = () => Promise<{ success: boolean; error?: string | null }>;

const inputCls = "w-full px-2.5 py-1.5 border border-ps-border rounded-lg text-xs";
const goldBtn = "text-xs px-3 py-1.5 rounded-lg font-medium text-brand-dark bg-gold hover:bg-gold-hover disabled:opacity-40";

export function IrnRecordSection({ clientId, documentId, filter, prepare, what, children }: {
  clientId: string;
  documentId: string;
  /** Which of the client's records are this document's. */
  filter: "rcmDocumentId" | "salesCreditNoteId" | "salesDebitNoteId";
  prepare: () => Promise<ApiResp<EInvoiceRecord & { irp_type_gap?: string | null }>>;
  /** What a sentence calls the document: "self-invoice", "credit note", "debit note". */
  what: string;
  children: ReactNode;
}) {
  const { can, resolved } = usePermissions();
  const [record, setRecord] = useState<EInvoiceRecord | null>(null);
  const [cancelled, setCancelled] = useState<EInvoiceRecord | null>(null);
  const [numberIsSpent, setNumberIsSpent] = useState<string | null>(null);
  const [beforeYouCancel, setBeforeYouCancel] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [typeGap, setTypeGap] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [irn, setIrn] = useState("");
  const [ack, setAck] = useState("");
  const [ackDate, setAckDate] = useState(todayIstISO());
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const dates = useDateProblems();
  const problem = dates.first ?? (ackDate ? null : "Acknowledgement date: enter the date from the IRP portal.");
  const refusal = useDateRefusal(problem);

  const load = useCallback(async () => {
    const failed = `Couldn't read this ${what}'s e-invoice records.`;
    try {
      const asked: RecordsOf = { [filter]: documentId, limit: 20 };
      const res = await api.einvoice.records(clientId, asked);
      if (!res.success) throw new Error(res.error ?? failed);
      const w = readWindow<EInvoiceRecord>(res.data, "records", 20);
      if (!w) throw new Error(failed);
      setRecord(w.rows.find((r) => r.status !== "cancelled") ?? null);
      setCancelled(w.rows.find((r) => r.status === "cancelled") ?? null);
      const said = Array.isArray(res.data) ? null : res.data;
      setNumberIsSpent(said?.number_is_spent ?? null);
      setBeforeYouCancel(said?.before_you_cancel ?? null);
      setLoaded(true);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : failed);
    }
  }, [clientId, documentId, filter, what]);

  useEffect(() => { void load(); }, [load]);

  /** One write, then the records again; a refusal is the server's own sentence. */
  async function write(send: Send, failed: string) {
    setBusy(true);
    try {
      const res = await send();
      if (!res.success) throw new Error(res.error ?? failed);
      await load();
      setCancelling(false);
      setReason("");
    } catch (e) {
      setError(e instanceof Error ? e.message : failed);
    } finally {
      setBusy(false);
    }
  }

  const prepareOne = () => write(async () => {
    const res = await prepare();
    setTypeGap(res.data?.irp_type_gap ?? null);
    return res;
  }, "Couldn't prepare the e-invoice record.");

  function recordTheIrn() {
    if (!record || !irn.trim() || !ack.trim()) return;
    if (problem) { refusal.refuse(); return; }
    refusal.clear();
    return write(() => api.einvoice.recordIrn(record.id, { irn: irn.trim(), ack_number: ack.trim(), ack_date: ackDate }), "Couldn't record the IRN.");
  }

  const mayPrepare = can("gst", "compute");
  const mayRecord = can("gst", "approve");
  return (
    <section aria-label="E-invoice (IRN)" className="border border-ps-border rounded-lg px-3 py-3 space-y-2">
      <h4 className="text-xs font-semibold text-ps-ink">E-invoice (IRN)</h4>
      <p className="text-2xs text-ps-label">{children}</p>
      {error && <Callout tone="problem">{error}</Callout>}
      {typeGap && <Callout tone="attention">{typeGap}</Callout>}
      {loaded && !record && cancelled && (
        <p className="text-xs text-ps-label">
          An earlier IRN is recorded as cancelled{cancelled.cancellation_reason ? `: ${cancelled.cancellation_reason}` : "."}
        </p>
      )}
      {loaded && !record && numberIsSpent && <Callout tone="attention">{numberIsSpent}</Callout>}
      {loaded && !record && !numberIsSpent && mayPrepare && (
        <Button variant="plain" size="none" onClick={prepareOne} disabled={busy} className={goldBtn}>Prepare the e-invoice record</Button>
      )}
      {loaded && !record && !numberIsSpent && !mayPrepare && resolved && (
        <p className="text-2xs text-ps-label">Preparing this record needs permission to compute GST returns, so the button is not shown to you.</p>
      )}
      {record?.status === "generated" && (
        <div className="space-y-2">
          <p className="text-xs text-state-ready">
            IRN recorded{record.irp_supply_type ? ` under supply type ${record.irp_supply_type}` : ""}: <span className="font-mono break-all">{record.irn}</span>
            {record.ack_number ? <> · acknowledgement {record.ack_number}</> : null}
          </p>
          {mayRecord && !cancelling && (
            <Button variant="plain" size="none" onClick={() => setCancelling(true)} className="text-2xs text-state-problem hover:underline">Record a cancellation</Button>
          )}
        </div>
      )}
      {record?.status === "draft" && (
        <div className="space-y-2">
          <p className="text-xs text-ps-body">
            Record prepared{record.irp_supply_type ? <> under supply type <span className="font-mono">{record.irp_supply_type}</span></> : null} for{" "}
            {record.invoice_number}, dated {formatDate(record.invoice_date)}. Generate the IRN on the IRP, then enter what it gives you.
          </p>
          {mayRecord ? (
            <>
              <label className="block text-xs"><span className="block text-ps-body font-medium mb-1">IRN</span>
                <input value={irn} onChange={(e) => setIrn(e.target.value)} placeholder="64-character IRN" className={inputCls} />
              </label>
              <label className="block text-xs"><span className="block text-ps-body font-medium mb-1">Acknowledgement no.</span>
                <input value={ack} onChange={(e) => setAck(e.target.value)} className={inputCls} />
              </label>
              <label className="block text-xs"><span className="block text-ps-body font-medium mb-1">Acknowledgement date</span>
                <DateInput id="irn-ack-date" aria-label="Acknowledgement date" notAfter={todayIstISO()} value={ackDate} onChange={setAckDate}
                  onStateChange={dates.watch("ack", "Acknowledgement date", { afterMax: true })} className={inputCls} />
              </label>
              {refusal.shown && <p role="alert" className="text-xs text-state-problem">{refusal.shown}</p>}
              <Button variant="plain" size="none" onClick={recordTheIrn} disabled={busy || !irn.trim() || !ack.trim()} className={goldBtn}>Record IRN</Button>
            </>
          ) : resolved ? (
            <p className="text-2xs text-ps-label">Recording the IRN needs permission to approve GST returns, so the form is not shown to you.</p>
          ) : null}
        </div>
      )}
      {record && cancelling && (
        <div className="space-y-2 rounded border border-ps-border p-2">
          <p className="text-2xs text-ps-label">{beforeYouCancel ?? "Cancel the IRN on the IRP first, then record it here."}</p>
          <label className="block text-xs"><span className="block text-ps-body font-medium mb-1">Cancellation reason</span>
            <input value={reason} onChange={(e) => setReason(e.target.value)} className={inputCls} />
          </label>
          <div className="flex gap-2">
            <Button variant="plain" size="none" disabled={busy || !reason.trim()} className={goldBtn}
              onClick={() => write(() => api.einvoice.cancel(record.id, reason.trim()), "Couldn't record the cancellation.")}>
              Record the cancellation
            </Button>
            <Button variant="plain" size="none" disabled={busy} onClick={() => setCancelling(false)} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg">Keep it</Button>
          </div>
        </div>
      )}
    </section>
  );
}

/** A credit or debit note to a customer (POST-A-067). A draft carries no IRN, so the drawer mounts this once the note is issued. */
export function NoteIrn({ clientId, kind, note }: {
  clientId: string; kind: "credit_note" | "debit_note"; note: { id: string; number: string; date: string };
}) {
  const word = kind === "credit_note" ? "credit note" : "debit note";
  return (
    <IrnRecordSection clientId={clientId} documentId={note.id} what={word}
      filter={kind === "credit_note" ? "salesCreditNoteId" : "salesDebitNoteId"}
      prepare={() => api.einvoice.prepareForNote(clientId, kind, note)}>
      Rule 48(4) reaches a {word} to a registered customer or for an export, for a client above the e-invoice turnover limit. The
      missing-IRN list says whether this one owes an IRN. Obtain it on the IRP, then record it here; nothing is sent from here.
    </IrnRecordSection>
  );
}

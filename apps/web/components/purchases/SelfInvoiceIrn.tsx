"use client";

/**
 * THE IRN OF A SELF-INVOICE (POST-A-711). From 1 January 2027 a self-invoice under s.31(3)(f) is prepared through the IRP by a
 * client above the e-invoice turnover limit (Notification 04/2026-Central Tax), under supply type RCMDOM or RCMIMP (FORM GST
 * INV-01 schema 1.2). The IRP takes one dated 15 December 2026 or later (GSTN advisory 688).
 *
 * This section is on the self-invoice's own panel because the document's own panel is the one place that prepares a record and
 * records an IRN (the invoice's compliance panel is the same for a sales invoice): it shows the record, prepares one, and records
 * the IRN the CA obtained on the IRP. It is inline rather than a dialog, because the panel is itself a side sheet and a dialog
 * on top of it would be a second modal layer. Whether the self-invoice OWES an IRN is the server's answer on the missing-IRN
 * list, not decided here; the supply type is the server's, read from the supplier.
 *
 * PREPARE-ONLY: nothing here generates an IRN or reaches a portal. # CA REVIEW REQUIRED — recorded, not submitted.
 */
import { useCallback, useEffect, useState } from "react";
import { api, type EInvoiceRecord } from "@/lib/api";
import { readWindow } from "@/lib/lists/readWindow";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { todayIstISO } from "@/lib/dates/format";

/** The day the IRP first takes a self-invoice (GSTN advisory 688); a document dated earlier is offered nothing. */
const IRP_ACCEPTS_FROM = "2026-12-15";

const inputCls = "w-full px-2.5 py-1.5 border border-ps-border rounded-lg text-xs";

export function SelfInvoiceIrn({ clientId, doc }: {
  clientId: string;
  doc: { id: string; document_no: string; document_date: string };
}) {
  const day = String(doc.document_date).slice(0, 10);
  const [record, setRecord] = useState<EInvoiceRecord | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [typeGap, setTypeGap] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [irn, setIrn] = useState("");
  const [ack, setAck] = useState("");
  const [ackDate, setAckDate] = useState(todayIstISO());
  const dates = useDateProblems();
  const problem = dates.first ?? (ackDate ? null : "Acknowledgement date: enter the date from the IRP portal.");
  const refusal = useDateRefusal(problem);

  const load = useCallback(async () => {
    try {
      const res = await api.einvoice.records(clientId, { rcmDocumentId: doc.id, limit: 20 });
      if (!res.success) throw new Error(res.error ?? "Couldn't read this self-invoice's e-invoice records.");
      const w = readWindow<EInvoiceRecord>(res.data, "records", 20);
      if (!w) throw new Error("Couldn't read this self-invoice's e-invoice records.");
      setRecord(w.rows.find((r) => r.status !== "cancelled") ?? null);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't read this self-invoice's e-invoice records.");
    } finally {
      setLoaded(true);
    }
  }, [clientId, doc.id]);

  useEffect(() => { if (day >= IRP_ACCEPTS_FROM) void load(); }, [day, load]);

  if (day < IRP_ACCEPTS_FROM) return null;

  async function prepare() {
    setBusy(true);
    try {
      const res = await api.einvoice.prepareForSelfInvoice(clientId, doc);
      if (!res.success) throw new Error(res.error ?? "Couldn't prepare the e-invoice record.");
      setTypeGap(res.data?.irp_type_gap ?? null);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't prepare the e-invoice record.");
    } finally {
      setBusy(false);
    }
  }

  async function recordTheIrn() {
    if (!record || !irn.trim() || !ack.trim()) return;
    if (problem) { refusal.refuse(); return; }
    refusal.clear();
    setBusy(true);
    try {
      const res = await api.einvoice.recordIrn(record.id, { irn: irn.trim(), ack_number: ack.trim(), ack_date: ackDate });
      if (!res.success) throw new Error(res.error ?? "Couldn't record the IRN.");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't record the IRN.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="E-invoice (IRN)" className="border border-ps-border rounded-lg px-3 py-3 space-y-2">
      <h4 className="text-xs font-semibold text-ps-ink">E-invoice (IRN)</h4>
      <p className="text-2xs text-ps-label">
        From 1 January 2027 a self-invoice is prepared through the IRP by a client above the e-invoice turnover limit
        (Notification 04/2026-Central Tax). The missing-IRN list says whether this one owes an IRN. Obtain it on the IRP,
        then record it here; nothing is sent from here.
      </p>
      {error && <Callout tone="problem">{error}</Callout>}
      {typeGap && <Callout tone="attention">{typeGap}</Callout>}
      {loaded && !record && (
        <Button variant="plain" size="none" onClick={prepare} disabled={busy}
          className="text-xs px-3 py-1.5 rounded-lg font-medium text-brand-dark bg-gold hover:bg-gold-hover disabled:opacity-40">
          Prepare the e-invoice record
        </Button>
      )}
      {record && record.status === "generated" && (
        <p className="text-xs text-state-ready">
          IRN recorded under supply type {record.irp_supply_type ?? "—"}: <span className="font-mono break-all">{record.irn}</span>
          {record.ack_number ? <> · acknowledgement {record.ack_number}</> : null}
        </p>
      )}
      {record && record.status === "draft" && (
        <div className="space-y-2">
          <p className="text-xs text-ps-body">
            Record prepared under supply type <span className="font-mono">{record.irp_supply_type ?? "—"}</span>. Generate the
            IRN on the IRP under that type, then enter what it gives you.
          </p>
          <label className="block text-xs"><span className="block text-ps-body font-medium mb-1">IRN</span>
            <input value={irn} onChange={(e) => setIrn(e.target.value)} placeholder="64-character IRN" className={inputCls} />
          </label>
          <label className="block text-xs"><span className="block text-ps-body font-medium mb-1">Acknowledgement no.</span>
            <input value={ack} onChange={(e) => setAck(e.target.value)} className={inputCls} />
          </label>
          <label className="block text-xs"><span className="block text-ps-body font-medium mb-1">Acknowledgement date</span>
            <DateInput id="self-invoice-ack-date" aria-label="Acknowledgement date" notAfter={todayIstISO()} value={ackDate} onChange={setAckDate}
              onStateChange={dates.watch("ack", "Acknowledgement date", { afterMax: true })} className={inputCls} />
          </label>
          {refusal.shown && <p role="alert" className="text-xs text-state-problem">{refusal.shown}</p>}
          <Button variant="plain" size="none" onClick={recordTheIrn} disabled={busy || !irn.trim() || !ack.trim()}
            className="text-xs px-3 py-1.5 rounded-lg font-medium text-brand-dark bg-gold hover:bg-gold-hover disabled:opacity-40">
            Record IRN
          </Button>
        </div>
      )}
    </section>
  );
}

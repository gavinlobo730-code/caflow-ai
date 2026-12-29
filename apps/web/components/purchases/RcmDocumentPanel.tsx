"use client";

/**
 * The two documents a reverse-charge purchase owes (PUR-19).
 *
 * WHAT WAS MISSING
 *   The reverse-charge accounting is complete — the tax is kept out of what
 *   the vendor is owed, the liability is self-accounted and GSTR-3B declares
 *   it — but the product never produced the two DOCUMENTS the CGST Act makes
 *   the RECIPIENT issue. On an inward supply from an unregistered person the
 *   s.31(3)(f) self-invoice IS the document the input credit rests on (Rule
 *   36(1)(b) with s.16(2)(a)).
 *
 * THIS SCREEN DECIDES NOTHING (CLAUDE.md). Whether a document is due, what its
 * particulars say, what could not be stated and why — all of it is
 * `domain/gst/rcm_documents.py`'s answer, served by
 * /api/rcm-documents/preview/*. In particular the screen does NOT know that
 * s.31(3)(f) reaches only an unregistered supplier while s.31(3)(g) reaches
 * every payment: that is the distinction the whole feature turns on, and a
 * copy of it here is a second place for it to be wrong.
 */
import { useCallback, useEffect, useState } from "react";
import { FileText, Check } from "lucide-react";
import { api, type RcmDocumentPreview } from "@/lib/api";
import { formatPaise } from "@/lib/money/format";
import { Callout, GapList, StatutoryNotes } from "@/components/ui/callout";
import { objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { SelfInvoiceIrn } from "@/components/purchases/SelfInvoiceIrn";

export function RcmDocumentPanel({
  clientId, kind, purchaseBillId, purchasePaymentId, onClose, onIssued,
}: {
  clientId: string;
  kind: "self_invoice" | "payment_voucher";
  purchaseBillId?: string;
  purchasePaymentId?: string;
  onClose: () => void;
  onIssued?: () => void;
}) {
  const [preview, setPreview] = useState<RcmDocumentPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [issuing, setIssuing] = useState(false);
  const [error, setError] = useState("");
  const [number, setNumber] = useState("");
  // The day it is issued (Rule 46(c)). Today unless it was issued on paper on another day, which only the person can say.
  const [issuedOn, setIssuedOn] = useState("");
  const dates = useDateProblems();
  const dateRefusal = useDateRefusal(dates.first);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const res = kind === "self_invoice"
        ? await api.rcmDocuments.previewSelfInvoice({
            client_id: clientId, purchase_bill_id: purchaseBillId ?? "" })
        : await api.rcmDocuments.previewPaymentVoucher({
            client_id: clientId, purchase_payment_id: purchasePaymentId ?? "" });
      if (!res.success || !res.data) throw new Error(res.error ?? "Couldn't read the document.");
      setPreview(objectWithLists<RcmDocumentPreview>(res.data, "reasons"));
      // The suggested number is the server's. It stays editable — Rule 46(b)
      // allows one or multiple series and a client arriving mid-year has one
      // running already — and what is written is what the box says.
      setNumber(res.data.particulars?.document_no ?? "");
      setIssuedOn(String(res.data.particulars?.document_date ?? "").slice(0, 10));
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't read the document.");
    } finally {
      setBusy(false);
    }
  }, [clientId, kind, purchaseBillId, purchasePaymentId]);

  useEffect(() => { load(); }, [load]);

  async function issue() {
    if (issuing || !preview?.due) return;
    if (dates.first) { dateRefusal.refuse(); return; }
    setIssuing(true); setError("");
    try {
      const res = await api.rcmDocuments.issue({
        client_id: clientId, kind,
        purchase_bill_id: purchaseBillId, purchase_payment_id: purchasePaymentId,
        document_no: number.trim() || undefined,
        document_date: issuedOn || undefined,
      });
      if (!res.success) throw new Error(res.error ?? "Couldn't issue the document.");
      await load();
      onIssued?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't issue the document.");
    } finally {
      setIssuing(false);
    }
  }

  const p = preview?.particulars ?? null;
  const issued = preview?.existing ?? null;

  return (
    // The shared side sheet (POST-A-130): named for the document, modal, Tab kept inside, focus given back. Its close (Escape, a click
    // beside it, its ×) is held while the document is being issued.
    <Drawer open ariaLabel={kind === "self_invoice" ? "Self-invoice" : "Payment voucher"} widthClass="sm:max-w-2xl" onClose={() => { if (!issuing) onClose(); }}
      title={<span className="font-sans flex items-center gap-2"><FileText size={15} className="text-brand" />{kind === "self_invoice" ? "Self-invoice" : "Payment voucher"}</span>}>
      <div className="flex min-h-[calc(100%-3rem)] flex-col">
        <div className="flex-1 px-5 py-4 space-y-4">
          {/* The SECTION comes off the wire, so the screen never asserts
              which provision it is issuing under. */}
          <p className="text-2xs text-ps-hint">
            {preview?.section} · {preview?.rule}
          </p>
          {(dateRefusal.shown ?? error) && <Callout tone="problem">{dateRefusal.shown ?? error}</Callout>}

          {busy && !preview && <LoadingRegion label="Loading the document"><SkeletonText lines={3} /></LoadingRegion>}

          {issued && (
            <div className="bg-state-ready-surface border border-state-ready-border rounded-lg px-3 py-2 text-xs text-state-ready flex gap-2">
              <Check size={13} className="shrink-0 mt-0.5" />
              <span>
                Issued as <span className="font-mono">{issued.document_no}</span> on{" "}
                {String(issued.document_date).slice(0, 10)}. A second one would be a
                duplicate statutory record, not a correction.
              </span>
            </div>
          )}
          {issued && kind === "self_invoice" && issued.id && (
            <SelfInvoiceIrn clientId={clientId} doc={{ id: issued.id, document_no: issued.document_no, document_date: String(issued.document_date) }} />
          )}

          {/* CGST Rule 47A's thirty days, in the server's words (POST-B-109). */}
          {preview?.clock && (
            <Callout tone={preview.clock.state === "late" ? (issued ? "attention" : "problem") : preview.clock.state === "last_day" ? "attention" : "note"}>
              {preview.clock.says}{preview.clock.stands_in ? ` ${preview.clock.stands_in}` : ""}
            </Callout>
          )}

          {/* WHY NOT — the Act does not ask for it. A settled answer. */}
          {preview && !preview.due && preview.reasons.length > 0 && (
            <div className="bg-ps-bg border border-ps-border rounded-lg px-3 py-2 text-xs text-ps-body space-y-1">
              {preview.reasons.map((r, i) => <p key={i}>{r}</p>)}
            </div>
          )}

          {/* WHAT IS MISSING — nobody can yet tell. Different from the above,
              and shown differently, because this one is actionable. */}
          <GapList gaps={preview?.gaps ?? []} tone="attention" title="Not decided yet" />

          {p && (
            <>
              <div className="grid grid-cols-2 gap-4 max-sm:grid-cols-1">
                <label className="text-xs">
                  <span className="block text-ps-hint mb-1">Document number</span>
                  <input value={number} onChange={(e) => setNumber(e.target.value)}
                    disabled={!!issued}
                    className="w-full px-2.5 py-1.5 border border-ps-border rounded-lg font-mono text-xs disabled:bg-ps-bg" />
                </label>
                {issued ? (
                  <div className="text-xs">
                    <span className="block text-ps-hint mb-1">Date</span>
                    <p className="px-2.5 py-1.5">{formatDate(String(issued.document_date))}</p>
                  </div>
                ) : (
                  <div className="text-xs">
                    <label htmlFor="rcm-document-date" className="block text-ps-hint mb-1">Date of issue</label>
                    <DateInput id="rcm-document-date" value={issuedOn} onChange={setIssuedOn} notAfter={todayIstISO()}
                      onStateChange={dates.watch("issued", "Date of issue", { afterMax: true })}
                      className="w-full px-2.5 py-1.5 border border-ps-border rounded-lg text-xs" />
                  </div>
                )}
              </div>

              <div className="grid grid-cols-2 gap-4 text-xs">
                <div>
                  <p className="text-ps-hint mb-1">Supplier</p>
                  <p className="font-medium text-ps-ink">{p.supplier.name}</p>
                  {p.supplier.address && <p className="text-ps-label">{p.supplier.address}</p>}
                  {/* Absent on a self-invoice BY CONSTRUCTION — the document
                      exists because the supplier is not registered. */}
                  {p.supplier.gstin
                    ? <p className="font-mono text-ps-label">{p.supplier.gstin}</p>
                    : <p className="text-ps-hint italic">Not registered</p>}
                </div>
                <div>
                  <p className="text-ps-hint mb-1">Recipient (issuing)</p>
                  <p className="font-medium text-ps-ink">{p.recipient.name}</p>
                  {p.recipient.address && <p className="text-ps-label">{p.recipient.address}</p>}
                  {p.recipient.gstin && <p className="font-mono text-ps-label">{p.recipient.gstin}</p>}
                </div>
              </div>

              {p.lines.length > 0 && (
                <div className="ps-table-scroll">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                        <th className="py-1.5 text-left font-semibold">Description</th>
                        <th className="py-1.5 text-left font-semibold">HSN/SAC</th>
                        <th className="py-1.5 pr-3 text-right font-semibold">Quantity</th>
                        <th className="py-1.5 text-right font-semibold">Taxable</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-ps-border">
                      {p.lines.map((l, i) => (
                        <tr key={i}>
                          <td className="py-1.5 text-ps-ink">{l.description}</td>
                          <td className="py-1.5 font-mono text-ps-label">{l.hsn_sac ?? "—"}</td>
                          <td className="whitespace-nowrap py-1.5 pr-3 text-right tabular-nums">{l.quantity == null ? "—" : `${l.quantity} ${l.unit ?? ""}`.trim()}</td>
                          <td className="py-1.5 text-right tabular-nums">
                            {formatPaise(l.taxable_paise)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <div className="bg-ps-bg rounded-lg px-3 py-2 text-xs space-y-1">
                {p.amount_paid_paise > 0 && (
                  <div className="flex justify-between">
                    <span className="text-ps-label">Amount paid (Rule 52(f))</span>
                    <span className="tabular-nums">{formatPaise(p.amount_paid_paise)}</span>
                  </div>
                )}
                <div className="flex justify-between">
                  <span className="text-ps-label">Taxable value</span>
                  <span className="tabular-nums">{formatPaise(p.taxable_paise)}</span>
                </div>
                {p.taxes.map((t) => (
                  <div key={t.head} className="flex justify-between">
                    <span className="text-ps-label">{t.head}</span>
                    <span className="tabular-nums">{formatPaise(t.amount_paise)}</span>
                  </div>
                ))}
                <div className="flex justify-between font-semibold pt-1 border-t border-ps-border">
                  <span>Tax payable on reverse charge</span>
                  <span className="tabular-nums">{formatPaise(p.total_tax_paise)}</span>
                </div>
                {p.place_of_supply[0] && (
                  <div className="flex justify-between">
                    <span className="text-ps-label">Place of supply</span>
                    <span className="font-mono">{p.place_of_supply[0]}</span>
                  </div>
                )}
              </div>

              {/* Every caveat the server attached, verbatim — a document shown
                  without the sentence saying its own bill contradicts itself is
                  exactly the disclosure a reader would rely on. */}
              {/* The two lists wore a BYTE-IDENTICAL class string until
                  18 Sep — two adjacent amber boxes under the comment above
                  saying they are different things. `StatutoryNotes` is the
                  one place that decides which tone each gets. */}
              <StatutoryNotes gaps={p.gaps} caveats={p.caveats} />
            </>
          )}
        </div>

        <div className="sticky bottom-0 bg-white px-5 py-3 border-t border-ps-border flex items-center justify-between">
          <p className="text-3xs text-ps-hint max-w-sm">
            Check the particulars before issuing. Nothing is sent to any portal.
          </p>
          <div className="flex gap-2">
            <button disabled={issuing} onClick={onClose}
              className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">
              Close
            </button>
            <Button variant="plain" size="none" onClick={issue}
              disabled={!preview?.due || !!issued || issuing || busy}
              className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
              {issuing ? "Issuing…" : "Issue"}
            </Button>
          </div>
        </div>
      </div>
    </Drawer>
  );
}

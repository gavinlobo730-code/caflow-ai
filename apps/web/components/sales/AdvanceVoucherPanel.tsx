"use client";

/**
 * The receipt voucher and the refund voucher of an advance (POST-A-770), opened from a receipt.
 *
 * CGST Act s.31(3)(d) makes a registered person who receives an advance issue a receipt voucher, and s.31(3)(e) lets it issue a refund voucher
 * where no supply is made and no invoice issued. This panel asks for what a receipt does not hold (what the money is for, and whether the tax
 * is the customer's to pay) and decides NOTHING: whether a voucher is due, how much of the money was an advance, the tax inside it, the number
 * offered and every sentence are `domain/gst/advance_vouchers.py`'s, read back each time something typed changes.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout, GapList, StatutoryNotes } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Drawer } from "@/components/ui/drawer";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { api, type AdvanceVoucherAsk, type AdvanceVoucherKind, type AdvanceVoucherPreview } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";

const BOX = "w-full px-2.5 py-1.5 border border-ps-border rounded-lg text-xs text-ps-ink bg-white disabled:bg-ps-bg";
const KINDS: { kind: AdvanceVoucherKind; label: string }[] = [
  { kind: "receipt_voucher", label: "Receipt voucher" },
  { kind: "refund_voucher", label: "Refund voucher" },
];
/** Null is "not touched": the box shows what the server offers until somebody types over it. */
type Typed = { description: string | null; amount: string | null; number: string | null; date: string | null; reverseCharge: boolean };
const NOTHING_TYPED: Typed = { description: null, amount: null, number: null, date: null, reverseCharge: false };

export function AdvanceVoucherPanel({ clientId, receiptId, receiptNo, onClose }: {
  clientId: string; receiptId: string; receiptNo: string; onClose: () => void;
}) {
  const mayWrite = usePermissions().can("accounting", "write");
  const [kind, setKind] = useState<AdvanceVoucherKind>("receipt_voucher");
  const [typed, setTyped] = useState<Typed>(NOTHING_TYPED);
  const [preview, setPreview] = useState<AdvanceVoucherPreview | null>(null);
  const [reading, setReading] = useState(true);
  const [issuing, setIssuing] = useState(false);
  const [error, setError] = useState("");
  const dates = useDateProblems();
  const asked = useRef(0);

  const typedAmount = typed.amount === null ? null : paiseFromRupeeInput(typed.amount);
  const amountUnread = kind === "refund_voucher" && typed.amount !== null && typedAmount === null;

  const ask = useCallback((): AdvanceVoucherAsk => ({
    client_id: clientId, receipt_id: receiptId, kind, description: typed.description ?? "",
    reverse_charge: kind === "receipt_voucher" && typed.reverseCharge,
    ...(kind === "refund_voucher" && typedAmount ? { amount_paise: typedAmount } : {}),
    ...(typed.number?.trim() ? { document_no: typed.number.trim() } : {}),
    ...(typed.date ? { document_date: typed.date } : {}),
  }), [clientId, receiptId, kind, typed, typedAmount]);

  const read = useCallback(async () => {
    // Only the newest question's answer is shown: a slow reply to what was typed before must not replace the reply to what is typed now.
    const mine = ++asked.current;
    setReading(true);
    try {
      const res = await api.advanceVouchers.preview(ask());
      if (mine !== asked.current) return;
      if (!res.success || !res.data) throw new Error(res.error ?? "The voucher could not be worked out.");
      setPreview(objectWithLists<AdvanceVoucherPreview>(res.data, "reasons"));
      setError("");
    } catch (e) {
      if (mine === asked.current) setError(failureSentence(e, "The voucher could not be worked out."));
    } finally {
      if (mine === asked.current) setReading(false);
    }
  }, [ask]);

  useEffect(() => {
    if (amountUnread) return undefined;
    const wait = setTimeout(() => { void read(); }, 300);
    return () => clearTimeout(wait);
  }, [read, amountUnread]);

  const choose = (next: AdvanceVoucherKind) => {
    if (next === kind) return;
    setKind(next); setTyped(NOTHING_TYPED); setPreview(null); setError(""); setReading(true);
  };
  const type = (part: Partial<Typed>) => { setError(""); setTyped((t) => ({ ...t, ...part })); };

  // What the preview is about: while the other kind's answer is still on its way nothing of the last one is drawn.
  const shown = preview?.kind === kind ? preview : null;
  const said = shown?.particulars ?? null;
  const issued = shown?.existing ?? null;
  const stop = !mayWrite || !said || !!issued || !!dates.first || amountUnread || said.gaps.length > 0 || (shown?.problems ?? []).length > 0;

  const issue = async () => {
    if (stop || !said || reading) return;
    setIssuing(true); setError("");
    try {
      // The number, day and amount sent are the ones on the screen, so what is issued is what was read.
      const res = await api.advanceVouchers.issue({ ...ask(), document_no: said.document_no, document_date: said.document_date,
        ...(kind === "refund_voucher" ? { amount_paise: said.amount_paise } : {}) });
      if (!res.success) throw new Error(res.error ?? "The voucher was not issued.");
      await read();
    } catch (e) {
      setError(failureSentence(e, "The voucher was not issued."));
    } finally {
      setIssuing(false);
    }
  };

  const download = async () => {
    if (!issued) return;
    setError("");
    try {
      await api.advanceVouchers.downloadPdf(clientId, issued.id, issued.document_no);
    } catch (e) {
      setError(failureSentence(e, "The voucher could not be downloaded."));
    }
  };

  return (
    <Drawer open ariaLabel={`Vouchers for ${receiptNo}`} title={<span className="font-sans">Vouchers for {receiptNo}</span>} widthClass="sm:max-w-xl" onClose={() => { if (!issuing) onClose(); }}>
      <div className="flex min-h-[calc(100%-3rem)] flex-col">
        <div className="flex-1 px-5 py-4 space-y-4">
          <div className="flex gap-2" role="group" aria-label="Which voucher">
            {KINDS.map((k) => (
              <button key={k.kind} type="button" aria-pressed={kind === k.kind} disabled={issuing} onClick={() => choose(k.kind)}
                className={`text-xs px-3 py-1.5 rounded-lg border ${kind === k.kind ? "bg-brand-dark text-white border-brand-dark" : "border-ps-border text-ps-body hover:bg-ps-bg"}`}>
                {k.label}
              </button>
            ))}
          </div>
          {shown && <p className="text-2xs text-ps-hint">{shown.section}, {shown.rule}</p>}
          {error && <Callout tone="problem">{error}</Callout>}
          {!shown && reading && <LoadingRegion label="Working out the voucher"><SkeletonText lines={4} /></LoadingRegion>}

          {issued && (
            <div className="bg-state-ready-surface border border-state-ready-border rounded-lg px-3 py-2 text-xs text-state-ready flex flex-wrap items-center gap-2">
              <Check size={13} className="shrink-0" />
              <span className="flex-1 min-w-40">Issued as <span className="font-mono">{issued.document_no}</span> on {formatDate(issued.document_date)}.</span>
              <Button variant="plain" size="none" type="button" onClick={download} className="text-xs underline text-link hover:text-link-hover">Download PDF</Button>
            </div>
          )}
          {shown && !shown.due && !issued && shown.reasons.length > 0 && (
            <div className="bg-ps-bg border border-ps-border rounded-lg px-3 py-2 text-xs text-ps-body space-y-1">
              {shown.reasons.map((r) => <p key={r}>{r}</p>)}
            </div>
          )}
          {!issued && <GapList gaps={shown?.gaps ?? []} tone="attention" title="Needed first" />}

          {said && !issued && (
            <>
              <label className="block text-xs text-ps-label">What the {kind === "receipt_voucher" ? "advance" : "refund"} is for
                <input value={typed.description ?? said.description} maxLength={300} disabled={!mayWrite}
                  onChange={(e) => type({ description: e.target.value })} className={`${BOX} mt-1`} />
              </label>
              {kind === "receipt_voucher" ? (
                <label className="flex items-start gap-2 text-xs text-ps-body">
                  <input type="checkbox" checked={typed.reverseCharge} disabled={!mayWrite} onChange={(e) => type({ reverseCharge: e.target.checked })} className="mt-0.5" />
                  The customer pays the tax on this supply (reverse charge)
                </label>
              ) : (
                <label className="block text-xs text-ps-label">Amount refunded (₹)
                  <input value={typed.amount ?? rupeeInputFromPaise(said.amount_paise)} inputMode="decimal" disabled={!mayWrite} aria-invalid={amountUnread || undefined}
                    onChange={(e) => type({ amount: e.target.value })} className={`${BOX} mt-1 tabular-nums`} />
                  {amountUnread && <span className="block mt-1 text-state-problem">This is not an amount.</span>}
                </label>
              )}
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <label className="text-xs text-ps-label">Voucher number
                  <input value={typed.number ?? said.document_no} disabled={!mayWrite} onChange={(e) => type({ number: e.target.value })} className={`${BOX} mt-1 font-mono`} />
                </label>
                <label className="text-xs text-ps-label">Date of issue
                  <DateInput value={typed.date ?? said.document_date} disabled={!mayWrite} onChange={(v) => type({ date: v })}
                    onStateChange={dates.watch("issued", "Date of issue")} className={`${BOX} mt-1`} />
                </label>
              </div>
            </>
          )}
          {said && <Figures kind={kind} said={(issued?.particulars_json ?? said)} />}
          {!issued && (shown?.problems ?? []).map((p) => <Callout key={p} tone="problem">{p}</Callout>)}
          {said && <StatutoryNotes gaps={issued ? [] : said.gaps} caveats={(issued?.particulars_json ?? said).caveats} />}
        </div>
        <div className="sticky bottom-0 bg-white px-5 py-3 border-t border-ps-border flex items-center justify-between gap-3">
          <p className="text-3xs text-ps-hint max-w-sm">Check it before issuing. Nothing is sent to any portal or to the customer.</p>
          <div className="flex gap-2 shrink-0">
            <button type="button" disabled={issuing} onClick={onClose} className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Close</button>
            {!issued && (
              <Button variant="plain" size="none" type="button" onClick={issue} disabled={stop || issuing || reading}
                className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
                {issuing ? "Issuing…" : "Issue voucher"}
              </Button>
            )}
          </div>
        </div>
      </div>
    </Drawer>
  );
}

function Figures({ kind, said }: { kind: AdvanceVoucherKind; said: NonNullable<AdvanceVoucherPreview["particulars"]> }) {
  const line = "flex justify-between gap-3";
  return (
    <div className="bg-ps-bg rounded-lg px-3 py-2 text-xs text-ps-body space-y-1" data-testid="voucher-figures">
      <div className={line}><span className="text-ps-label">{kind === "receipt_voucher" ? "From" : "To"}</span><span className="text-right">{said.recipient.name}{said.recipient.gstin ? `, ${said.recipient.gstin}` : ""}</span></div>
      {said.receipt_voucher && <div className={line}><span className="text-ps-label">Against receipt voucher</span><span className="font-mono">{said.receipt_voucher.no}</span></div>}
      <div className={`${line} font-semibold`}><span>{kind === "receipt_voucher" ? "Advance received" : "Amount refunded"}</span><span className="tabular-nums">{formatPaise(said.amount_paise)}</span></div>
      {said.taxes.length === 0
        ? <div className={line}><span className="text-ps-label">Tax charged</span><span>None</span></div>
        : <>
            <div className={line}><span className="text-ps-label">Taxable value included</span><span className="tabular-nums">{formatPaise(said.taxable_paise)}</span></div>
            {said.taxes.map((t) => <div key={t.head} className={line}><span className="text-ps-label">{t.head} included</span><span className="tabular-nums">{formatPaise(t.amount_paise)}</span></div>)}
          </>}
      {said.place_of_supply && <div className={line}><span className="text-ps-label">Place of supply</span><span>{said.place_of_supply.name} ({said.place_of_supply.code})</span></div>}
    </div>
  );
}

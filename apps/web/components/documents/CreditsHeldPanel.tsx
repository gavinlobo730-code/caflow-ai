"use client";

/**
 * What a customer or a supplier holds in credit, under their statement (POST-A-969): what is left of each receipt, payment and note, paying it back, and undoing what was put
 * against the wrong document. Every figure and every sentence about one is the server's (`services/party_refund_service.py`).
 */
import { useCallback, useEffect, useState } from "react";
import { apiCall, apiGet, getAuthToken } from "@/lib/invoices/shared";
import { useServerPreview } from "@/lib/api/useServerPreview";
import { objectWithLists } from "@/lib/api/shape";
import { amountReader, currencyAmountHint, currencyInputFromMinor } from "@/lib/money/currencyAmount";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { PAYMENT_MODES } from "@/lib/payments/modes";
import { formatMoney } from "@/lib/services/formatting";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input, Select } from "@/components/ui/field";
import { usePermissions } from "@/lib/auth/AuthContext";
import { PaymentAccountPicker } from "@/components/banking/PaymentAccountPicker";
import type { Body, Data } from "@/lib/api/contract";

type Held = NonNullable<Data<"GET /api/credits-held/{party}/{party_id}">>;
type Credit = Held["credits"][number];
type Plan = NonNullable<Data<"POST /api/credits-held/{party}/{party_id}/refund/preview">>;
type Party = "customer" | "supplier";

const CALLED = { receipt: "Receipt", credit_note: "Credit note", payment: "Payment", debit_note: "Debit note" } as const;

export function CreditsHeldPanel({ party, partyId, clientId, refreshKey, onChanged }: {
  party: Party; partyId: string; clientId: string; refreshKey?: unknown; onChanged: () => void;
}) {
  const [held, setHeld] = useState<Held | null>(null);
  const [unread, setUnread] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [paying, setPaying] = useState(false);
  const { flight, pending } = useSingleFlight();
  const { can } = usePermissions();

  const load = useCallback(async () => {
    setUnread(null);
    try {
      const res = await apiGet(`/api/credits-held/${party}/${partyId}?client_id=${clientId}`, await getAuthToken());
      if (!res.success) throw new Error(res.error ?? "What they hold in credit could not be read.");
      setHeld(res.data ? objectWithLists<Held>(res.data, "credits", "applications", "refunds") : null);
    } catch (e) { setUnread(e instanceof Error ? e.message : "What they hold in credit could not be read."); }
  }, [party, partyId, clientId]);
  useEffect(() => { load(); }, [load, refreshKey]);

  const changed = (words: string) => { setSaid(words); setFailed(null); load(); onChanged(); };

  const takeBack = (a: Held["applications"][number]) => flight.run(async () => {
    if (!await confirmDialog({ title: `Take ${a.number ?? "this"} off ${a.document_no}?`, confirmLabel: "Take it off",
      message: `${a.document_no} will be owed ${formatMoney(a.amount, a.currency, a.minor_unit)} more, and ${a.number ?? "the credit"} will have it to give again.` })) return;
    try {
      const res = await apiCall(`/api/credits-held/applications/${a.kind}/${a.allocation_id}/take-back`, "POST", undefined, await getAuthToken());
      if (!res.success) throw new Error(res.error ?? "That was not taken back.");
      changed(`${a.number ?? "The credit"} was taken off ${a.document_no}.`);
    } catch (e) { setFailed(e instanceof Error ? e.message : "That was not taken back."); }
  });

  const undo = (r: Held["refunds"][number]) => flight.run(async () => {
    if (!await confirmDialog({ title: `Undo refund ${r.number}?`, confirmLabel: "Undo the refund",
      message: "Its entry is reversed, and the money is their credit again. Undo it only if the bank did not move it." })) return;
    try {
      const res = await apiCall(`/api/credits-held/refunds/${r.id}/undo`, "POST", undefined, await getAuthToken());
      if (!res.success) throw new Error(res.error ?? "The refund was not undone.");
      changed(`Refund ${r.number} was undone.`);
    } catch (e) { setFailed(e instanceof Error ? e.message : "The refund was not undone."); }
  });

  if (unread) return (
    <Callout tone="problem">{unread} <button type="button" onClick={load} className="underline">Try again</button></Callout>
  );
  if (!held || (!held.credits.length && !held.applications.length && !held.refunds.length)) return said ? <Callout tone="note">{said}</Callout> : null;
  const may = can("accounting", "write");
  return (
    <section className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm" aria-label="What they hold in credit">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div>
          <p className="text-sm font-semibold text-ps-ink">What they hold in credit</p>
          <p className="text-2xs text-ps-hint">{held.credits.length ? `${formatMoney(held.left_paise, "INR", 2)} against no ${party === "customer" ? "invoice" : "bill"}.` : "Nothing is left."}</p>
        </div>
        {may && held.credits.length > 0 && (
          <Button size="sm" variant="outline" onClick={() => setPaying(true)}>{party === "customer" ? "Pay it back" : "Record money back"}</Button>
        )}
      </div>
      {said && <Callout tone="note">{said}</Callout>}
      {failed && <Callout tone="problem">{failed}</Callout>}
      <ul className="text-xs divide-y divide-ps-border">
        {held.credits.map((c) => (
          <li key={c.id} className="py-1.5 flex justify-between gap-3">
            <span className="text-ps-body">{CALLED[c.kind]} <span className="font-mono">{c.number}</span> of {formatDate(c.date)}</span>
            <span className="font-mono text-ps-ink">{formatMoney(c.left, c.currency, c.minor_unit)} left</span>
          </li>
        ))}
        {held.applications.map((a) => (
          <li key={a.allocation_id} className="py-1.5 flex justify-between gap-3">
            <span className="text-ps-body">{CALLED[a.kind]} <span className="font-mono">{a.number}</span> put against <span className="font-mono">{a.document_no}</span> on {formatDate(a.applied_on)}</span>
            <span className="font-mono text-ps-ink">{formatMoney(a.amount, a.currency, a.minor_unit)}
              {may && <button type="button" disabled={pending} onClick={() => takeBack(a)} className="ml-3 font-sans text-link hover:text-link-hover underline disabled:opacity-40">Take back</button>}
            </span>
          </li>
        ))}
        {held.refunds.map((r) => (
          <li key={r.id} className="py-1.5 flex justify-between gap-3">
            <span className="text-ps-body">Refund <span className="font-mono">{r.number}</span> on {formatDate(r.date)}{r.reference_no ? ` · ${r.reference_no}` : ""}</span>
            <span className="font-mono text-ps-ink">{formatMoney(r.amount, r.currency, r.minor_unit)}
              {can("accounting", "approve") && <button type="button" disabled={pending} onClick={() => undo(r)} className="ml-3 font-sans text-link hover:text-link-hover underline disabled:opacity-40">Undo</button>}
            </span>
          </li>
        ))}
      </ul>
      {paying && <PayBack party={party} partyId={partyId} clientId={clientId} credits={held.credits} onClose={() => setPaying(false)}
        onSaved={(words) => { setPaying(false); changed(words); }} />}
    </section>
  );
}

function PayBack({ party, partyId, clientId, credits, onClose, onSaved }: {
  party: Party; partyId: string; clientId: string; credits: Credit[]; onClose: () => void; onSaved: (words: string) => void;
}) {
  const [amounts, setAmounts] = useState<Record<string, string>>({});
  const [day, setDay] = useState(todayIstISO());
  const [rupees, setRupees] = useState("");
  const [bank, setBank] = useState("");
  const [mode, setMode] = useState("");
  const [reference, setReference] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const dates = useDateProblems();

  const typed = credits.map((c) => ({ ...c, amount: amountReader(true, c.minor_unit)(amounts[c.id] ?? "") }));
  const chosen = typed.filter((c) => (c.amount ?? 0) > 0);
  const abroad = chosen.find((c) => c.currency !== "INR")?.currency;
  const moved = abroad ? paiseFromRupeeInput(rupees) : null;
  const ready = chosen.length > 0 && typed.every((c) => c.amount !== null) && !!day && (!abroad || (moved ?? 0) > 0);
  const body = ready ? { client_id: clientId, refund_date: day, ...(abroad ? { rupees_paise: moved } : {}),
    credits: chosen.map((c) => ({ kind: c.kind, credit_id: c.id, amount: c.amount ?? 0 })) } : null;
  const preview = useServerPreview<Plan>(`/api/credits-held/${party}/${partyId}/refund/preview`, body satisfies Body<"POST /api/credits-held/{party}/{party_id}/refund/preview"> | null, "What this would do could not be worked out.");

  async function save() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    if (!body) return;
    if (!mode) { setErr("Choose how the money was paid: the mode."); return; }
    setSaving(true); setErr(null);
    try {
      const res = await apiCall(`/api/credits-held/${party}/${partyId}/refund`, "POST",
        { ...body, payment_mode: mode as (typeof PAYMENT_MODES)[number], bank_account_id: bank || null, reference_no: reference.trim() || null } satisfies Body<"POST /api/credits-held/{party}/{party_id}/refund">, await getAuthToken());
      const done = res.data as Data<"POST /api/credits-held/{party}/{party_id}/refund">;
      if (!res.success || !done) throw new Error(res.error ?? "The refund was not recorded.");
      onSaved(`Refund ${done.refund_no} recorded. ${done.why}`);
    } catch (e) { setErr(e instanceof Error ? e.message : "The refund was not recorded."); }
    finally { setSaving(false); }
  }

  return (
    <Modal title={party === "customer" ? "Pay their credit back" : "Record money back from the supplier"} maxWidthClass="max-w-[620px]" onClose={() => { if (!saving) onClose(); }}>
      <div className="space-y-3">
        <ul className="space-y-2">
          {typed.map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-3 text-xs">
              <span className="text-ps-body">{CALLED[c.kind]} <span className="font-mono">{c.number}</span>, {formatMoney(c.left, c.currency, c.minor_unit)} left</span>
              <span className="flex items-center gap-1.5">
                <Input value={amounts[c.id] ?? ""} type="text" inputMode="decimal" aria-label={`Amount of ${c.number}`} size="sm" invalid={c.amount === null} className="w-28 text-right"
                  onChange={(e) => setAmounts((was) => ({ ...was, [c.id]: e.target.value }))} />
                <button type="button" className="text-3xs px-1.5 py-1 border border-ps-border rounded text-ps-label hover:bg-ps-bg"
                  onClick={() => setAmounts((was) => ({ ...was, [c.id]: currencyInputFromMinor(c.left, c.minor_unit) }))}>All</button>
              </span>
            </li>
          ))}
        </ul>
        {typed.some((c) => c.amount === null) && <p className="text-3xs text-state-problem">{currencyAmountHint(abroad ?? "INR", 2)}</p>}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label htmlFor="refund-date" className="block text-xs font-medium text-ps-label mb-1">Date</label>
            <DateInput id="refund-date" value={day} onChange={setDay} onStateChange={dates.watch("refund", "Date")} notAfter={todayIstISO()} anchor={todayIstISO()} size="sm" />
          </div>
          {abroad && (
            <div>
              <label htmlFor="refund-rupees" className="block text-xs font-medium text-ps-label mb-1">Rupees the bank moved</label>
              <Input id="refund-rupees" value={rupees} onChange={(e) => setRupees(e.target.value)} type="text" inputMode="decimal" size="sm" invalid={!!rupees && !moved} />
            </div>
          )}
          <div>
            <label htmlFor="refund-mode" className="block text-xs font-medium text-ps-label mb-1">Mode</label>
            <Select id="refund-mode" value={mode} onChange={(e) => setMode(e.target.value)} size="sm">
              <option value="">Choose</option>
              {PAYMENT_MODES.map((m) => <option key={m} value={m}>{m.toUpperCase()}</option>)}
            </Select>
          </div>
          <PaymentAccountPicker clientId={clientId} value={bank} onChange={setBank} label={party === "customer" ? "Paid From" : "Deposited Into"} paymentMode={mode} />
          <div>
            <label htmlFor="refund-reference" className="block text-xs font-medium text-ps-label mb-1">Reference No.</label>
            <Input id="refund-reference" value={reference} onChange={(e) => setReference(e.target.value)} placeholder="UTR / cheque no." maxLength={100} size="sm" />
          </div>
        </div>
        {preview.error ? <Callout tone="problem">{preview.error}</Callout>
          : <p className="text-2xs text-ps-body" aria-live="polite">{preview.loading ? "Working it out…" : preview.data?.why ?? ""}</p>}
        {err && <Callout tone="problem">{err}</Callout>}
      </div>
      <div className="flex justify-end gap-2 border-t border-ps-border pt-3">
        <Button variant="outline" size="sm" disabled={saving} onClick={onClose}>Cancel</Button>
        <Button size="sm" onClick={save} disabled={saving || preview.loading || !preview.data}>{saving ? "Recording…" : "Record the refund"}</Button>
      </div>
    </Modal>
  );
}

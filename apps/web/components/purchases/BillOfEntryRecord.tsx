"use client";

/**
 * A posted Bill of Entry: its items, the payment of a deferred duty, and any refund of duty (POST-B-197, POST-B-198). What is owed, by when, what is left to claim
 * and what each claim means are the server's.
 */
import { useState, type ReactNode } from "react";
import { api, type BillOfEntry, type BillOfEntryAuthorities, type BillOfEntryLine, type CustomsRefundClaim } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, unreadableBoxesSentence } from "@/lib/money/rupeeInput";
import { AccountLookup, type AccountLike } from "@/components/lookups/AccountLookup";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Drawer } from "@/components/ui/drawer";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import type { Answer } from "@/lib/api/contract";

interface Shared { clientId: string; row: BillOfEntry; accounts: AccountLike[]; authorities: BillOfEntryAuthorities | null; onChanged: (said: string) => void }

export function BillOfEntryRecord({ onClose, ...shared }: Shared & { onClose: () => void }) {
  const { row } = shared;
  const lines = arrayOrEmpty<BillOfEntryLine>(row.lines);
  return (
    <Drawer open title={<span className="font-sans">Bill of Entry {row.be_number}</span>} ariaLabel={`Bill of Entry ${row.be_number}`} widthClass="sm:max-w-2xl" onClose={onClose}>
      <div className="px-5 py-4 space-y-5 text-xs">
        <p className="text-ps-label">
          Dated {formatDate(row.be_date)}{row.port_code ? `, ${row.port_code}` : ""}. Assessed at {formatPaise(row.total_paise)}: {formatPaise(row.non_creditable_duty_paise)} of
          duty and {formatPaise(row.creditable_igst_paise)} of IGST credit.
        </p>
        {lines.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-2xs">
              <thead>
                <tr className="bg-ps-bg text-left text-ps-label border-b border-ps-border">
                  <th className="py-1.5 pr-2 font-semibold">Item</th><th className="py-1.5 pr-2 font-semibold">Tariff item</th><th className="py-1.5 pr-2 font-semibold">Quantity</th>
                  <th className="py-1.5 pr-2 font-semibold text-right">Value</th><th className="py-1.5 pr-2 font-semibold text-right">Basic duty</th>
                  <th className="py-1.5 font-semibold text-right">IGST</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {lines.map((l) => (
                  <tr key={l.id}>
                    <td className="py-1.5 pr-2">{l.description ?? "—"}</td><td className="py-1.5 pr-2 font-mono">{l.hsn_code ?? "—"}</td>
                    <td className="py-1.5 pr-2">{l.quantity === null ? "—" : `${l.quantity} ${l.uqc ?? ""}`}</td>
                    <td className="py-1.5 pr-2 text-right tabular-nums">{formatPaise(l.assessable_value_paise)}</td>
                    <td className="py-1.5 pr-2 text-right tabular-nums">{formatPaise(l.basic_customs_duty_paise)}</td>
                    <td className="py-1.5 text-right tabular-nums">{formatPaise(l.igst_paise)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {row.deferral && <DeferredDuty {...shared} />}
        <DutyRefunds {...shared} />
      </div>
    </Drawer>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return <section aria-label={title} className="border-t border-ps-border pt-3 space-y-3"><h3 className="text-xs font-semibold text-ps-ink">{title}</h3>{children}</section>;
}

function Ledger({ id, label, accounts, value, onChange, hint }: { id: string; label: string; accounts: AccountLike[]; value: string; onChange: (id: string) => void; hint?: string }) {
  return (
    <div>
      <label htmlFor={id} className="block text-xs font-medium text-ps-label mb-1">{label}</label>
      <AccountLookup accounts={accounts} value={value} onChange={onChange} id={id} ariaLabel={label} placeholder="— Choose account —" />
      {hint && <p className="text-3xs text-ps-hint mt-1">{hint}</p>}
    </div>
  );
}

function DeferredDuty({ clientId, row, accounts, authorities, onChanged }: Shared) {
  const [paidOn, setPaidOn] = useState("");
  const [from, setFrom] = useState("");
  const [interest, setInterest] = useState("");
  const [interestTo, setInterestTo] = useState("");
  const [reference, setReference] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();
  const dates = useDateProblems();
  const state = row.deferral;
  if (!state) return null;

  async function pay() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    const unreadable = unreadableBoxesSentence([["Interest charged", interest]]);
    if (unreadable) { setErr(unreadable); return; }
    const sure = await confirmDialog({ title: `Record the duty on ${row.be_number} as paid?`, confirmLabel: "Record it",
      message: "It posts the payment, and the tax on this Bill of Entry becomes credit from that day. A posted entry cannot be rewritten." });
    if (!sure) return;
    setBusy(true); setErr(null);
    try {
      const res = await api.billsOfEntry.payDuty(row.id, clientId, {
        paid_on: paidOn, paid_from_account_id: from, interest_paise: paiseFromRupeeInput(interest) ?? 0, interest_account_id: interestTo || null, reference: reference.trim() || null });
      if (!res.success) throw new Error(res.error ?? "Couldn't record the payment.");
      onChanged(`The duty on Bill of Entry ${row.be_number} is recorded as paid.`);
    } catch (e) {
      setErr(failureSentence(e, "Couldn't record the payment.", "write"));
    } finally { setBusy(false); }
  }

  return (
    <Part title="Deferred duty">
      <p className={state.days_late > 0 && !state.is_paid ? "text-state-problem" : "text-ps-body"}>{state.sentence}</p>
      {!state.is_paid && (
        <>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <label className="text-xs font-medium text-ps-label">Paid on
              <DateInput id="boe-duty-paid-on" max={todayIstISO()} notAfter={todayIstISO()} value={paidOn} onChange={setPaidOn} onStateChange={dates.watch("paid_on", "Paid on", { afterMax: true })} className="px-2.5 py-1.5" />
            </label>
            <Ledger id="boe-duty-paid-from" label="Paid from" accounts={accounts} value={from} onChange={setFrom} />
            <Field label="Interest charged (₹)" hint={authorities?.interest_is_typed}><Input inputMode="decimal" value={interest} onChange={(e) => setInterest(e.target.value)} /></Field>
            <Ledger id="boe-duty-interest-to" label="Interest to" accounts={accounts} value={interestTo} onChange={setInterestTo} hint="Only where interest was charged." />
            <Field label="Challan or reference"><Input value={reference} onChange={(e) => setReference(e.target.value)} /></Field>
          </div>
          {err && <Callout tone="problem">{err}</Callout>}
          <Button size="sm" flight={flight} onClick={() => pay()} disabled={busy || !paidOn || !from}>{busy ? "Recording…" : "Record the payment"}</Button>
        </>
      )}
    </Part>
  );
}

function DutyRefunds(shared: Shared) {
  const { row, authorities } = shared;
  const position = row.refund;
  const [adding, setAdding] = useState(false);
  if (!position) return null;
  const claims = arrayOrEmpty<CustomsRefundClaim>(position.claims);
  if (claims.length === 0 && position.left_to_claim_paise === 0) return null;
  return (
    <Part title="Refund of duty">
      {position.left_to_claim_paise > 0 && (
        <p className="text-ps-body">
          {formatPaise(position.left_to_claim_paise)} of duty and interest is left to claim.{position.apply_before ? ` The ordinary claim is made before ${formatDate(position.apply_before)}.` : ""}
        </p>
      )}
      {claims.map((c) => <ClaimCard key={c.id} claim={c} {...shared} />)}
      {adding ? <NewClaim {...shared} onClose={() => setAdding(false)} />
        : position.left_to_claim_paise > 0 && authorities && (
          <button type="button" onClick={() => setAdding(true)} className="px-2.5 py-1 text-2xs border border-ps-border rounded-lg text-ps-body hover:bg-ps-bg">Record a claim</button>
        )}
    </Part>
  );
}

type Basis = Answer<"POST /api/bills-of-entry/{be_id}/refunds", "basis">;

function NewClaim({ clientId, row, authorities, onChanged, onClose }: Shared & { onClose: () => void }) {
  const bases = arrayOrEmpty<BillOfEntryAuthorities["refund_bases"][number]>(authorities?.refund_bases);
  const [appliedOn, setAppliedOn] = useState("");
  const [amount, setAmount] = useState("");
  const [basis, setBasis] = useState<Basis | "">("");
  const [basisDate, setBasisDate] = useState("");
  const [reason, setReason] = useState("");
  const [passedOn, setPassedOn] = useState("");
  const [reference, setReference] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();
  const dates = useDateProblems();
  const dayLabel = bases.find((b) => b.value === basis)?.day_label ?? null;

  async function save() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    const paise = paiseFromRupeeInput(amount);
    if (paise === null) { setErr("Enter the amount claimed in rupees, for example 4000 or 4000.50."); return; }
    if (!basis) { setErr("Choose why it is refundable: the time to claim is counted from a different day for each."); return; }
    setBusy(true); setErr(null);
    try {
      const res = await api.billsOfEntry.claimRefund(row.id, clientId, {
        applied_on: appliedOn, amount_paise: paise, basis, basis_date: (dayLabel && basisDate) || null, reason: reason.trim(), passed_on: passedOn === "" ? null : passedOn === "yes",
        reference: reference.trim() || null });
      if (!res.success) throw new Error(res.error ?? "Couldn't record the claim.");
      onChanged(`The refund claim on Bill of Entry ${row.be_number} is recorded.`);
    } catch (e) {
      setErr(failureSentence(e, "Couldn't record the claim.", "write"));
    } finally { setBusy(false); }
  }

  return (
    <div className="rounded-lg border border-ps-border p-3 space-y-3">
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <label className="text-xs font-medium text-ps-label">Applied on
          <DateInput id="boe-refund-applied-on" max={todayIstISO()} notAfter={todayIstISO()} value={appliedOn} onChange={setAppliedOn} onStateChange={dates.watch("applied_on", "Applied on", { afterMax: true })} className="px-2.5 py-1.5" />
        </label>
        <Field label="Amount claimed (₹)"><Input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
        <Field label="Why it is refundable"><Select value={basis} onChange={(e) => setBasis(e.target.value as Basis)}><option value="">Choose</option>{bases.map((b) => <option key={b.value} value={b.value}>{b.label}</option>)}</Select></Field>
        {dayLabel && (
          <label className="text-xs font-medium text-ps-label">{dayLabel}
            <DateInput id="boe-refund-basis-date" max={todayIstISO()} notAfter={todayIstISO()} value={basisDate} onChange={setBasisDate} onStateChange={dates.watch("basis_date", dayLabel, { afterMax: true })} className="px-2.5 py-1.5" />
          </label>
        )}
        <Field label="Was the duty passed on to buyers?" hint={authorities?.passed_on}>
          <Select value={passedOn} onChange={(e) => setPassedOn(e.target.value)}><option value="">Not known yet</option><option value="no">No, the client bore it</option><option value="yes">Yes</option></Select>
        </Field>
        <Field label="Application number"><Input value={reference} onChange={(e) => setReference(e.target.value)} /></Field>
      </div>
      <Field label="Reason"><Textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
      {err && <Callout tone="problem">{err}</Callout>}
      <div className="flex gap-2">
        <Button size="sm" flight={flight} onClick={() => save()} disabled={busy || !appliedOn || !reason.trim()}>{busy ? "Saving…" : "Save the claim"}</Button>
        <Button size="sm" variant="ghost" onClick={onClose} disabled={busy}>Cancel</Button>
      </div>
    </div>
  );
}

function ClaimCard({ claim, clientId, row, accounts, onChanged }: Shared & { claim: CustomsRefundClaim }) {
  const [open, setOpen] = useState(false);
  const [decidedOn, setDecidedOn] = useState("");
  const [receivedOn, setReceivedOn] = useState("");
  const [received, setReceived] = useState("");
  const [fund, setFund] = useState("");
  const [interest, setInterest] = useState("");
  const [into, setInto] = useState("");
  const [outOf, setOutOf] = useState(row.duty_expense_account_id ?? "");
  const [interestTo, setInterestTo] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();
  const dates = useDateProblems();

  async function send(work: () => Promise<{ success: boolean; error?: string | null }>, said: string, failed: string) {
    setBusy(true); setErr(null);
    try {
      const res = await work();
      if (!res.success) throw new Error(res.error ?? failed);
      onChanged(said);
    } catch (e) {
      setErr(failureSentence(e, failed, "write"));
    } finally { setBusy(false); }
  }

  async function decide() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    const unreadable = unreadableBoxesSentence([["Refund received", received], ["Credited to the Fund", fund], ["Interest received", interest]]);
    if (unreadable) { setErr(unreadable); return; }
    await send(() => api.billsOfEntry.decideRefund(row.id, claim.id, clientId, {
      decided_on: decidedOn, received_on: receivedOn || null, received_paise: paiseFromRupeeInput(received) ?? 0, to_the_fund_paise: paiseFromRupeeInput(fund) ?? 0,
      interest_paise: paiseFromRupeeInput(interest) ?? 0, received_in_account_id: into || null, credit_account_id: outOf || null, interest_account_id: interestTo || null,
    }), "The outcome of the claim is recorded.", "Couldn't record the outcome.");
  }

  async function withdraw() {
    const sure = await confirmDialog({ title: "Remove this claim?", message: "Only a claim recorded by mistake is removed. Nothing is posted or unposted.", confirmLabel: "Remove", danger: true });
    if (sure) await send(() => api.billsOfEntry.withdrawRefund(row.id, claim.id, clientId), "The claim is removed.", "Couldn't remove the claim.");
  }

  return (
    <div className="rounded-lg border border-ps-border p-3 space-y-2">
      <p className="text-ps-ink">
        <span className="font-semibold">{formatPaise(claim.amount_paise)}</span> claimed on {formatDate(claim.applied_on)}{claim.application_reference ? `, ${claim.application_reference}` : ""}.{" "}
        <span className="font-semibold">{claim.outcome}</span>
        {claim.received_paise > 0 && ` ${formatPaise(claim.received_paise)}${claim.interest_paise > 0 ? ` with ${formatPaise(claim.interest_paise)} of interest` : ""} on ${formatDate(claim.received_on)}`}
      </p>
      <p className="text-2xs text-ps-label">{claim.basis_label}. {claim.reason}</p>
      {arrayOrEmpty<string>(claim.notes).map((n, i) => <p key={i} className="text-2xs text-ps-label">{n}</p>)}
      {!claim.decided_on && !open && (
        <div className="flex gap-3">
          <button type="button" onClick={() => setOpen(true)} disabled={busy} className="text-2xs text-brand hover:underline">Record how it ended</button>
          <Button variant="plain" size="none" flight={flight} onClick={() => withdraw()} disabled={busy} className="text-2xs text-state-problem hover:underline">Remove this claim</Button>
        </div>
      )}
      {!claim.decided_on && open && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <label className="text-xs font-medium text-ps-label">Customs decided on
              <DateInput id="boe-refund-decided-on" max={todayIstISO()} notAfter={todayIstISO()} value={decidedOn} onChange={setDecidedOn} onStateChange={dates.watch("decided_on", "Customs decided on", { afterMax: true })} className="px-2.5 py-1.5" />
            </label>
            <label className="text-xs font-medium text-ps-label">Money received on
              <DateInput id="boe-refund-received-on" max={todayIstISO()} notAfter={todayIstISO()} value={receivedOn} onChange={setReceivedOn} onStateChange={dates.watch("received_on", "Money received on", { afterMax: true })} className="px-2.5 py-1.5" />
            </label>
            <Field label="Refund received (₹)"><Input inputMode="decimal" value={received} onChange={(e) => setReceived(e.target.value)} /></Field>
            <Field label="Interest received (₹)"><Input inputMode="decimal" value={interest} onChange={(e) => setInterest(e.target.value)} /></Field>
            <Field label="Credited to the Fund (₹)" hint="Where Customs held that buyers bore the duty."><Input inputMode="decimal" value={fund} onChange={(e) => setFund(e.target.value)} /></Field>
            <Ledger id="boe-refund-into" label="Received in" accounts={accounts} value={into} onChange={setInto} />
            <Ledger id="boe-refund-out-of" label="Duty taken back out of" accounts={accounts} value={outOf} onChange={setOutOf} />
            <Ledger id="boe-refund-interest-to" label="Interest to" accounts={accounts} value={interestTo} onChange={setInterestTo} hint="Only where interest was paid." />
          </div>
          <p className="text-2xs text-ps-hint">Leave every amount empty if Customs refused the claim.</p>
          <div className="flex gap-2">
            <Button size="sm" flight={flight} onClick={() => decide()} disabled={busy || !decidedOn}>{busy ? "Recording…" : "Record the outcome"}</Button>
            <Button size="sm" variant="ghost" onClick={() => setOpen(false)} disabled={busy}>Cancel</Button>
          </div>
        </div>
      )}
      {err && <Callout tone="problem">{err}</Callout>}
    </div>
  );
}

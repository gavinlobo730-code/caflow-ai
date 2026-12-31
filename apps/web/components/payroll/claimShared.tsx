"use client";

/** The parts of an expense claim that the practice's screen and the employee's own page both draw (POST-B-149). What may be claimed, its limits and its tax are the server's. */
import { useRef, useState } from "react";
import type { ClaimableKind, ClaimDecision, ClaimRow, FlexiblePlan } from "@/lib/api/claims";
import type { UploadProgress as Sent } from "@/lib/api/uploadWithProgress";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { LABEL } from "@/components/payroll/leaveShared";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { UploadProgress } from "@/components/ui/upload-progress";

const SAID: Record<ClaimRow["status"], string> = {
  asked: "Waiting to be decided", approved: "Approved", refused: "Refused", withdrawn: "Taken back", cancelled: "Cancelled",
};

/** "Asha: ₹2,000.00, Taxi to a client (Client visits), spent on 02 Dec 2026". */
export function claimInWords(c: ClaimRow, whose: boolean): string {
  return `${whose ? `${c.name ?? "An employee"}: ` : ""}${formatPaise(c.amount_paise)}, ${c.what} (${c.kind ?? "a kind no longer kept"}), spent on ${formatDate(c.spent_on)}`;
}

export function claimState(c: ClaimRow): string {
  const part = c.status === "approved" && c.approved_paise !== null && c.approved_paise !== c.amount_paise ? ` for ${formatPaise(c.approved_paise)}` : "";
  const paid = c.payment === "paid" ? `, paid with the salary of ${c.pay_month_words}` : c.payment === "left_out" ? `, left out of the salary of ${c.pay_month_words}`
    : c.payment === "to_pay" ? `, to be paid with the salary of ${c.pay_month_words}` : "";
  return `${SAID[c.status]}${part}${c.decided_by_name ? ` by ${c.decided_by_name}` : ""}${paid}${c.decision_note ? `. ${c.decision_note}` : ""}`;
}

/** What a person should know of a kind before they claim. */
export function kindInWords(k: ClaimableKind): string {
  const limits = [k.month_limit_paise ? `${formatPaise(k.month_limit_paise)} a month` : "", k.year_limit_paise ? `${formatPaise(k.year_limit_paise)} a year` : ""].filter(Boolean);
  return [k.tax_words, limits.length ? `Up to ${limits.join(" and ")}` : "", k.is_flexible ? "Comes out of the flexible benefit" : "", k.needs_bill ? "A bill is needed" : "No bill is needed"]
    .filter(Boolean).join(". ") + ".";
}

/** One claim: what it was for, when, how much, and the bill. `before` is what a screen asks above it (whose claim it is). */
export function ClaimForm({ kinds, busy, action, before, ready = true, onSend, onCancel }: {
  kinds: ClaimableKind[]; busy: boolean; action: string; before?: React.ReactNode; ready?: boolean;
  onSend: (form: FormData, onProgress: (p: Sent) => void) => Promise<void>; onCancel: () => void;
}) {
  const [kindId, setKindId] = useState("");
  const [on, setOn] = useState("");
  const [amount, setAmount] = useState("");
  const [what, setWhat] = useState("");
  const [bill, setBill] = useState<File | null>(null);
  const [sent, setSent] = useState<Sent | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const kind = kinds.find((k) => k.id === kindId);

  async function send() {
    if (dates.first) { dates.refuseWith(setProblem); return; }
    if (!on) { setProblem("Type the day the money was spent."); return; }
    const paise = paiseFromRupeeInput(amount);
    if (paise === null || paise <= 0) { setProblem("The amount is not an amount."); return; }
    if (kind?.needs_bill && !bill) { setProblem("Attach the bill: a photo or a PDF."); return; }
    setProblem(null);
    const form = new FormData();
    form.set("kind_id", kindId);
    form.set("spent_on", on);
    form.set("amount_paise", String(paise));
    form.set("what", what.trim());
    if (bill) form.set("bill", bill);
    try {
      await onSend(form, setSent);
    } finally {
      setSent(null);
    }
  }

  return (
    <fieldset disabled={busy} className="rounded-xl border border-ps-border p-3 space-y-3">
      <legend className="px-1 text-2xs font-semibold text-ps-ink">{action}</legend>
      {problem && <Callout tone="problem">{problem}</Callout>}
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        {before}
        <label className={LABEL}>Kind of claim
          <Select value={kindId} onChange={(e) => setKindId(e.target.value)} size="sm" className="mt-1">
            <option value="">Choose</option>
            {kinds.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
          </Select>
        </label>
        <label className={LABEL}>Day it was spent
          <DateInput id="claim-spent-on" value={on} onChange={setOn} notAfter={todayIstISO()} onStateChange={dates.watch("claim-spent-on", "Day it was spent", { afterMax: true })}
            size="sm" className="mt-1" />
        </label>
        <label className={LABEL}>Amount (₹)
          <Input type="text" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} size="sm" className="mt-1" />
        </label>
        <label className={LABEL}>What it was for
          <Input value={what} maxLength={300} onChange={(e) => setWhat(e.target.value)} size="sm" className="mt-1" />
        </label>
        <label className={`${LABEL} sm:col-span-2`}>The bill, as a photo or a PDF{kind && !kind.needs_bill ? " (optional)" : ""}
          <input ref={picker} type="file" accept=".pdf,.png,.jpg,.jpeg,.webp,.heic" onChange={(e) => setBill(e.target.files?.[0] ?? null)}
            className="border border-ps-border rounded-lg px-2 py-1.5 text-xs outline-hidden focus:border-brand w-full mt-1 bg-white" />
        </label>
      </div>
      {kind && <p className="text-2xs text-ps-label">{kindInWords(kind)}</p>}
      <UploadProgress progress={sent} what="the bill" />
      <div className="flex items-center gap-3">
        <Button size="sm" flight={flight} disabled={busy || !kindId || !amount.trim() || !what.trim() || !ready} onClick={() => send()}>{busy ? "Saving…" : action}</Button>
        <button type="button" onClick={onCancel} className="text-2xs text-ps-body hover:underline">Cancel</button>
      </div>
    </fieldset>
  );
}

/** A claim waiting for somebody: approve all of it or part, or refuse it with why. The month is asked for only where the practice decides. */
export function DecideClaim({ row, busy, choosesMonth, certificate, onOpenBill, onDecide }: {
  row: ClaimRow; busy: boolean; choosesMonth: boolean; certificate: string | null; onOpenBill: () => Promise<void>; onDecide: (body: ClaimDecision) => Promise<void>;
}) {
  const [part, setPart] = useState("");
  const [month, setMonth] = useState("");
  const [note, setNote] = useState("");
  const { flight } = useSingleFlight();
  const typed = part.trim() === "" ? null : paiseFromRupeeInput(part);
  const wrong = part.trim() !== "" && (typed === null || typed <= 0);
  return (
    <section aria-label={claimInWords(row, true)} className="border-t border-ps-border pt-3 text-xs text-ps-body space-y-2">
      <p className="font-medium text-ps-ink">{claimInWords(row, true)}</p>
      {row.has_bill
        ? <OpenBill name={row.bill_name} onOpen={onOpenBill} />
        : <p className="text-2xs text-ps-label">No bill came with it.</p>}
      {row.is_work && certificate && <p className="text-2xs text-ps-label">{certificate}</p>}
      <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>Amount approved (leave empty for all of it)
          <Input type="text" inputMode="decimal" value={part} onChange={(e) => setPart(e.target.value)} size="sm" className="mt-1" aria-invalid={wrong} />
        </label>
        {choosesMonth && (
          <label className={LABEL}>Salary month that pays it (empty: the next one)
            <Input type="month" value={month} onChange={(e) => setMonth(e.target.value)} size="sm" className="mt-1" />
          </label>
        )}
        <label className={LABEL}>Note (needed to refuse it, or to approve part)
          <Input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} size="sm" className="mt-1" />
        </label>
      </div>
      {wrong && <p role="alert" className="text-2xs text-state-problem">That is not an amount.</p>}
      <div className="flex items-center gap-3">
        <Button size="sm" flight={flight} disabled={busy || wrong}
          onClick={() => onDecide({ approve: true, approved_paise: typed, note: note.trim() || null, ...(choosesMonth ? { pay_month: month || null } : {}) })}>Approve</Button>
        <Button size="sm" variant="outline" flight={flight} disabled={busy} onClick={() => onDecide({ approve: false, approved_paise: null, note: note.trim() || null })}>Refuse</Button>
      </div>
    </section>
  );
}

export function OpenBill({ name, onOpen }: { name: string | null; onOpen: () => Promise<void> }) {
  const { flight } = useSingleFlight();
  return <Button variant="plain" size="none" flight={flight} className="text-2xs text-link hover:underline" onClick={() => onOpen()}>Open the bill{name ? `: ${name}` : ""}</Button>;
}

/** What a plan has, in one line for each part, and what is left of it. */
export function PlanInWords({ plan }: { plan: FlexiblePlan }) {
  return (
    <dl className="space-y-1 text-xs text-ps-body">
      {plan.parts.map((p) => (
        <div key={p.kind_id} className="flex justify-between gap-3">
          <dt>{p.kind ?? "A kind no longer kept"}</dt><dd>{formatPaise(p.claimed_paise)} claimed of {formatPaise(p.chosen_paise)}</dd>
        </div>
      ))}
      <div className="flex justify-between gap-3 font-medium text-ps-ink"><dt>Of the year&apos;s {formatPaise(plan.total_paise)}, not yet approved</dt><dd>{formatPaise(plan.left_paise)}</dd></div>
      {plan.payout_words && (
        <div className="text-2xs text-ps-label">
          {formatPaise(plan.payout_paise ?? 0)} that was not claimed {plan.payment === "paid" ? "was" : plan.payment === "left_out" ? "was left out though it was to be" : "is to be"} paid with
          the salary of {plan.payout_words}.
        </div>
      )}
    </dl>
  );
}

/** How a year's benefit is divided among the flexible kinds. Each box is a sum for the year. */
export function PlanParts({ kinds, start, onChange }: { kinds: { id: string; name: string }[]; start: Record<string, number>; onChange: (typed: Record<string, string>) => void }) {
  const [typed, setTyped] = useState<Record<string, string>>(() => Object.fromEntries(kinds.map((k) => [k.id, start[k.id] ? rupeeInputFromPaise(start[k.id]) : ""])));
  return (
    <>
      {kinds.map((k) => (
        <label key={k.id} className={LABEL}>{k.name}, for the year (₹)
          <Input type="text" inputMode="decimal" value={typed[k.id] ?? ""} onChange={(e) => { const now = { ...typed, [k.id]: e.target.value }; setTyped(now); onChange(now); }} size="sm" className="mt-1" />
        </label>
      ))}
    </>
  );
}

/** The typed parts as paise, or null where one is not an amount. An empty box is a part of nothing. */
export function readTheParts(typed: Record<string, string>): Record<string, number> | null {
  const out: Record<string, number> = {};
  for (const [id, text] of Object.entries(typed)) {
    if (text.trim() === "") continue;
    const paise = paiseFromRupeeInput(text);
    if (paise === null || paise < 0) return null;
    out[id] = paise;
  }
  return out;
}

/** Open a bill's short link in its own tab. */
export async function openBill(read: () => Promise<{ success: boolean; data?: { download_url: string } | null; error?: string | null }>): Promise<void> {
  const res = await read();
  if (!res.success || !res.data?.download_url) throw new Error(res.error || "The bill could not be opened.");
  window.open(res.data.download_url, "_blank", "noopener,noreferrer");
}

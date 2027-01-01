"use client";

/**
 * WHAT IS TAKEN OUT BETWEEN THE COMPANIES (POST-B-191, POST-A-982; AS 21, paragraphs 16 and 17): each an amount off one line and off another, in words. What the companies' own books
 * say they sold and owe each other is read on asking and starts an adjustment; none is made by itself, because two books that do not agree are for a person to settle.
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { Field, Input, Select } from "@/components/ui/field";
import { consolidationApi, type AdjustmentKind, type GroupAdjustment, type GroupOf, type PairBetween } from "@/lib/api/consolidation";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/services/formatting";

const KINDS: Record<AdjustmentKind, string> = {
  balance: "A balance they owe each other", transaction: "A sale, rent or interest between them", unrealised_profit: "Profit on goods still held", dividend: "A dividend between them",
  policy: "Bringing a company onto the group's policies", cash: "Cash one paid another, in the cash flow statement", other: "Anything else",
};
/** What the two lines of a movement of cash are: the amount comes off the line it came in on, and is put back on the one it went out on. */
const CASH = { debit: "The line it came in on", credit: "The line it went out on" } as const;
interface Form { id: string | null; kind: AdjustmentKind; debit: string; credit: string; amount: string; words: string; sharedBy: string }
const EMPTY: Form = { id: null, kind: "transaction", debit: "", credit: "", amount: "", words: "", sharedBy: "" };

export function GroupAdjustments({ clientId, financialYear, group, adjustments, mayWrite, onChanged }: {
  clientId: string; financialYear: string; group: GroupOf; adjustments: GroupAdjustment[]; mayWrite: boolean; onChanged: () => Promise<void>;
}) {
  const [f, setF] = useState<Form | null>(null);
  const [found, setFound] = useState<{ financial_year: string; pairs: PairBetween[]; notes: string[] } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const set = (part: Partial<Form>) => setF((was) => (was ? { ...was, ...part } : was));
  /** The cash flow statement has lines of its own, so those chosen from the other two do not stay. */
  const choose = (kind: AdjustmentKind) => set({ kind, ...((kind === "cash") !== (f?.kind === "cash") ? { debit: "", credit: "", sharedBy: "" } : {}) });
  const between = found?.financial_year === financialYear ? found : null;

  async function look() {
    setProblem(null);
    try {
      const res = await consolidationApi.between(clientId, financialYear);
      if (!res.success || !res.data) throw new Error(res.error ?? "The companies' books could not be compared.");
      setFound(objectWithLists<{ financial_year: string; pairs: PairBetween[]; notes: string[] }>(res.data, "pairs", "notes"));
    } catch (e) {
      setProblem(failureSentence(e, "The companies' books could not be compared.", "read"));
    }
  }

  async function write(send: () => Promise<{ success: boolean; error?: string | null }>, fallback: string) {
    setProblem(null);
    try {
      const res = await send();
      if (!res.success) throw new Error(res.error ?? fallback);
      setF(null);
      await onChanged();
    } catch (e) {
      setProblem(failureSentence(e, fallback, "write"));
    }
  }
  async function save(form: Form) {
    const amount = paiseFromRupeeInput(form.amount);
    if (amount === null || amount <= 0) { setProblem("Type the amount in rupees, above nil."); return; }
    const body = { client_id: clientId, financial_year: financialYear, kind: form.kind, debit: form.debit, credit: form.credit, amount_paise: amount, words: form.words.trim(), shared_by: form.sharedBy || null };
    await write(() => (form.id ? consolidationApi.changeAdjustment(form.id, body) : consolidationApi.addAdjustment(body)), "The adjustment was not saved.");
  }
  async function remove(a: GroupAdjustment) {
    if (!(await confirmDialog({ title: "Remove this adjustment?", message: `${a.words}, ${formatPaise(a.amount_paise)}. The amount goes back into the group's figures.`, confirmLabel: "Remove", danger: true }))) return;
    await write(() => consolidationApi.removeAdjustment(clientId, a.id), "The adjustment was not removed.");
  }

  const options = (title: string, of: readonly { line: string }[]) => <optgroup label={title}>{of.map((l) => <option key={l.line} value={l.line}>{l.line}</option>)}</optgroup>;
  const line = (label: string, key: "debit" | "credit") => (
    <Field label={f?.kind === "cash" ? CASH[key] : label} required>
      <Select value={f?.[key] ?? ""} onChange={(e) => set({ [key]: e.target.value })}>
        <option value="">Choose a line</option>
        {f?.kind === "cash" ? options(CASH[key], group.lines.cash) : (
          <>{options("Balance sheet", group.lines.balance_sheet)}{options("Profit and loss", group.lines.profit_and_loss)}{options("The group's own", group.lines.own)}</>
        )}
      </Select>
    </Field>
  );
  const named = (id: string | null) => group.members.find((m) => m.id === id)?.name;
  const start = (kind: AdjustmentKind, debit: string, credit: string, paise: number, words: string) => setF({ ...EMPTY, kind, debit, credit, amount: rupeeInputFromPaise(paise), words });
  return (
    <section className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm" aria-label="Taken out between the companies">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-ps-ink">Taken out between the companies</h3>
          <p className="text-2xs text-ps-label mt-0.5">What they sold and owe each other, and the profit on goods one still holds from another, is taken out in full. The investment itself is taken out for you.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" flight={flight} onClick={() => look()}>Find what is between them</Button>
          {mayWrite && !f && <Button size="sm" variant="secondary" onClick={() => setF(EMPTY)}>Add an adjustment</Button>}
        </div>
      </div>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {between && <Between found={between} start={mayWrite ? start : null} />}
      {f && (
        <fieldset className="rounded-xl border border-ps-border p-3 space-y-3">
          <legend className="px-1 text-2xs font-semibold text-ps-ink">{f.id ? "Change the adjustment" : "Add an adjustment"}</legend>
          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            <Field label="What it is"><Select value={f.kind} onChange={(e) => choose(e.target.value as AdjustmentKind)}>{Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></Field>
            {line("Debit", "debit")}{line("Credit", "credit")}
            <Field label="Amount, in rupees" required><Input value={f.amount} inputMode="decimal" className="text-right" onChange={(e) => set({ amount: e.target.value })} /></Field>
            <Field label="In words" required><Input value={f.words} maxLength={500} onChange={(e) => set({ words: e.target.value })} /></Field>
            {f.kind !== "cash" && <Field label="Whose profit it changes" hint="Name a subsidiary where its outside owners bear their part, such as the profit on goods it sold to the parent.">
              <Select value={f.sharedBy} onChange={(e) => set({ sharedBy: e.target.value })}><option value="">The owners of the parent&apos;s alone</option>{group.members.filter((m) => m.kind === "subsidiary").map((m) => <option key={m.id} value={m.id}>{m.name}&apos;s</option>)}</Select>
            </Field>}
          </div>
          <div className="flex items-center gap-3">
            <Button size="sm" flight={flight} disabled={!f.debit || !f.credit || !f.amount.trim() || !f.words.trim()} onClick={() => save(f)}>Save</Button>
            <button type="button" onClick={() => { setF(null); setProblem(null); }} className="text-2xs text-ps-body hover:underline">Cancel</button>
          </div>
        </fieldset>
      )}
      {adjustments.length === 0 && !f && <p className="text-xs text-ps-label">Nothing is taken out for this year but the investment.</p>}
      {adjustments.length > 0 && (
        <ul className="divide-y divide-ps-border text-xs text-ps-body">
          {adjustments.map((a) => (
            <li key={a.id} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2">
              <span><span className="text-ps-ink">{a.words}</span>: {a.kind === "cash" ? `cash, in on ${a.debit}, out on ${a.credit}` : `debit ${a.debit}, credit ${a.credit}`}{named(a.shared_by) ? `, shared by ${named(a.shared_by)}'s outside owners` : ""}</span>
              <span className="flex items-baseline gap-3 whitespace-nowrap"><span className="tabular-nums text-ps-ink">{formatPaise(a.amount_paise)}</span>
                {mayWrite && <button type="button" className="text-2xs text-link hover:underline" aria-label={`Change ${a.words}`}
                  onClick={() => setF({ id: a.id, kind: a.kind, debit: a.debit, credit: a.credit, amount: rupeeInputFromPaise(a.amount_paise), words: a.words, sharedBy: a.shared_by ?? "" })}>Change</button>}
                {mayWrite && <Button variant="plain" size="none" flight={flight} className="text-2xs text-state-problem hover:underline" aria-label={`Remove ${a.words}`} onClick={() => remove(a)}>Remove</Button>}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Between({ found, start }: { found: { pairs: PairBetween[]; notes: string[] }; start: ((kind: AdjustmentKind, debit: string, credit: string, paise: number, words: string) => void) | null }) {
  /** One question put to both books: what the seller's say and what the buyer's do, or that one of them does not know the other. */
  const said = (p: PairBetween, sellers: number, buyers: number) => `${p.seller_has_it ? formatPaise(sellers) : "not a customer"} in ${p.seller}'s books, ${p.buyer_has_it ? formatPaise(buyers) : "not a supplier"} in ${p.buyer}'s`;
  return (
    <div className="rounded-lg bg-ps-bg p-3 space-y-2 text-xs text-ps-body" role="status">
      {found.pairs.length === 0 && <p>The books kept here show nothing sold or owed between the companies this year.</p>}
      {found.pairs.map((p) => (
        <div key={`${p.seller}-${p.buyer}`} className="space-y-1">
          <p className="text-ps-ink">{p.seller} to {p.buyer}</p>
          {p.jointly_controlled.length > 0 && <p className="text-2xs text-ps-label">{p.jointly_controlled.join(" and ")} {p.jointly_controlled.length > 1 ? "are" : "is"} in the group at the client&apos;s share, so that share of each amount is what is taken out.</p>}
          {(p.sold_paise !== 0 || p.bought_paise !== 0) && (
            <p>Sold before tax: {said(p, p.sold_paise, p.bought_paise)}.{" "}
              {start && p.sold_in_the_group_paise > 0 && <button type="button" className="text-2xs text-link hover:underline" aria-label={`Take out what ${p.seller} sold to ${p.buyer}`}
                onClick={() => start("transaction", "Revenue from operations", "Purchases of Stock-in-Trade", p.sold_in_the_group_paise, `Sold by ${p.seller} to ${p.buyer}`)}>Take it out</button>}</p>
          )}
          {(p.owed_to_the_seller_paise !== 0 || p.owed_by_the_buyer_paise !== 0) && (
            <p>Owed at the year end: {said(p, p.owed_to_the_seller_paise, p.owed_by_the_buyer_paise)}.{" "}
              {start && p.owed_in_the_group_paise > 0 && <button type="button" className="text-2xs text-link hover:underline" aria-label={`Take out what ${p.buyer} owes ${p.seller}`}
                onClick={() => start("balance", "Trade payables", "Trade receivables", p.owed_in_the_group_paise, `Owed by ${p.buyer} to ${p.seller}`)}>Take it out</button>}</p>
          )}
        </div>
      ))}
      {found.notes.map((n) => <p key={n} className="text-2xs text-ps-label">{n}</p>)}
    </div>
  );
}

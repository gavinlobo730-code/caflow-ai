"use client";

/**
 * What the AI read a sentence to ask for, laid out for the person to check (POST-B-087): a sales invoice, payment reminders or a
 * task. Nothing exists until a button here is pressed, and a press sends what is shown to the SAME route the invoice form, the
 * Remind button or the Tasks screen use, one document a press. The invoice's figures are the server's after every change; this
 * screen adds nothing up.
 */
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { useSaveKey } from "@/lib/api/saveKey";
import { EntityLookup } from "@/components/lookups/EntityLookup";
import { ServiceCataloguePicker } from "@/components/lookups/ServiceCataloguePicker";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import type { ServiceCatalogueItem } from "@/lib/catalogue/service";
import { editInvoiceHref } from "@/lib/invoices/workspaceNav";
import { formatPaise } from "@/lib/money/format";
import { AMOUNT_MAY_LOOK_LIKE, paiseFromRupeeInput, parseQuantity, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import type { Body } from "@/lib/api/contract";

interface Party { id: string; name: string; gstin?: string | null }
interface Line {
  what: string | null; service_catalogue_id: string | null; item_name: string | null; quantity: string; amount_paise: number | null; for_one: boolean | null; includes_gst: boolean | null; gst_percent_said: string | null;
  description: string | null; hsn_sac: string | null; gst_rate_bps: number | null; rate_paise: number | null; taxable_paise: number | null; tax_paise: number | null;
}
interface Totals { taxable_paise: number; cgst_paise: number; sgst_paise: number; igst_paise: number; total_paise: number; inter_state: boolean | null; why: string | null }
interface InvoiceDraft {
  kind: "invoice"; customer_id: string | null; customer_name: string | null; customers?: Party[]; invoice_no: string | null; invoice_date: string; due_date: string | null;
  lines: Line[]; totals: Totals; notes?: string[]; said: string[]; open: string[]; save: Body<"POST /api/sales-invoices/"> | null;
}
interface Reminder { id: string; invoice_no: string; due_date: string | null; days_overdue: number; outstanding_paise: number; reminder_number: number; last_reminded_at: string | null; subject: string; opening: string }
interface ReminderDraft { kind: "reminder"; customer_name: string; customer_email: string; from_name: string; invoices: Reminder[]; notes: string[] }
interface TaskDraft { kind: "task"; assignee: string; notes: string[]; save: Body<"POST /api/tasks"> }

const BOX = "mt-3 rounded-lg border border-ps-border bg-white p-3 text-xs text-ps-body";

/** The card for what was prepared, or nothing where the reply carried none (or one this screen does not know). */
export function DraftCard({ clientId, draft }: { clientId: string; draft: unknown }) {
  const kind = (draft as { kind?: string } | null)?.kind;
  if (kind === "invoice") {
    const d = objectWithLists<InvoiceDraft>(draft, "lines", "said", "open");
    return d && <InvoiceCard clientId={clientId} draft={d} />;
  }
  if (kind === "reminder") {
    const d = objectWithLists<ReminderDraft>(draft, "invoices", "notes");
    return d && <ReminderCard draft={d} />;
  }
  if (kind === "task") {
    const d = objectWithLists<TaskDraft>(draft, "notes");
    return d && d.save ? <TaskCard draft={d} /> : null;
  }
  return null;
}

function Notes({ lines }: { lines: string[] }) {
  return lines.length === 0 ? null : <ul className="mt-2 list-disc space-y-1 pl-4 text-ps-label">{lines.map((n) => <li key={n}>{n}</li>)}</ul>;
}

// ── a sales invoice ──────────────────────────────────────────────────────────

/** A line as the boxes hold it. The amount and the quantity stay text until they are read. */
interface TypedLine { item: Party | null; what: string; quantity: string; amount: string; forOne: boolean | null; includesGst: boolean | null; percentSaid: string | null }

const typedOf = (l: Line): TypedLine => ({
  item: l.service_catalogue_id ? { id: l.service_catalogue_id, name: l.item_name ?? "" } : null, what: l.what ?? "", quantity: String(l.quantity ?? "1"),
  amount: l.amount_paise === null ? "" : rupeeInputFromPaise(l.amount_paise), forOne: l.for_one ?? null, includesGst: l.includes_gst ?? null, percentSaid: l.gst_percent_said ?? null,
});

function InvoiceCard({ clientId, draft }: { clientId: string; draft: InvoiceDraft }) {
  const [worked, setWorked] = useState(draft);
  const [customer, setCustomer] = useState(draft.customer_id ?? "");
  const [customers, setCustomers] = useState<Party[]>(arrayOrEmpty<Party>(draft.customers));
  const [number, setNumber] = useState(draft.invoice_no ?? "");
  const [day, setDay] = useState(draft.invoice_date);
  const [lines, setLines] = useState<TypedLine[]>(() => draft.lines.map(typedOf));
  const [asking, setAsking] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [made, setMade] = useState<{ id: string; number: string } | null>(null);
  const dates = useDateProblems();
  const saveKey = useSaveKey();
  const first = useRef(true);

  // The whole list for the picker: the ones the words fitted are already there, and a failed read leaves them.
  useEffect(() => {
    let live = true;
    api.customers.list(clientId).then((r) => { const all = arrayOrEmpty<Party>(r.data); if (live && all.length) setCustomers(all); }).catch(() => {
      // Quiet: the customers the sentence fitted stay in the list, and the Sales screen has the rest.
    });
    return () => { live = false; };
  }, [clientId]);

  const unreadable = lines.flatMap((l, i) => [
    ...(l.amount.trim() && paiseFromRupeeInput(l.amount) === null ? [`Line ${i + 1}: ${AMOUNT_MAY_LOOK_LIKE}`] : []),
    ...(parseQuantity(l.quantity) ? [] : [`Line ${i + 1}: type the quantity as a number above zero, with up to three decimals.`]),
  ]);
  const cannotAsk = unreadable.length > 0 || !!dates.first || !day;

  // Every change is worked out by the server, a moment after the last key.
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    if (cannotAsk) return;
    setAsking(true);
    let live = true;
    const wait = setTimeout(async () => {
      try {
        const r = await api.assistant.draftFigures({
          client_id: clientId, customer_id: customer || null, invoice_no: number.trim() || null, invoice_date: day, due_date: draft.due_date,
          lines: lines.map((l) => ({
            service_catalogue_id: l.item?.id ?? null, what: l.what.trim() || null, quantity: l.quantity.trim(), amount_paise: l.amount.trim() ? paiseFromRupeeInput(l.amount) : null,
            for_one: l.forOne, includes_gst: l.includesGst, gst_percent_said: l.percentSaid,
          })),
        });
        const next = objectWithLists<InvoiceDraft>(r.data, "lines", "said", "open");
        if (!live) return;
        if (!next) throw new Error("The figures could not be read.");
        setWorked(next); setProblem(null);
      } catch (e) {
        if (live) setProblem(failureSentence(e, "The figures were not worked out again.", "read"));
      } finally { if (live) setAsking(false); }
    }, 450);
    return () => { live = false; clearTimeout(wait); setAsking(false); };
    // `draft.due_date` never changes for one card.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId, customer, number, day, lines, cannotAsk]);

  const save = async () => {
    if (dates.first) { dates.refuseWith(setProblem); return; }
    if (!worked.save || asking || cannotAsk) return;
    setProblem(null);
    try {
      const r = await api.salesInvoices.create(worked.save, saveKey.current());
      if (!r.success || !r.data?.id) throw new Error(r.error || "The invoice was not saved.");
      saveKey.renew();
      setMade({ id: r.data.id, number: r.data.invoice_no ?? number });
    } catch (e) { setProblem(failureSentence(e, "The invoice was not saved.")); }
  };

  if (made) {
    return (
      <div className={BOX} data-draft-card="invoice-saved" role="status">
        <p>Invoice {made.number} is saved as a draft. It is not issued: no tax is due on it and nothing is in the books until you issue it.</p>
        <Link href={editInvoiceHref(clientId, made.id)} className="mt-1 inline-block font-medium text-link hover:underline">Open the draft</Link>
      </div>
    );
  }

  const change = (i: number, part: Partial<TypedLine>) => setLines((was) => was.map((l, k) => (k === i ? { ...l, ...part } : l)));
  const t = worked.totals;
  const stillOpen = [...unreadable, ...(unreadable.length ? [] : worked.open)];
  return (
    <section className={BOX} data-draft-card="invoice" aria-label="The invoice as it was read">
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="sm:col-span-3">
          <span className="mb-1 block text-xs font-medium text-ps-label">Customer</span>
          <EntityLookup<Party> items={customers} value={customer} onChange={setCustomer} getId={(c) => c.id} getLabel={(c) => c.name} getSecondary={(c) => c.gstin ?? undefined} ariaLabel="Customer" size="sm" placeholder="Choose the customer" />
        </div>
        <Field label="Invoice number"><Input value={number} onChange={(e) => setNumber(e.target.value)} maxLength={16} /></Field>
        <div>
          <label htmlFor="draft-invoice-date" className="mb-1 block text-xs font-medium text-ps-label">Invoice date</label>
          <DateInput id="draft-invoice-date" value={day} onChange={setDay} onStateChange={dates.watch("draft-invoice-date", "Invoice date")} className="px-2 py-1.5" />
        </div>
        <div><span className="mb-1 block text-xs font-medium text-ps-label">Due</span><p className="py-1.5 text-sm">{draft.due_date ? formatDate(draft.due_date) : "By the customer's own terms"}</p></div>
      </div>
      {lines.map((l, i) => {
        const w = worked.lines[i];
        return (
          <fieldset key={i} className="mt-3 rounded-lg border border-ps-border p-2.5">
            <legend className="px-1 text-3xs font-medium text-ps-label">Line {i + 1}</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              <div>
                <span className="mb-1 block text-xs font-medium text-ps-label">Product or service</span>
                <ServiceCataloguePicker clientId={clientId} value={l.item as ServiceCatalogueItem | null} onPick={(item) => change(i, { item: { id: item.id, name: item.name } })} ariaLabel={`Product or service, line ${i + 1}`} />
              </div>
              <Field label="Words on the invoice" size="sm"><Input value={l.what} onChange={(e) => change(i, { what: e.target.value })} placeholder={l.item?.name ?? ""} maxLength={500} /></Field>
              <Field label="Quantity" size="sm"><Input inputMode="decimal" value={l.quantity} onChange={(e) => change(i, { quantity: e.target.value })} /></Field>
              <Field label="Amount in rupees" size="sm"><Input inputMode="decimal" value={l.amount} onChange={(e) => change(i, { amount: e.target.value })} placeholder={w?.rate_paise && !l.amount ? rupeeInputFromPaise(w.rate_paise) : ""} /></Field>
              <Field label="The amount is" size="sm">
                <Select value={l.includesGst === null ? "" : l.includesGst ? "with" : "before"} onChange={(e) => change(i, { includesGst: e.target.value === "with" })}>{l.includesGst === null && <option value="" disabled>Not stated</option>}<option value="before">before GST</option><option value="with">including GST</option></Select>
              </Field>
              {parseQuantity(l.quantity) !== 1 && (
                <Field label="And it is for" size="sm">
                  <Select value={l.forOne === null ? "" : l.forOne ? "one" : "all"} onChange={(e) => change(i, { forOne: e.target.value === "one" })}>{l.forOne === null && <option value="" disabled>Not stated</option>}<option value="one">one unit</option><option value="all">the whole line</option></Select>
                </Field>
              )}
            </div>
            {w?.taxable_paise != null && w.tax_paise != null && (
              <p className="mt-2 text-ps-label">{formatPaise(w.taxable_paise)} before GST, {formatPaise(w.tax_paise)} GST{w.hsn_sac ? `, code ${w.hsn_sac}` : ""}</p>
            )}
          </fieldset>
        );
      })}
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4" aria-busy={asking}>
        <div><dt className="text-ps-label">Before GST</dt><dd className="tabular-nums">{formatPaise(t.taxable_paise)}</dd></div>
        {t.inter_state === null
          ? <div><dt className="text-ps-label">GST</dt><dd className="tabular-nums">{formatPaise(t.cgst_paise + t.sgst_paise + t.igst_paise)}</dd></div>
          : t.inter_state
          ? <div><dt className="text-ps-label">IGST</dt><dd className="tabular-nums">{formatPaise(t.igst_paise)}</dd></div>
          : <><div><dt className="text-ps-label">CGST</dt><dd className="tabular-nums">{formatPaise(t.cgst_paise)}</dd></div><div><dt className="text-ps-label">SGST</dt><dd className="tabular-nums">{formatPaise(t.sgst_paise)}</dd></div></>}
        <div><dt className="text-ps-label">Total</dt><dd className="font-semibold tabular-nums">{formatPaise(t.total_paise)}</dd></div>
      </dl>
      <Notes lines={[...new Set([...arrayOrEmpty<string>(draft.notes), ...worked.said])]} />
      {stillOpen.length > 0 && <Callout tone="attention" className="mt-3">{stillOpen.length === 1 ? stillOpen[0] : <ul className="list-disc space-y-1 pl-4">{stillOpen.map((o) => <li key={o}>{o}</li>)}</ul>}</Callout>}
      {problem && <Callout tone="problem" className="mt-3">{problem}</Callout>}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button size="sm" onClick={save} disabled={!worked.save || asking || cannotAsk}>Save as a draft</Button>
        <span className="text-ps-label">{asking ? "Working out the figures…" : "It is issued only when you issue it, on the invoice itself."}</span>
      </div>
    </section>
  );
}

// ── payment reminders ────────────────────────────────────────────────────────

function ReminderCard({ draft }: { draft: ReminderDraft }) {
  return (
    <section className={BOX} data-draft-card="reminder" aria-label="The reminders that can be sent">
      <p>To {draft.customer_email}, in the name of {draft.from_name}, with the invoice attached where that is switched on.</p>
      <Notes lines={draft.notes} />
      <ul className="mt-2 space-y-2">{draft.invoices.map((inv) => <ReminderRow key={inv.id} inv={inv} address={draft.customer_email} />)}</ul>
    </section>
  );
}

function ReminderRow({ inv, address }: { inv: Reminder; address: string }) {
  const [sent, setSent] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const send = async () => {
    setProblem(null);
    try {
      const r = await api.salesInvoices.remind(inv.id);
      if (!r.success) throw new Error(r.error || "The reminder was not sent.");
      setSent(true);
    } catch (e) { setProblem(failureSentence(e, "The reminder was not sent.")); }
  };
  return (
    <li className="rounded-lg border border-ps-border p-2.5">
      <p className="font-medium text-ps-ink">{inv.invoice_no}: {formatPaise(inv.outstanding_paise)} owed, {inv.days_overdue} day{inv.days_overdue === 1 ? "" : "s"} late{inv.due_date ? ` (due ${formatDate(inv.due_date)})` : ""}</p>
      <p className="mt-1 text-ps-label">Subject: {inv.subject}</p>
      <p className="mt-0.5 text-ps-label">It begins: “{inv.opening}”</p>
      {inv.last_reminded_at && <p className="mt-0.5 text-ps-label">Last reminded on {formatDate(inv.last_reminded_at)}.</p>}
      {problem && <Callout tone="problem" className="mt-2">{problem}</Callout>}
      <div className="mt-2">{sent ? <p role="status">Sent to {address}.</p> : <Button size="sm" onClick={send} aria-label={`Send the reminder for ${inv.invoice_no}`}>Send this reminder</Button>}</div>
    </li>
  );
}

// ── a task ───────────────────────────────────────────────────────────────────

function TaskCard({ draft }: { draft: TaskDraft }) {
  const [title, setTitle] = useState(draft.save.title);
  const [made, setMade] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const save = async () => {
    if (!title.trim()) { setProblem("Say what is to be done."); return; }
    setProblem(null);
    try {
      const r = (await api.tasks.create({ ...draft.save, title: title.trim() })) as { success?: boolean; error?: string | null };
      if (!r.success) throw new Error(r.error || "The task was not saved.");
      setMade(true);
    } catch (e) { setProblem(failureSentence(e, "The task was not saved.")); }
  };
  if (made) return <div className={BOX} data-draft-card="task-saved" role="status"><p>The task is saved, for {draft.assignee}.</p><Link href="/tasks" className="mt-1 inline-block font-medium text-link hover:underline">Open Tasks</Link></div>;
  return (
    <section className={BOX} data-draft-card="task" aria-label="The task as it was read">
      <Field label="What is to be done"><Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} /></Field>
      <p className="mt-2">For {draft.assignee}. {draft.save.due_date ? `Due ${formatDate(draft.save.due_date)}.` : "No due date."} Priority: {draft.save.priority}.</p>
      <Notes lines={draft.notes} />
      {problem && <Callout tone="problem" className="mt-2">{problem}</Callout>}
      <Button size="sm" className="mt-3" onClick={save}>Save the task</Button>
    </section>
  );
}

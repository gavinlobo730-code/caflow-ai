"use client";

/**
 * Record a Bill of Entry, or correct one that is not posted (PUR-18, POST-B-197, POST-B-198). Every rule and every sentence of law is the server's, served by
 * /api/bills-of-entry/authorities.
 */
import { useEffect, useMemo, useState } from "react";
import { api, type BillOfEntry, type BillOfEntryAuthorities, type SupplierBillOffered } from "@/lib/api";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { unreadableBoxesSentence } from "@/lib/money/rupeeInput";
import { blankEntry, entryBoxes, entryOf, entryPayload, itemProblem, type EntryForm, type FigureKey } from "@/lib/purchases/billOfEntry";
import { AccountLookup, type AccountLike } from "@/components/lookups/AccountLookup";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Drawer } from "@/components/ui/drawer";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { BillOfEntryItems } from "@/components/purchases/BillOfEntryItems";
import { mainAction } from "@/lib/keys/onScreen";

const BOX = "w-full px-2.5 py-1.5 border border-ps-border rounded-lg";

export function BillOfEntryForm({ clientId, accounts, accountsUnread, authorities, editing, onClose, onSaved }: {
  clientId: string; accounts: AccountLike[]; accountsUnread: boolean; authorities: BillOfEntryAuthorities | null; editing: BillOfEntry | null;
  onClose: () => void; onSaved: (said: string) => void;
}) {
  const [form, setForm] = useState<EntryForm>(() => (editing ? entryOf(editing) : blankEntry(todayIstISO())));
  const [bills, setBills] = useState<{ rows: SupplierBillOffered[]; more: boolean; failed: boolean }>({ rows: [], more: false, failed: false });
  const [find, setFind] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const { flight } = useSingleFlight();
  // Text that is not a date reads as blank to the form (frontend_ux-19).
  const dates = useDateProblems();
  const set = (patch: Partial<EntryForm>) => setForm((f) => ({ ...f, ...patch }));

  useEffect(() => {
    let alive = true;
    const wait = setTimeout(() => {
      api.billsOfEntry.supplierBills(clientId, find.trim() || undefined)
        .then((r) => {
          const read = r.success ? objectWithLists<{ bills: SupplierBillOffered[]; more: boolean }>(r.data, "bills") : null;
          if (alive) setBills({ rows: arrayOrEmpty<SupplierBillOffered>(read?.bills), more: !!read?.more, failed: !read });
        })
        .catch(() => { if (alive) setBills({ rows: [], more: false, failed: true }); });
    }, find ? 300 : 0);
    return () => { alive = false; clearTimeout(wait); };
  }, [clientId, find]);

  const bill = useMemo(() => bills.rows.find((b) => b.id === form.purchase_bill_id) ?? null, [bills.rows, form.purchase_bill_id]);
  const dueDateIsTyped = form.is_deferred && !!form.returned_for_payment_on && !!authorities && form.returned_for_payment_on < authorities.due_dates_from;

  async function handleSave() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    if (!form.be_number.trim()) { setErr("The Bill of Entry number is required."); return; }
    const said = unreadableBoxesSentence(entryBoxes(form)) ?? itemProblem(form);
    if (said) { setErr(said); return; }
    setSaving(true);
    setErr(null);
    try {
      const body = entryPayload(form, clientId);
      const res = editing ? await api.billsOfEntry.update(editing.id, clientId, body) : await api.billsOfEntry.create(body);
      if (!res.success) throw new Error(res.error ?? "Couldn't save the Bill of Entry.");
      onSaved("Bill of Entry saved. Check the figures, then post it.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Couldn't save the Bill of Entry.");
    } finally {
      setSaving(false);
    }
  }

  const amount = (key: FigureKey, label: string, hint?: string) => (
    <label key={key} className="text-xs block">
      <span className="block text-ps-body mb-1">{label}</span>
      <input value={form[key]} inputMode="decimal" onChange={(e) => set({ [key]: e.target.value })} className={BOX} />
      {hint && <span className="block text-3xs text-ps-hint mt-1 leading-tight">{hint}</span>}
    </label>
  );
  const account = (id: string, label: string, key: "payment_account_id" | "duty_expense_account_id" | "tax_waiting_account_id", name: string, hint?: string) => (
    <div>
      <label htmlFor={id} className="block text-xs font-medium text-ps-body mb-1">{label}</label>
      <AccountLookup accounts={accounts} value={form[key]} onChange={(chosen) => set({ [key]: chosen })} id={id} ariaLabel={name} placeholder="— Choose account —" />
      {hint && <p className="text-3xs text-ps-hint mt-1 leading-tight">{hint}</p>}
    </div>
  );

  return (
    // The shared side sheet (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×)
    // is held while the Bill of Entry is being saved.
    <Drawer open title={<span className="font-sans">{editing ? `Bill of Entry ${editing.be_number}` : "Record a Bill of Entry"}</span>}
      ariaLabel={editing ? "Correct a Bill of Entry" : "Record a Bill of Entry"} widthClass="sm:max-w-2xl" onClose={() => { if (!saving) onClose(); }}>
      <div className="flex min-h-[calc(100%-3rem)] flex-col">
        <div className="flex-1 px-5 py-4 space-y-4">
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <label className="text-xs">
              <span className="block text-ps-body font-medium mb-1">Bill of Entry number *</span>
              <input value={form.be_number} onChange={(e) => set({ be_number: e.target.value })} placeholder="e.g. 1234567" className={`${BOX} font-mono`} />
            </label>
            <label className="text-xs">
              <span className="block text-ps-body font-medium mb-1">Date *</span>
              <DateInput id="boe-date" value={form.be_date} onChange={(iso) => set({ be_date: iso })} onStateChange={dates.watch("be_date", "Bill of Entry date")} className={BOX} />
            </label>
          </div>

          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <label className="text-xs">
              <span className="block text-ps-body font-medium mb-1">Port code</span>
              <input value={form.port_code} onChange={(e) => set({ port_code: e.target.value.toUpperCase() })} placeholder="INNSA1" className={`${BOX} font-mono`} />
              <span className="block text-3xs text-ps-hint mt-1 leading-tight">GSTR-2B keys the document on the port and the number together.</span>
            </label>
            <label className="text-xs flex items-end gap-2 pb-1.5">
              <input type="checkbox" checked={form.is_sez} onChange={(e) => set({ is_sez: e.target.checked })} className="rounded" id="boe-sez" />
              <span className="text-ps-body">From an SEZ unit or developer</span>
            </label>
          </div>

          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Field label="Supplier's bill for these goods"
              hint={bills.failed ? "The supplier's bills could not be read. Close this and open it again to try once more."
                : bills.more ? "Only the newest are listed. Type part of the bill's number to find an older one."
                : "The duty joins the cost of the goods on this bill when it is received."}>
              <Select value={form.purchase_bill_id} onChange={(e) => set({ purchase_bill_id: e.target.value })}>
                <option value="">Not recorded yet</option>
                {form.purchase_bill_id && !bill && <option value={form.purchase_bill_id}>The bill already chosen</option>}
                {bills.rows.map((b) => <option key={b.id} value={b.id}>{b.bill_no ?? "No number"}{b.vendor_name ? `, ${b.vendor_name}` : ""}{b.bill_date ? `, ${formatDate(b.bill_date)}` : ""}</option>)}
              </Select>
            </Field>
            <Field label="Find a bill by its number"><Input value={find} onChange={(e) => setFind(e.target.value)} /></Field>
          </div>

          {amount("assessable_value", "Assessable value (₹)", "Customs Act s.14 value — not the supplier invoice value. Recorded, never posted.")}

          <div className="border-t border-ps-border pt-3">
            <p className="text-2xs font-semibold text-ps-body mb-2">Input tax — reaches the return</p>
            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              {amount("igst", "IGST (₹)")}{amount("cess", "Compensation cess (₹)")}
              {amount("ineligible_igst", "of which blocked, s.17(5) (₹)")}{amount("ineligible_cess", "of which blocked, cess (₹)")}
            </div>
          </div>

          <div className="border-t border-ps-border pt-3">
            <p className="text-2xs font-semibold text-ps-body mb-2">Duty — cost, not credit</p>
            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              {amount("basic_customs_duty", "Basic customs duty (₹)")}{amount("social_welfare_surcharge", "Social welfare surcharge (₹)")}{amount("other_duty", "Other levies (₹)")}
            </div>
          </div>

          <BillOfEntryItems items={form.items} bill={bill} onChange={(items) => set({ items })} />

          <section aria-label="When the duty is paid" className="border-t border-ps-border pt-3 space-y-3">
            <label className="text-xs flex items-center gap-2">
              <input type="checkbox" checked={form.is_deferred} onChange={(e) => set({ is_deferred: e.target.checked })} className="rounded" />
              <span className="text-ps-body">The duty is paid later (this importer is allowed deferred payment)</span>
            </label>
            {form.is_deferred && (
              <>
                {authorities && <p className="text-3xs text-ps-hint leading-tight">{authorities.credit_waits}</p>}
                <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                  <Field label="Permission">
                    <Select value={form.deferral_class} onChange={(e) => set({ deferral_class: e.target.value })}>
                      <option value="">Choose one</option>
                      {arrayOrEmpty<BillOfEntryAuthorities["deferral_classes"][number]>(authorities?.deferral_classes).map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                    </Select>
                  </Field>
                  <label className="text-xs">
                    <span className="block text-ps-body font-medium mb-1">Returned for payment on</span>
                    <DateInput id="boe-returned-on" max={todayIstISO()} notAfter={todayIstISO()} value={form.returned_for_payment_on} onChange={(iso) => set({ returned_for_payment_on: iso })}
                      onStateChange={dates.watch("returned_on", "Returned for payment on", { afterMax: true })} className={BOX} />
                  </label>
                  {dueDateIsTyped && (
                    <label className="text-xs">
                      <span className="block text-ps-body font-medium mb-1">Duty due on</span>
                      <DateInput id="boe-due-on" value={form.duty_due_on} onChange={(iso) => set({ duty_due_on: iso })} onStateChange={dates.watch("due_on", "Duty due on")} className={BOX} />
                      <span className="block text-3xs text-ps-hint mt-1 leading-tight">The due date is worked out only for one returned on or after {formatDate(authorities?.due_dates_from ?? "")}.</span>
                    </label>
                  )}
                </div>
              </>
            )}
          </section>

          <div className="border-t border-ps-border pt-3 space-y-3">
            {accountsUnread && (
              <p role="alert" className="text-3xs text-state-problem">
                The client&apos;s accounts could not be read, so none can be chosen below. That is not a client with no accounts: reload this page before saving.
              </p>
            )}
            {form.is_deferred
              ? account("boe-payment-account", "Duty owed in", "payment_account_id", "Liability account the duty is owed in", "A liability account. It is cleared when the duty is paid.")
              : account("boe-payment-account", "Paid from", "payment_account_id", "Account the duty was paid from")}
            {form.is_deferred && account("boe-waiting-account", "Tax waits in", "tax_waiting_account_id", "Asset account the tax waits in until the duty is paid",
              "An asset account of its own, not one of the input credit ledgers.")}
            {account("boe-duty-account", "Duty and surcharge to", "duty_expense_account_id", "Account the customs duty belongs to",
              "\"Customs Duty\" is seeded for this. The goods take it from there when the supplier's bill is received.")}
          </div>

          <Field label="Notes"><Textarea value={form.notes} rows={2} onChange={(e) => set({ notes: e.target.value })} /></Field>
        </div>

        {err && (
          <p role="alert" className="mx-5 mb-3 rounded-lg px-3 py-2 text-xs bg-state-problem-surface border border-state-problem-border text-state-problem">{err}</p>
        )}
        <div className="sticky bottom-0 bg-white px-5 py-3 border-t border-ps-border flex justify-end gap-2">
          <button disabled={saving} onClick={onClose} className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
          <Button variant="plain" size="none" flight={flight} {...mainAction()} onClick={() => handleSave()} disabled={saving}
            className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
            {saving ? "Saving…" : "Save"}
          </Button>
        </div>
      </div>
    </Drawer>
  );
}

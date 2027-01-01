"use client";

/**
 * Product/Service create/edit dialog — shared by ProductServiceManagerPanel
 * (opened from a Sales Invoice line's "+ Add Product/Service" overlay) and
 * the Sales Invoice's inline "+ Create Product/Service" flow (Final Invoice
 * Workflow Alignment: "Everything billed should exist as a Product or
 * Service" — there is ONE creation workflow, not a separate path per caller).
 *
 * Only Name is mandatory; everything else (description, kind, HSN/SAC, GST,
 * selling/purchase price, unit, category) is optional. HSN/SAC is browsed
 * from the firm's own HSN/SAC Library (HsnLookup) — never free-typed.
 *
 * `onSaved` hands back the full saved item (not just a toast string) so an
 * inline caller (the invoice) can auto-select it and fill the line; the
 * management page derives its own toast text from the returned item.
 */
import { Button } from "@/components/ui/button";
import { useEffect, useMemo, useState } from "react";
import { todayIstISO } from "@/lib/dates/format";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { Loader2 } from "lucide-react";
import { Modal } from "@/components/ui/modal";
import { api, type ApiResp } from "@/lib/api/index";
import { HsnLookup } from "@/components/lookups/HsnLookup";
import { RateListHint } from "@/components/gst/RateListNotes";
import { gstRateOptions, gstRateToPercent } from "@/lib/invoices/shared";
import { gstRatePercentFromSelect } from "@/lib/invoices/rateChosen";
import { UQC_CODES } from "@/lib/constants/uqc";
import {
  validateServiceForm, serviceFormToEdit, serviceFormToPayload, serviceToForm,
  type ServiceCatalogueItem, type CatalogueKind, type ServiceFormInput,
} from "@/lib/catalogue/service";
import { Callout } from "@/components/ui/callout";
import { IncomeLedgerPicker, IncomeLedgersUnread, useIncomeLedgers } from "@/components/invoices/incomeLedgers";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select, Textarea } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatPaise } from "@/lib/money/format";
import { mainAction } from "@/lib/keys/onScreen";

const EMPTY_FORM: ServiceFormInput = {
  name: "", description: "", kind: "", hsn_sac: "", gstRate: null,
  rate: "", purchasePrice: "", category: "", notes: "", incomeAccountId: "",
  unit: "", openingQty: "", openingCost: "", openingBalanceDate: "",
  alternateUnit: "", unitsPerAlternate: "", reorderLevel: "",
};

const inputCls = "w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-hidden focus:ring-2 focus:ring-brand";

export function ProductServiceFormModal({
  clientId, existing, seedName, onClose, onSaved, onError, onNotice,
}: {
  clientId: string;
  existing: ServiceCatalogueItem | null;
  /** Prefills Name from a search query that didn't match anything. */
  seedName?: string;
  onClose: () => void;
  onSaved: (item: ServiceCatalogueItem) => void;
  onError: (msg: string) => void;
  /** Where a sentence about something the save did NOT do goes (the opening stock was not recorded): the product IS saved, so it is not an error
   *  and a host shows it the way it shows its other "succeeded, with a consequence" sentences (an amber toast, the stock notice). A host that
   *  passes none gets it through `onError`, which is a red message for something that is not a failure: every host in the product passes one. */
  onNotice?: (msg: string) => void;
}) {
  const [form, setForm] = useState<ServiceFormInput>(
    existing ? serviceToForm(existing) : { ...EMPTY_FORM, name: seedName ?? "" },
  );
  const [attempted, setAttempted] = useState(false);
  const rated = useMemo(() => ({ hsn_sac: form.hsn_sac, gst_rate: form.gstRate }), [form.hsn_sac, form.gstRate]);
  // A blank opening date defaults to the client's financial-year start, so text that is not a date would have dated the opening stock to a
  // day nobody chose: it is refused in the date's own sentence (frontend_ux-19).
  const dates = useDateProblems();
  const [saving, setSaving] = useState(false);
  // Shown INSIDE the modal, next to Create/Save — a save failure must never be
  // visible only via onError, since a caller may surface that somewhere the CA
  // isn't looking (e.g. a page-level banner behind this very modal on the
  // Sales Invoice's inline "+ Create Product/Service" flow). onError still
  // fires too, for callers that also want a toast or similar.
  const [saveError, setSaveError] = useState<string | null>(null);
  // Suggestions only; a failure here leaves the box a plain text input, which
  // is exactly what it was before. Never blocks the form.
  const [itemGroups, setItemGroups] = useState<string[]>([]);
  useEffect(() => {
    let live = true;
    api.inventory.itemGroups({ client_id: clientId })
      .then((r) => { if (live && r.success) setItemGroups(arrayOrEmpty<{ group: string }>(objectOrNull<{ groups?: unknown }>(r.data)?.groups).map((g) => g.group)); })
      .catch(() => { /* suggestions only: the box stays a plain text input, as the note above says */ });
    return () => { live = false; };
  }, [clientId]);
  const incomeLedgers = useIncomeLedgers(clientId, true);
  const v = validateServiceForm(form);
  // Opening balance is a one-time seed (idempotent server-side, but re-
  // showing the original opening fields once real stock movements exist
  // would look editable when it no longer is) — once stock is on hand, show
  // the current running state instead.
  const stockAlreadyStarted = !!existing && (existing.stock_qty_units ?? 0) > 0;

  function set<K extends keyof ServiceFormInput>(k: K, val: ServiceFormInput[K]) {
    setForm((p) => ({ ...p, [k]: val }));
    setSaveError(null);
  }

  function fail(msg: string) {
    setSaveError(msg);
    onError(msg);
  }

  async function submit() {
    setAttempted(true);
    if (!v.ok) return;
    if (dates.first) { dates.refuseWith(setSaveError); return; }
    setSaving(true);
    setSaveError(null);
    try {
      // The item as it was opened goes with an edit, so a box the person emptied is sent as "take this away" (POST-A-399).
      const res = existing
        ? ((await api.serviceCatalogue.update(existing.id, serviceFormToEdit(form, existing))) as ApiResp<ServiceCatalogueItem>)
        : ((await api.serviceCatalogue.create(serviceFormToPayload(form, clientId))) as ApiResp<ServiceCatalogueItem>);
      if (!res.success || !res.data) throw new Error(res.error ?? "Save failed");
      if (res.data.duplicate) { fail(`"${form.name.trim()}" already exists for this client.`); return; }
      onSaved(res.data);
      // The product is saved; its opening stock may not have been recorded. The server says so in its own sentence and the form shows it as
      // written, after the "saved" it follows, so a stock figure that did not land is never read as "created" (POST-A-092).
      const said = res.data.opening_stock?.message;
      if (said) (onNotice ?? onError)(said);
    } catch (e) {
      fail(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title={existing ? "Edit Product/Service" : "New Product/Service"} onClose={() => { if (!saving) (onClose)(); }} maxWidthClass="max-w-md">
        <Field label="Name" error={attempted ? v.errors.name : undefined}>
          <Input autoFocus value={form.name} onChange={(e) => set("name", e.target.value)} placeholder="e.g. Statutory Audit, Steel Rod" className="py-1.5" />
        </Field>
        <Field label="Description (optional)">
          <Input value={form.description} onChange={(e) => set("description", e.target.value)} placeholder="Line description shown on the invoice" className="py-1.5" />
        </Field>
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <Field label="Kind" error={attempted ? v.errors.kind : undefined}>
            {/* The server fixes the kind when the item is added: its stock, its unit and the lines that named it follow from it. A box that let a person
                change it on a saved item said "updated" and changed nothing (POST-A-033). */}
            <Select value={form.kind} disabled={!!existing} onChange={(e) => set("kind", e.target.value as CatalogueKind)} className="py-1.5">
              {!form.kind && <option value="">Choose</option>}
              <option value="service">Service</option>
              <option value="good">Product</option>
              <option value="capital_good">Capital good (bought to keep, not stocked)</option>
            </Select>
            {existing && (
              <span className="block text-2xs text-ps-hint">Set when the item is added. To change it, archive this item and add it again.</span>
            )}
          </Field>
          <Field label="Item group (optional)">
            {/* A DATALIST, not a select: the groups this client already uses
                are OFFERED so two spellings of one group stop becoming two
                groups in every report, and typing a new one is still how the
                first group is created. The list is the server's — `category`
                has been free text since migration 180 and nothing ever
                collected the distinct values. */}
            <Input value={form.category} onChange={(e) => set("category", e.target.value)}
              list="ps-item-groups" placeholder="e.g. Raw Material" className="py-1.5" />
            <datalist id="ps-item-groups">
              {itemGroups.map((g) => <option key={g} value={g} />)}
            </datalist>
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <Field label="HSN/SAC (optional)">
            <HsnLookup value={form.hsn_sac} onChange={(val) => set("hsn_sac", val)}
              onPick={(p) => { if (p.gst_rate_bps != null) set("gstRate", gstRateToPercent(p.gst_rate_bps)); }}
              type={form.kind === "service" ? "services" : form.kind ? "goods" : undefined} size="sm" ariaLabel="HSN or SAC code" />
          </Field>
          <Field label="Default GST rate">
            <Select value={form.gstRate ?? ""} onChange={(e) => set("gstRate", gstRatePercentFromSelect(e.target.value))} className="py-1.5">
              <option value="">None: ask on each line</option>
              {gstRateOptions(form.gstRate).map((r) => <option key={r} value={r}>{r}%</option>)}
            </Select>
          </Field>
        </div>
        {form.kind && form.kind !== "service" && <RateListHint on={todayIstISO()} line={rated} onUse={(gstRate) => set("gstRate", gstRate)} />}
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <Field label="Selling price (₹, optional)" error={attempted ? v.errors.rate : undefined}>
            <Input type="number" min="0" step="0.01" value={form.rate} onChange={(e) => set("rate", e.target.value)} placeholder="0.00" className="py-1.5" />
          </Field>
          <Field label="Purchase price (₹, optional)" error={attempted ? v.errors.purchasePrice : undefined}>
            <Input type="number" min="0" step="0.01" value={form.purchasePrice} onChange={(e) => set("purchasePrice", e.target.value)} placeholder="0.00" className="py-1.5" />
          </Field>
        </div>

        {/* POST-B-177: which ledger its sales are credited to. Not inside Field, whose label would send a click on the hint to the picker. */}
        <div className="space-y-1">
          <span className="block text-xs font-medium text-ps-label">Sales ledger (optional)</span>
          <IncomeLedgerPicker from={incomeLedgers} value={form.incomeAccountId} onChange={(id) => set("incomeAccountId", id)}
            ariaLabel="Sales ledger" placeholder="Sales (the usual ledger)" />
          <span className="block text-2xs text-ps-hint">
            New invoice lines for this item post here. A line can name another, and a credit or debit note follows its invoice.
          </span>
          <IncomeLedgersUnread of={incomeLedgers} />
        </div>

        {/* Unit + opening stock — goods only. A service has no GST Unit
            Quantity Code (CGST Rule 46(i) only requires UQC for goods) and
            can't carry stock. */}
        {form.kind === "capital_good" && (
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Field label="Unit (optional)">
              <Select value={form.unit} onChange={(e) => set("unit", e.target.value)} className="py-1.5">
                <option value="">— Select —</option>
                {UQC_CODES.map((u) => <option key={u.code} value={u.code}>{u.code} — {u.label}</option>)}
              </Select>
            </Field>
            <p className="self-end text-xs text-ps-label">
              Never stocked. Put it on its supplier&apos;s bill, then record the asset in the fixed asset register from that bill.
            </p>
          </div>
        )}
        {form.kind === "good" && (
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Field label="Unit (optional)">
              <Select value={form.unit} onChange={(e) => set("unit", e.target.value)} className="py-1.5">
                <option value="">— Select —</option>
                {UQC_CODES.map((u) => <option key={u.code} value={u.code}>{u.code} — {u.label}</option>)}
              </Select>
            </Field>
            {stockAlreadyStarted ? (
              <Field label="Current stock">
                <div className={`${inputCls} bg-ps-bg text-ps-label`}>
                  {existing?.stock_qty_units ?? 0} {form.unit || "units"} · avg {formatPaise(existing?.avg_cost_paise ?? 0)}
                </div>
              </Field>
            ) : (
              <Field label="Opening quantity (optional)" error={attempted ? v.errors.openingQty : undefined}>
                <Input type="number" min="0" step="0.001" value={form.openingQty} onChange={(e) => set("openingQty", e.target.value)} placeholder="0" className="py-1.5" />
              </Field>
            )}
          </div>
        )}
        {/* A SECOND unit, and the level to reorder at (INV-03 / INV-09,
            migration 409). The stock ledger is always kept in the item's own
            unit — a quantity typed in the alternate one is converted at the
            API door and nothing stores a quantity in it — so this pair changes
            what a CA may TYPE and never what the register holds. Goods only,
            for the same reason the unit itself is. */}
        {form.kind === "good" && (
          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            <Field label="Alternate unit (optional)">
              {/* Choosing None empties the factor with it. The factor's box is disabled while there is no alternate unit, so a
                  factor left in it could not be cleared by the person, and Save refused with "pick the unit, or clear the
                  factor" pointing at a box they could not type in: the alternate unit could not be removed from the form. */}
              <Select value={form.alternateUnit} className="py-1.5"
                onChange={(e) => {
                  const unit = e.target.value;
                  setForm((p) => ({ ...p, alternateUnit: unit, unitsPerAlternate: unit ? p.unitsPerAlternate : "" }));
                  setSaveError(null);
                }}>
                <option value="">— None —</option>
                {UQC_CODES.filter((u) => u.code !== form.unit)
                  .map((u) => <option key={u.code} value={u.code}>{u.code} — {u.label}</option>)}
              </Select>
            </Field>
            <Field label="Units per alternate" error={attempted ? v.errors.unitsPerAlternate : undefined}>
              <Input type="number" min="0" step="0.001" value={form.unitsPerAlternate}
                onChange={(e) => set("unitsPerAlternate", e.target.value)}
                disabled={!form.alternateUnit}
                placeholder={form.alternateUnit ? "12" : "—"} className="py-1.5" />
              {/* The sentence, not the number, is what stops the factor going
                  in upside down. */}
              {form.alternateUnit && form.unitsPerAlternate && (
                <span className="block text-2xs text-ps-hint mt-1">
                  1 {form.alternateUnit} = {form.unitsPerAlternate} {form.unit || "units"}
                </span>
              )}
            </Field>
            <Field label="Reorder level (optional)" error={attempted ? v.errors.reorderLevel : undefined}>
              <Input type="number" min="0" step="0.001" value={form.reorderLevel}
                onChange={(e) => set("reorderLevel", e.target.value)}
                placeholder="—" className="py-1.5" />
              <span className="block text-2xs text-ps-hint mt-1">
                Left blank, nothing is assumed — a level of 0 means &ldquo;tell me when it runs out&rdquo;.
              </span>
            </Field>
          </div>
        )}
        {form.kind === "good" && !stockAlreadyStarted && (
          <Field label="Opening stock value (₹ total, optional)" error={attempted ? v.errors.openingCost : undefined}>
            <Input type="number" min="0" step="0.01" value={form.openingCost} onChange={(e) => set("openingCost", e.target.value)} placeholder="Total cost of the opening quantity, not per-unit" className="py-1.5" />
          </Field>
        )}
        {form.kind === "good" && !stockAlreadyStarted && (form.openingQty || form.openingCost) && (
          <Field label="Opening balance as of (optional)">
            <DateInput aria-label="Opening balance as of" value={form.openingBalanceDate} onChange={(v) => set("openingBalanceDate", v)} onStateChange={dates.watch("opening", "Opening balance as of")} className="py-1.5" />
            <span className="block text-2xs text-ps-hint mt-1">
              The date this stock is on hand as of — not when you&apos;re entering it. Defaults to your client&apos;s financial-year start if left blank.
            </span>
          </Field>
        )}

        <Field label="Notes (optional)">
          <Textarea value={form.notes} onChange={(e) => set("notes", e.target.value)} rows={2} placeholder="Internal note" className="py-1.5" />
        </Field>

        {saveError && <Callout tone="problem">{saveError}</Callout>}

        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose} disabled={saving} className="text-sm px-3.5 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
          <Button variant="plain" size="none" {...mainAction()} spinner={false} type="button" onClick={submit} disabled={saving} className="text-sm px-4 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 inline-flex items-center gap-1.5">
            {saving && <Loader2 size={14} className="animate-spin" />} {existing ? "Save changes" : "Create"}
          </Button>
        </div>
    </Modal>
  );
}

function Field({ label, error, children }: { label: string; error?: string; children: React.ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="block text-xs font-medium text-ps-label">{label}</span>
      {children}
      {error && <span className="block text-2xs text-state-problem">{error}</span>}
    </label>
  );
}

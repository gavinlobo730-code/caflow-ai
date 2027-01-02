"use client";

/**
 * Customer create/edit dialog — extracted from the Sales → Customers tab's
 * inline form (Sales Invoice Import Alignment) so the SAME creation workflow
 * can be reused by the CSV import "resolve missing references" step: a row
 * naming a customer that doesn't exist yet for this client opens this dialog
 * seeded with that name, exactly like the Product/Service importer flow
 * (one creation workflow, not a separate path per caller — the same
 * principle ProductServiceFormModal already established).
 *
 * `onSaved` hands back the full saved customer (not just a toast string) so
 * the import resolver can use its id immediately; the Customers-tab caller
 * derives its own toast text from the returned record.
 */
import { Button } from "@/components/ui/button";
import { useState } from "react";
import { forgetCustomerLists } from "@/lib/data/partyLists";
import { gstinProblem } from "@/lib/gst/gstin";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { editedChoice, editedText, removedIdentifierProblem } from "@/lib/forms/editedValue";
import { Loader2 } from "lucide-react";
import { Modal } from "@/components/ui/modal";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { OPENING_DAY_HINT } from "@/lib/accounting/openingDay";
import { StateLookup } from "@/components/lookups/StateLookup";
import {
  apiCall, getAuthToken, type Customer,
  HELD_DIALOG_MS,
} from "@/lib/invoices/shared";
import { clearReports } from "@/lib/accounting/reportCache";
import { panProblem, isValidPan as panIsValid } from "@/lib/identifiers/pan";
import { tanProblem, isValidTan as tanIsValid } from "@/lib/identifiers/tan";
import { PossibleDuplicatesNotice, type PossibleDuplicate } from "@/components/parties/PossibleDuplicatesNotice";
import {
  PAYMENT_TERM_PRESETS, CUSTOM_TERM, termLabelForDays, daysForTermLabel,
} from "@/lib/sales/paymentTerms";
import { mainAction } from "@/lib/keys/onScreen";
import type { Body } from "@/lib/api/contract";

/** Validate GSTIN format: 2-digit state + PAN(10) + entity# + Z + check (CGST Act §25) */
// Re-exported from lib/gst/gstin so the shape test and the CHECK DIGIT travel
// together. The bare pattern that used to live here accepts every transposition
// inside the PAN — 27AAPFU0939F1ZV and 27AAPFU0399F1ZV both pass it, and only
// one is a real registration. A customer's GSTIN is what puts the supply into
// THEIR GSTR-2B, so the wrong one means the recipient never gets the input tax
// credit. The backend refuses it too (routers/customers.py); this is so the CA
// is told at the keystroke, and told which character to look at.
export { isValidGstin } from "@/lib/gst/gstin";

/** Validate PAN format: AAAAA9999A (IT Act §139A) */
// RE-EXPORTED, not reimplemented — `lib/identifiers/pan.ts` is the one browser
// PAN rule and it normalises the way `domain/validators.validate_pan` does. The
// bare shape regex that used to be here tested the RAW value, so it disagreed
// with the server on every PAN merely typed in lower case. The name is kept
// because callers import it from this module.
export function isValidPan(pan: string): boolean {
  return panIsValid(pan);
}

/** Validate TAN format: AAAA99999A (IT Act §203A).
 *
 * Note the shape differs from a PAN — 4 letters then 5 digits, where a PAN is
 * 5 then 4 — and a TAN cannot be derived from a PAN. It has to be typed in.
 * Form 26AS identifies a deductor by TAN and nothing else, so without this the
 * 26AS reconciliation can only match on company name.
 */
// RE-EXPORTED from `lib/identifiers/pan.ts`, the one browser identifier
// module. The bare shape regex that used to be here tested the RAW value,
// where `domain/validators.validate_tan` strips and uppercases first — the same
// defect the seven PAN copies had. The name is kept because callers import it
// from this module.
export function isValidTan(tan: string): boolean {
  return tanIsValid(tan);
}

export function CustomerFormModal({
  clientId, existing, seedName, onClose, onSaved, onError,
}: {
  clientId: string;
  existing: Customer | null;
  /** Prefills Name — e.g. from an import row's unmatched customer name. */
  seedName?: string;
  onClose: () => void;
  onSaved: (customer: Customer) => void;
  /** Forwarded save errors. If omitted, the dialog shows its own inline message. */
  onError?: (msg: string) => void;
}) {
  const [name, setName] = useState(existing?.name ?? seedName ?? "");
  const [gstin, setGstin] = useState(existing?.gstin ?? "");
  const [stateCode, setStateCode] = useState(existing?.state_code ?? "");
  const [pan, setPan] = useState(existing?.pan ?? "");
  const [tan, setTan] = useState(existing?.tan ?? "");
  const [email, setEmail] = useState(existing?.email ?? "");
  const [phone, setPhone] = useState(existing?.phone ?? "");
  const [city, setCity] = useState(existing?.city ?? "");
  const [state, setState] = useState(existing?.state ?? "");
  const [openingBalance, setOpeningBalance] = useState(
    existing ? (existing.opening_balance_paise / 100).toFixed(2) : "",
  );
  const [openingDate, setOpeningDate] = useState(existing?.opening_balance_date ?? "");
  const dates = useDateProblems();
  const [creditDays, setCreditDays] = useState(existing?.credit_days == null ? "" : String(existing.credit_days));
  // SALES-25 (b). BLANK means no recorded limit, and "0" is a real limit
  // meaning cash only — so the empty string is carried as `null` and never
  // coerced to 0, which would put this customer on the strictest possible
  // terms by accident.
  const [creditLimit, setCreditLimit] = useState(
    existing?.credit_limit_paise == null
      ? "" : (existing.credit_limit_paise / 100).toFixed(2));
  // Payment Terms = a label over credit days (the default for this customer's
  // future invoices). "Custom" reveals a free credit-days input.
  const [termCustom, setTermCustom] = useState<boolean>(
    () => existing?.credit_days != null && termLabelForDays(existing.credit_days) === CUSTOM_TERM,
  );
  const [saving, setSaving] = useState(false);
  // PUR-32 — set together: the created customer, and what it resembles.
  const [resemblances, setResemblances] = useState<PossibleDuplicate[]>([]);
  const [saved, setSaved] = useState<Customer | null>(null);
  // The existing customer a create was answered with, and the server's reason.
  const [duplicateOf, setDuplicateOf] = useState<{ customer: Customer; reason: string } | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);

  const termValue = termCustom ? CUSTOM_TERM : creditDays.trim() === "" ? "" : termLabelForDays(parseInt(creditDays, 10));
  function onTermChange(label: string) {
    if (label === "") { setTermCustom(false); setCreditDays(""); return; }
    if (label === CUSTOM_TERM) { setTermCustom(true); return; }
    const d = daysForTermLabel(label);
    if (d == null) return;
    setTermCustom(false);
    setCreditDays(String(d));
  }

  // Auto-fill state code from GSTIN (first 2 digits)
  function handleGstinChange(val: string) {
    const upper = val.toUpperCase();
    setGstin(upper);
    if (upper.length >= 2) setStateCode(upper.slice(0, 2));
  }

  function fail(msg: string) {
    if (onError) onError(msg); else setLocalError(msg);
  }

  async function handleSave() {
    // Re-entrancy guard, belt-and-braces alongside the Save button's own
    // `disabled={saving}`: a fast double-click (or a double-tap trackpad
    // gesture, which is indistinguishable from a genuine second click) can
    // fire this handler again before React has re-rendered the button as
    // disabled. Without this, the second call races the first's own POST —
    // and because a create that matches an active customer by GSTIN/PAN
    // answers `duplicate: true` with no insert, the SECOND request can
    // resolve first (its own code path is shorter — no opening-balance sync,
    // no audit/timeline logging) and paint "Customer already exists" over a
    // FIRST request that genuinely succeeded moments later, on a customer
    // that really was created. See the established pattern at
    // app/pipeline/page.tsx's handleSubmit.
    if (saving) return;
    if (!name.trim()) { fail("Name is required"); return; }
    const gstinIssue = gstinProblem(gstin);
    if (gstinIssue) { fail(gstinIssue); return; }
    const panIssue = panProblem(pan);
    if (panIssue) { fail(panIssue); return; }
    const tanIssue = tanProblem(tan);
    if (tanIssue) { fail(tanIssue); return; }
    // POST-A-399. The GSTIN and the state code on file are corrected and not removed: every GST return not yet filed reads them for the documents
    // already issued to this customer. The server refuses the same edit in the same words; this says it beside the button before anything is sent.
    // The PAN and the TAN are not refused: no return reads either off a customer, so an emptied one is cleared.
    if (existing) {
      const removed = removedIdentifierProblem("GSTIN", existing.gstin, gstin)
        ?? removedIdentifierProblem("state code", existing.state_code, stateCode);
      if (removed) { fail(removed); return; }
    }

    if (dates.first) { dates.refuseWith(setLocalError); return; }

    setSaving(true); setLocalError(null);
    try {
      // Integer paise, through the exact parser. Math.round(parseFloat(x) * 100)
      // was here, and parseFloat("1,25,000") is 1 — a CA typing an opening
      // balance the way Indian amounts are grouped would have recorded ₹1. It
      // also turns a blank field into NaN, which JSON.stringify sends as null.
      const openingBalancePaise = paiseFromRupeeInput(openingBalance || "0");
      if (openingBalancePaise === null) {
        fail("Opening balance must be an amount in rupees, e.g. 125000 or 125000.50 "
             + "(commas only where an amount is usually grouped, as in 1,25,000).");
        setSaving(false);
        return;
      }
      // Through the same exact parser, for the same reason — and BLANK is
      // carried through as `null` rather than parsed, because "no limit
      // recorded" and "a limit of zero" are different answers and the column
      // is nullable precisely so they can be told apart.
      const creditLimitPaise = creditLimit.trim() === ""
        ? null : paiseFromRupeeInput(creditLimit);
      if (creditLimit.trim() !== "" && creditLimitPaise === null) {
        fail("Credit limit must be an amount in rupees, e.g. 200000 — without "
             + "commas. Leave it blank for no limit; 0 means cash only.");
        setSaving(false);
        return;
      }
      // Blank is "no terms recorded". "Due on Receipt" is 0, and was saved as 30 days until POST-A-998 (`parseInt("0") || 30`).
      const creditDaysTyped = creditDays.trim() === "" ? null : Number(creditDays);
      if (termCustom && creditDaysTyped === null) { fail("Payment terms: give the number of days, or choose Not recorded."); setSaving(false); return; }
      if (creditDaysTyped !== null && (!Number.isInteger(creditDaysTyped) || creditDaysTyped < 0)) { fail("Payment terms must be a whole number of days, such as 30."); setSaving(false); return; }
      const token = await getAuthToken();

      const result = existing
        // UPDATE via the backend PATCH so an opening-balance change auto-posts
        // to the General Ledger (the backend regenerates the opening
        // journal). No direct Supabase write, no manual "post" step.
        // POST-A-399. An emptied box that held a value is sent as null and the route clears it (the PAN and the TAN among them); an empty box
        // over nothing is not sent. The GSTIN and the state code are never sent empty: one emptied over a value on file was refused above, and
        // one empty over nothing is left out.
        ? await apiCall(`/api/customers/${existing.id}`, "PATCH", {
            name: name.trim(),
            gstin: gstin.trim() || undefined,
            state_code: stateCode || undefined,
            pan: editedText(pan, existing.pan),
            tan: editedText(tan, existing.tan),
            email: editedText(email, existing.email),
            phone: editedText(phone, existing.phone),
            city: editedText(city, existing.city),
            state: editedText(state, existing.state),
            opening_balance_paise: openingBalancePaise,
            opening_balance_date: editedChoice(openingDate || null, existing.opening_balance_date),
            credit_days: editedChoice(creditDaysTyped, existing.credit_days),
            credit_limit_paise: editedChoice(creditLimitPaise, existing.credit_limit_paise),
            is_active: true,
          } satisfies Body<"PATCH /api/customers/{customer_id}">, token, { timeoutMs: HELD_DIALOG_MS })
        : await apiCall("/api/customers/", "POST", {
            client_id: clientId,
            name: name.trim(),
            gstin: gstin.trim() || undefined,
            state_code: stateCode || undefined,
            pan: pan.trim() || undefined,
            tan: tan.trim() || undefined,
            email: email.trim() || undefined,
            phone: phone.trim() || undefined,
            city: city.trim() || undefined,
            state: state.trim() || undefined,
            opening_balance_paise: openingBalancePaise,
            opening_balance_date: openingDate || null,
            credit_days: creditDaysTyped,
            credit_limit_paise: creditLimitPaise,
          } satisfies Body<"POST /api/customers/">, token, { timeoutMs: HELD_DIALOG_MS });
      forgetCustomerLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
      if (!result.success || !result.data) throw new Error(result.error ?? "Failed to save customer");
      // A create that matched an active customer by GSTIN (or PAN) RETURNED
      // that customer and saved nothing typed here — it used to close as
      // "Customer added" (sweep-client-purchases-04). Hold the dialog on the
      // server's sentence; the CA may still use the existing customer, which
      // is what an import resolver wants, but knowingly.
      const dup = result.data as { duplicate?: boolean; duplicate_reason?: string };
      if (!existing && dup.duplicate) {
        setDuplicateOf({
          customer: result.data as Customer,
          reason: dup.duplicate_reason
            ?? "Not added — a customer with this GSTIN or PAN already exists for this client. Nothing was changed.",
        });
        return;
      }
      // The backend may have auto-posted/updated the opening-balance journal, so
      // invalidate cached accounting reports for this client.
      clearReports(clientId);
      // PUR-32. The customer WAS created either way. Where the server named an
      // existing customer this one resembles, the dialog HOLDS rather than
      // closing over the warning — including for the CSV import resolver,
      // where resolving a row to a customer you may already have is precisely
      // the moment to look. Nothing is refused and nothing is merged; the
      // acknowledgement hands the same record to `onSaved` it would have.
      const dupes = (result.data as { possible_duplicates?: PossibleDuplicate[] })
        .possible_duplicates ?? [];
      if (dupes.length) {
        setResemblances(dupes);
        setSaved(result.data as Customer);
        return;
      }
      onSaved(result.data as Customer);
    } catch (err) {
      fail(err instanceof Error ? err.message : "Failed to save customer");
    } finally {
      setSaving(false);
    }
  }

  if (duplicateOf) {
    return (
      <Modal key="duplicate" title="Customer already exists" onClose={onClose} maxWidthClass="max-w-2xl">
        <Callout tone="attention">{duplicateOf.reason}</Callout>
        <div className="flex justify-end gap-2 mt-3">
          <button onClick={() => setDuplicateOf(null)}
            className="text-xs px-4 py-2 border border-ps-border rounded-lg text-ps-label hover:bg-ps-bg">
            Back to the form
          </button>
          <button onClick={() => onSaved(duplicateOf.customer)}
            className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover">
            Use the existing customer
          </button>
        </div>
      </Modal>
    );
  }

  if (saved && resemblances.length) {
    return (
      <Modal key="added" title="Customer added" onClose={() => onSaved(saved)} maxWidthClass="max-w-2xl">
        <PossibleDuplicatesNotice duplicates={resemblances} noun="customer" />
        <div className="flex justify-end">
          <button onClick={() => onSaved(saved)}
            className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover">
            Got it
          </button>
        </div>
      </Modal>
    );
  }

  return (
    <Modal key="form" title={existing ? "Edit Customer" : "Add Customer"} onClose={() => { if (!saving) (onClose)(); }} maxWidthClass="max-w-2xl">
      <div className="grid grid-cols-2 lg:grid-cols-3 gap-3 max-sm:grid-cols-1">
        <div className="col-span-2 max-sm:col-span-1 lg:col-span-1">
          <label className="block text-xs font-medium text-ps-label mb-1">Name *</label>
          <Input aria-label="Name" autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="ABC Pvt Ltd" size="sm" />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">GSTIN</label>
          <Input aria-label="GSTIN"
            value={gstin} onChange={(e) => handleGstinChange(e.target.value)}
            placeholder="27AABCU9603R1ZN" maxLength={15}
            size="sm" invalid={!!gstinProblem(gstin)} className="font-mono"
          />
          {gstinProblem(gstin) && (
            <p className="text-3xs text-state-problem mt-0.5">{gstinProblem(gstin)}</p>
          )}
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">State Code</label>
          <StateLookup placeOfSupply value={stateCode} onChange={setStateCode} placeholder="— Select —" ariaLabel="State code" />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">PAN</label>
          <Input aria-label="PAN"
            value={pan} onChange={(e) => setPan(e.target.value.toUpperCase())}
            placeholder="ABCPE1234F" maxLength={10}
            size="sm" invalid={!!pan && !isValidPan(pan)} className="font-mono"
          />
        </div>
        {/* Only needed when this customer DEDUCTS TDS on what it pays the
            client. Form 26AS names a deductor by TAN alone, so this is what
            lets the 26AS reconciliation match on identity instead of on the
            company name — which it can only flag for a human to confirm. */}
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">
            TAN <span className="text-ps-hint font-normal">(if they deduct TDS)</span>
          </label>
          <Input aria-label="TAN (if they deduct TDS)"
            value={tan} onChange={(e) => setTan(e.target.value.toUpperCase())}
            placeholder="MUMA12345B" maxLength={10}
            size="sm" invalid={!!tan && !isValidTan(tan)} className="font-mono"
          />
          {tan && !isValidTan(tan) && <p className="text-3xs text-state-problem mt-0.5">Invalid TAN</p>}
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Email</label>
          <Input aria-label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="billing@abc.com" size="sm" />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Phone</label>
          <Input aria-label="Phone" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+91 98765 43210" size="sm" />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">City</label>
          <Input aria-label="City" value={city} onChange={(e) => setCity(e.target.value)} placeholder="Mumbai" size="sm" />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">State</label>
          <Input aria-label="State" value={state} onChange={(e) => setState(e.target.value)} placeholder="Maharashtra" size="sm" />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Opening Balance (₹)</label>
          <Input aria-label="Opening Balance (₹)" type="number" min="0" step="0.01" value={openingBalance} onChange={(e) => setOpeningBalance(e.target.value)}
            placeholder="0.00" size="sm" className="text-right font-mono" />
        </div>
        <div>
          <label htmlFor="customer-opening-date" className="block text-xs font-medium text-ps-label mb-1">Opening balance as at</label>
          <DateInput id="customer-opening-date" value={openingDate} onChange={setOpeningDate}
            onStateChange={dates.watch("opening", "Opening balance as at")} size="sm" />
          <p className="mt-1 text-3xs text-ps-hint">{OPENING_DAY_HINT}</p>
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Payment Terms</label>
          <Select aria-label="Payment Terms" value={termValue} onChange={(e) => onTermChange(e.target.value)} size="sm">
            <option value="">Not recorded</option>
            {PAYMENT_TERM_PRESETS.map((t) => <option key={t.label} value={t.label}>{t.label}</option>)}
            <option value={CUSTOM_TERM}>Custom</option>
          </Select>
          {termCustom && (
            <Input type="number" min="0" value={creditDays} onChange={(e) => setCreditDays(e.target.value)}
              placeholder="Credit days" aria-label="Custom credit days" size="sm" className="mt-1" />
          )}
          <p className="mt-1 text-3xs text-ps-hint">The due date of this customer&apos;s new invoices is counted from these. Not recorded gives them none.</p>
        </div>
        {/* SALES-25 (b). A COMMERCIAL term, not a statutory one: no Act sets
            it and it changes no figure on any invoice. Blank and 0 are
            different answers and the hint says which is which — a default of
            0 would put the customer on the strictest possible terms. */}
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Credit Limit (₹)</label>
          <Input aria-label="Credit Limit (₹)" type="text" inputMode="decimal" value={creditLimit}
            onChange={(e) => setCreditLimit(e.target.value)}
            placeholder="No limit" size="sm" className="text-right font-mono" />
          <p className="mt-1 text-3xs text-ps-hint">
            The most this customer may owe at once. Leave blank for no limit;
            0 means cash only. An invoice that would take them past it is
            flagged — and refused only if your firm has switched that on in
            Invoice Settings.
          </p>
        </div>
      </div>

      {localError && !onError && <p className="text-xs text-state-problem bg-state-problem-surface rounded px-3 py-2">{localError}</p>}
      <div className="flex gap-3 justify-end">
        <button onClick={onClose} disabled={saving} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
        <Button variant="plain" size="none" spinner={false} {...mainAction()} onClick={handleSave} disabled={saving} className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 inline-flex items-center gap-1.5">
          {saving && <Loader2 size={13} className="animate-spin" />} {saving ? "Saving…" : existing ? "Update Customer" : "Add Customer"}
        </Button>
      </div>
    </Modal>
  );
}

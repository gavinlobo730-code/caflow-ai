"use client";

/**
 * Tax Audit Tracker — IT Act Section 44AB
 * Applicability is decided by apps/api/domain/income_tax/tax_audit.py — §44AB(a)
 * for a business, §44AB(b) for a profession, on figures this file does not hold
 * Form 3CA-3CD (for companies audited u/s 44AB(a)) or 3CB-3CD (others)
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
 *
 * All amounts in integer paise (never floating point).
 */

import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { useState, useEffect, useCallback, useRef } from "react";
import Link from "next/link";
import { Plus, CheckCircle, Clock, AlertTriangle, Pencil } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { TableSkeleton } from "@/components/ui/skeleton";
import { formatPaise } from "@/lib/services/formatting";
import { getClients } from "@/lib/data/clients";
import { api, type TaxAuditDueDates, type TaxAuditApplicability, type ObligationOutcome } from "@/lib/api";
import type { Client } from "@/lib/types";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { YearPicker } from "@/components/ui/year-picker";
import { Callout } from "@/components/ui/callout";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/lib/auth/AuthContext";
import { actWords } from "@/lib/incomeTax/actWords";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

// ─── Types ────────────────────────────────────────────────────────────────────

type AuditStatus = "not_started" | "in_progress" | "completed" | "filed";
type FormType = "3CA-3CD" | "3CB-3CD";

interface TaxAudit {
  id: string;
  firm_id: string;
  client_id: string;
  financial_year: string;
  form_type: FormType;
  /** What the report is called in the row's own year, from the server (Form No. 26 from FY 2026-27). */
  form_name?: string | null;
  status: AuditStatus;
  auditor_name: string | null;
  audit_date: string | null;
  filing_date: string | null;
  udin: string | null;
  ack_number: string | null;
  turnover_paise: number;
  created_at: string;
}

const STATUS_OPTIONS: AuditStatus[] = ["not_started", "in_progress", "completed", "filed"];

/**
 * Recording an audit as completed or filed says the auditor has signed and the report is on the portal. That is an
 * approver's act (`income_tax:approve`: a Manager or Partner, or a grant from the Partner), the same tier that records
 * the matching return as filed, and the database refuses the other two roles both the status and any change to an
 * audit already in it (migration 496). The form says so instead of offering a choice that would be refused.
 */
const FINISHED_STATUSES: AuditStatus[] = ["completed", "filed"];
const APPROVER_ONLY = "Only someone who may approve income tax work can record an audit as completed or filed, or change one that is.";
// FROM THE CLOCK, NOT A LITERAL. This list ended at a year that is now in the
// past, so the current financial year could not be selected at all — broken on
// 1 April with nothing saying so. `financialYearChoicesAround` is the one
// helper (lib/dates/periods.ts); see
// scripts/a-financial-year-choice-comes-from-the-clock.test.ts.
const FY_OPTIONS = financialYearChoicesAround(null);

function statusBadge(status: AuditStatus) {
  switch (status) {
    case "not_started": return { cls: "text-ps-label bg-ps-muted", icon: Clock, label: "Not Started" };
    case "in_progress": return { cls: "text-brand bg-brand-surface", icon: Clock, label: "In Progress" };
    case "completed": return { cls: "text-state-attention bg-state-attention-surface", icon: CheckCircle, label: "Completed" };
    case "filed": return { cls: "text-state-ready bg-state-ready-surface", icon: CheckCircle, label: "Filed" };
  }
}

// ─── Add / Edit Modal ─────────────────────────────────────────────────────────

interface AuditFormState {
  clientId: string;
  financialYear: string;
  formType: FormType;
  status: AuditStatus;
  auditorName: string;
  auditDate: string;
  filingDate: string;
  udin: string;
  ackNumber: string;
  turnoverRs: string;
  // NOT persisted — tax_audits has no column for any of these, and they are
  // inputs to a live §44AB check rather than facts about the engagement. The
  // answer states what it was computed on, so nothing is lost by asking again.
  nature: "business" | "profession";
  // Whether profits are declared on the presumptive basis: "" is NOT STATED, which the answer then asks about (POST-A-720).
  declaresPresumptive: "" | "yes" | "no";
  // The presumptive-income limbs of the audit section (POST-A-611): the regime the person is under and three facts, each "" when not
  // stated, which the answer then names as untested. NOT persisted, for the same reason as the rest.
  presumptiveRegime: "" | "44AD" | "44ADA" | "44AE" | "44BB" | "44BBB";
  claimsLower: "" | "yes" | "no";
  incomeExceeds: "" | "yes" | "no";
  optedOut: "" | "yes" | "no";
  cashReceiptsRs: string;
  cashPaymentsRs: string;
  totalPaymentsRs: string;
}

const BLANK: AuditFormState = {
  clientId: "",
  financialYear: FY_OPTIONS[0],
  formType: "3CB-3CD",
  status: "not_started",
  auditorName: "",
  auditDate: "",
  filingDate: "",
  udin: "",
  ackNumber: "",
  turnoverRs: "",
  // No default. §44AB(a) and (b) are different clauses and the app does not
  // hold which one a client is on, so the CA says — guessing "business" is
  // exactly the inference this replaced, moved one step earlier.
  nature: "business",
  declaresPresumptive: "",
  presumptiveRegime: "", claimsLower: "", incomeExceeds: "", optedOut: "",
  cashReceiptsRs: "",
  cashPaymentsRs: "",
  totalPaymentsRs: "",
};

function AuditModal({ clients, editAudit, presetClientId, onClose, onSaved }: {
  clients: Client[];
  editAudit: TaxAudit | null;
  presetClientId: string;
  onClose: () => void;
  onSaved: (obligation: ObligationOutcome | null) => void;
}) {
  const [form, setForm] = useState<AuditFormState>(() => {
    // sweep-income-tax-hub-05: no more silently defaulting to clients[0] — a
    // record saved against the first client in the list, never chosen by the
    // CA, is exactly the defect this closes. Only a validated ?client_id=
    // from the client workspace link (sweep-income-tax-hub-04) preselects.
    if (!editAudit) return { ...BLANK, clientId: presetClientId };
    return {
      clientId: editAudit.client_id,
      financialYear: editAudit.financial_year,
      formType: editAudit.form_type,
      status: editAudit.status,
      auditorName: editAudit.auditor_name ?? "",
      auditDate: editAudit.audit_date ?? "",
      filingDate: editAudit.filing_date ?? "",
      udin: editAudit.udin ?? "",
      ackNumber: editAudit.ack_number ?? "",
      turnoverRs: editAudit.turnover_paise > 0 ? (editAudit.turnover_paise / 100).toFixed(2) : "",
      nature: "business",
      declaresPresumptive: "",
      presumptiveRegime: "", claimsLower: "", incomeExceeds: "", optedOut: "",
      cashReceiptsRs: "",
      cashPaymentsRs: "",
      totalPaymentsRs: "",
    };
  });
  const say = actWords(form.financialYear);

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Both dates are optional and save as "not given" when blank: unreadable text is refused in the date's own sentence instead of
  // saving an audit with no report date on it (frontend_ux-19).
  const dates = useDateProblems();
  // What the boxes hold is a sentence that is true only while it holds (a day after today stops being a problem the moment the status says the audit is not yet done), so it is derived and shown through a
  // latch that resets, and never copied into `error`, where it would stay after its cause was put right.
  const dateRefusal = useDateRefusal(dates.first);
  // A status that says the act is done makes its day a statement of fact (migration 584 holds the same line in the database, for a writer that is not this screen): an audit recorded
  // as completed or filed has an audit date that has come, one recorded as filed has a filing date that has come, India's day. An audit that is not started or in progress may carry a
  // PLANNED day, so its boxes are not bounded.
  // A box whose bound moves (the status is changed AFTER a day was typed) judges the day it holds again and tells this form, which then refuses the save in the box's own sentence; the box is not
  // remounted for it, because a remount drops text that cannot be read together with the problem reported for it, and the form would save a blank.
  const auditBound = FINISHED_STATUSES.includes(form.status) ? todayIstISO() : null;
  const filingBound = form.status === "filed" ? todayIstISO() : null;

  // Until the permission map has loaded nothing is known about the person, so the form is not narrowed (a form that
  // waited would turn a slow identity call into a screen that never opens); the database refuses the write either way.
  const { can, resolved } = usePermissions();
  const mayClose = !resolved || can("income_tax", "approve");

  // ── Detect an existing (client, FY) record BEFORE the CA hits Save ────────
  // tax_audits is UNIQUE(client_id, financial_year) (migration 035). The Add
  // form defaulted client_id to blank and financial_year to the CURRENT FY —
  // exactly the pair that already has a row the moment a firm has tracked one
  // audit for this year — so a second "Add Audit" for the same client, or the
  // same client re-opened from the client workspace, hit that constraint and
  // surfaced Postgres's raw "duplicate key value violates unique constraint"
  // text with no way to reach the record it collided with.
  //
  // Editing is already fully built (see the `editAudit` prop below), so rather
  // than translate the constraint violation after the fact, this looks for the
  // row FIRST and, when one exists, switches the very same modal into editing
  // it — the same effect a CA gets from clicking "Edit" on that row, just
  // reached from "Add Audit" instead of a wasted round trip to the server.
  const [existingMatch, setExistingMatch] = useState<TaxAudit | null>(null);
  useEffect(() => {
    // Only relevant for a genuine CREATE — a row opened via the table's own
    // "Edit" button already names its record and must not be second-guessed
    // by a query keyed on fields the CA may be actively changing.
    if (editAudit) { setExistingMatch(null); return; }
    if (!form.clientId || !form.financialYear) { setExistingMatch(null); return; }
    let cancelled = false;
    (async () => {
      try {
        // The server reads the one audit of this client and year (the table holds at most one), as the caller may see it.
        const res = await api.taxAudits.existing(form.clientId, form.financialYear);
        if (cancelled) return;
        setExistingMatch(res.success && res.data?.audit ? (res.data.audit as TaxAudit) : null);
      } catch {
        // A failed check must not block adding a genuinely new audit — the
        // insert's own duplicate-key fallback in handleSave still catches a
        // real collision if this silently missed one.
        if (!cancelled) setExistingMatch(null);
      }
    })();
    return () => { cancelled = true; };
  }, [editAudit, form.clientId, form.financialYear]);

  // Populate the form from the row this collides with, the same way the
  // constructor above does for an explicit `editAudit` — so the CA sees what
  // is already recorded rather than a blank form that is about to be refused.
  useEffect(() => {
    if (!existingMatch) return;
    setForm(f => ({
      ...f,
      formType: existingMatch.form_type,
      status: existingMatch.status,
      auditorName: existingMatch.auditor_name ?? "",
      auditDate: existingMatch.audit_date ?? "",
      filingDate: existingMatch.filing_date ?? "",
      udin: existingMatch.udin ?? "",
      ackNumber: existingMatch.ack_number ?? "",
      turnoverRs: existingMatch.turnover_paise > 0 ? (existingMatch.turnover_paise / 100).toFixed(2) : "",
    }));
    // Intentionally excludes `existingMatch` from the deps below it reads —
    // this must run exactly once per NEWLY detected row, not on every
    // keystroke the CA then makes correcting one of its fields.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [existingMatch?.id]);

  // The other direction: when the CA changes the client or year to a pair with NO record, the fields that were copied
  // from the old record (status, UDIN, acknowledgement number, dates) must not follow them into a new audit. Without
  // this an approver adding an audit for another client saved it "completed" under the previous client's UDIN, and a
  // person who may not close audits saw "Not started" in a box that still held "completed" and was refused for it.
  const copiedFromMatch = useRef(false);
  useEffect(() => {
    if (existingMatch) { copiedFromMatch.current = true; return; }
    if (!copiedFromMatch.current) return;
    copiedFromMatch.current = false;
    setForm(f => ({
      ...f,
      formType: BLANK.formType,
      status: BLANK.status,
      auditorName: "",
      auditDate: "",
      filingDate: "",
      udin: "",
      ackNumber: "",
      turnoverRs: "",
    }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [existingMatch?.id]);

  // A found row counts only while the form still names ITS client and year. The lookup for a changed pair takes a
  // moment, and an update keyed on the old row's id with the new pair in the payload would rewrite the wrong audit.
  const matchIsForThisForm = !!existingMatch
    && existingMatch.client_id === form.clientId
    && existingMatch.financial_year === form.financialYear;

  // The record this save will actually touch: the row the table's "Edit"
  // button named, or the one just found to already exist for this client and
  // FY. Everything below that decides UPDATE-vs-INSERT or what the modal
  // calls itself reads this rather than `editAudit` alone.
  const target = editAudit ?? (matchIsForThisForm ? existingMatch : null);
  // An audit already completed or filed is changed only by an approver, and a refused update finds no row to change.
  const lockedForYou = !mayClose && !!target && FINISHED_STATUSES.includes(target.status);
  const statusChoices = mayClose || lockedForYou ? STATUS_OPTIONS : STATUS_OPTIONS.filter(s => !FINISHED_STATUSES.includes(s));

  // ── §44AB applicability, ASKED not decided (IT-11) ───────────────────────
  // The badge under the turnover box used to be three lines of TypeScript
  // comparing the amount against two constants, and it read the NATURE of the
  // activity off the AMOUNT: above ₹1 crore it said "business", between
  // ₹50 lakh and ₹1 crore it said "profession". So a trader with ₹60 lakh of
  // turnover — whom §44AB(a) does not reach — was told an audit was
  // mandatory, and it never applied the proviso to §44AB(a) at all.
  // domain/income_tax/tax_audit.py is the authority now; this asks it.
  const [applicability, setApplicability] = useState<TaxAuditApplicability | null>(null);
  const [applicabilityError, setApplicabilityError] = useState<string | null>(null);
  const [showProviso, setShowProviso] = useState(false);

  const cashReceiptsPaise = form.cashReceiptsRs ? paiseFromRupeeInput(form.cashReceiptsRs) : null;
  const cashPaymentsPaise = form.cashPaymentsRs ? paiseFromRupeeInput(form.cashPaymentsRs) : null;
  const totalPaymentsPaise = form.totalPaymentsRs ? paiseFromRupeeInput(form.totalPaymentsRs) : null;

  const client = clients.find(c => c.id === form.clientId);
  const isCompany = /company|pvt|private limited|limited/i.test(String(client?.entity_type ?? ""));

  useEffect(() => {
    // Nothing typed is not the same as zero: an empty box asks nothing.
    const typed = paiseFromRupeeInput(form.turnoverRs);
    if (!form.turnoverRs || typed === null) {
      setApplicability(null);
      setApplicabilityError(null);
      return;
    }
    let cancelled = false;
    // Debounced — the box is typed a digit at a time and each keystroke would
    // otherwise be a request, with the answers arriving out of order.
    const t = setTimeout(() => {
      api.incomeTax.taxAuditApplicability({
        nature: form.nature,
        turnover_paise: typed,
        financial_year: form.financialYear,
        cash_receipts_paise: cashReceiptsPaise ?? undefined,
        cash_payments_paise: cashPaymentsPaise ?? undefined,
        total_payments_paise: totalPaymentsPaise ?? undefined,
        is_company: isCompany,
        declares_presumptive: form.declaresPresumptive === "" ? undefined : form.declaresPresumptive === "yes",
        presumptive_regime: form.presumptiveRegime || undefined,
        claims_lower: form.claimsLower === "" ? undefined : form.claimsLower === "yes",
        income_exceeds_exemption: form.incomeExceeds === "" ? undefined : form.incomeExceeds === "yes",
        opted_out_within_five_years: form.optedOut === "" ? undefined : form.optedOut === "yes",
      }).then(r => {
        if (cancelled) return;
        if (r.success && r.data) { setApplicability(objectWithLists<TaxAuditApplicability>(r.data, "caveats", "limbs_not_tested")); setApplicabilityError(null); }
        // A refusal is SHOWN. The old badge could not fail, so it always said
        // something — which is how it came to say something wrong.
        else { setApplicability(null); setApplicabilityError(r.error ?? say("Couldn't check §44AB.")); }
      }).catch(() => {
        if (!cancelled) { setApplicability(null); setApplicabilityError(say("Couldn't check §44AB.")); }
      });
    }, 400);
    return () => { cancelled = true; clearTimeout(t); };
  }, [form.turnoverRs, form.nature, form.financialYear, form.declaresPresumptive, form.presumptiveRegime, form.claimsLower,
      form.incomeExceeds, form.optedOut,
      cashReceiptsPaise, cashPaymentsPaise, totalPaymentsPaise, isCompany, say]);

  function upd(patch: Partial<AuditFormState>) { setForm(f => ({ ...f, ...patch })); }
  const inputCls = "w-full border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand";
  const lbl = "text-xs font-medium text-ps-body block mb-1";

  async function handleSave() {
    if (!form.clientId) { setError("Select a client"); return; }
    if (dates.first) { setError(null); dateRefusal.refuse(); return; }
    if (lockedForYou || (!mayClose && FINISHED_STATUSES.includes(form.status))) { setError(APPROVER_ONLY); return; }
    // All money in integer paise — no floating point
    // This turnover decides whether a s.44AB tax audit applies at all. Read as
    // ₹1 because it was typed "1,20,00,000", it says no audit is required for a
    // client 12 crore over the threshold.
    const turnoverPaise = form.turnoverRs ? paiseFromRupeeInput(form.turnoverRs) : 0;
    if (turnoverPaise === null) {
      setError("Turnover must be an amount in rupees, e.g. 12000000 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      // The server saves it (POST-B-014): it asks the approver rule, the dates and the one-audit-per-year rule again, and an
      // audit that becomes filed closes the calendar's Tax Audit obligation for its year. A refusal arrives as the server's
      // own sentence.
      const fields = {
        form_type: form.formType,
        status: form.status,
        auditor_name: form.auditorName || null,
        audit_date: form.auditDate || null,
        filing_date: form.filingDate || null,
        udin: form.udin || null,
        ack_number: form.ackNumber || null,
        turnover_paise: turnoverPaise,
      };
      const res = target
        ? await api.taxAudits.update(target.id, fields)
        : await api.taxAudits.create({ ...fields, client_id: form.clientId, financial_year: form.financialYear });
      if (!res.success) throw new Error(res.error ?? "This audit was not saved.");
      onSaved(res.data?.obligation ?? null);
      onClose();
    } catch (e) {
      // A request that got no answer is said as not known, never as "failed": the audit may have been saved (POST-A-414).
      setError(failureSentence(e, "This audit was not saved.", "write"));
    } finally {
      setSaving(false);
    }
  }

  return (
    // The shared dialog (POST-A-130). Its close (Escape, a click beside it, its ×) is held while the audit is being saved.
    <Modal title={target ? "Edit Tax Audit" : "Add Tax Audit"} maxWidthClass="max-w-lg" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <button disabled={saving} onClick={onClose} className="px-4 py-2 text-sm text-ps-body bg-ps-muted rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
        <Button variant="plain" size="none" onClick={handleSave} disabled={saving || lockedForYou} className="px-4 py-2 text-sm text-brand-dark bg-gold rounded-lg hover:bg-gold-hover disabled:opacity-60">
          {saving ? "Saving…" : target ? "Update" : "Add Audit"}
        </Button>
      </>}>
        <div className="space-y-3">
          {(error || dateRefusal.shown) && <Callout tone="problem">{error ?? dateRefusal.shown}</Callout>}
          {/* existingMatch, not editAudit — this fired on its own the moment
              the client+FY the CA is typing turned out to already have a
              record, so unlike an explicit "Edit" click it needs to say why
              the form just filled itself in. */}
          {matchIsForThisForm && !editAudit && (
            <Callout tone="attention">
              An audit record for this client and financial year already exists —
              you are editing it below instead of adding a second one.
            </Callout>
          )}
          {lockedForYou && target && (
            <Callout tone="attention">
              This audit is recorded as {statusBadge(target.status).label.toLowerCase()}. {APPROVER_ONLY}
            </Callout>
          )}
          <div>
            <label className={lbl}>Client *</label>
            <ClientLookup
              clients={clients}
              value={form.clientId}
              onChange={(id) => upd({ clientId: id })}
              ariaLabel="Client"
              placeholder="Select client…"
              disabled={!!editAudit}
            />
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className={lbl}>Financial Year</label>
              <YearPicker value={form.financialYear} onChange={v => upd({ financialYear: v })}
              disabled={!!editAudit} />
            </div>
            <div>
              <label className={lbl}>Form Type</label>
              <select aria-label="Form Type" value={form.formType} onChange={e => upd({ formType: e.target.value as FormType })} className={inputCls}>
                <option value="3CB-3CD">Form 3CB-3CD: no audit under another law (Form No. 26 Part B from FY 2026-27)</option>
                <option value="3CA-3CD">Form 3CA-3CD: audited under another law (Form No. 26 Part A from FY 2026-27)</option>
              </select>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className={lbl}>Turnover / Gross Receipts (₹)</label>
              <input aria-label="Turnover / Gross Receipts (₹)" type="number" min="0" step="0.01" value={form.turnoverRs} onChange={e => upd({ turnoverRs: e.target.value })} className={inputCls} placeholder="Enter turnover for threshold check" />
            </div>
            <div>
              {/* §44AB(a) and (b) are different clauses. Which applies is a
                  fact about the client, and the CA states it — the screen used
                  to infer it from the amount, which is how a ₹60 lakh trader
                  was told a profession's threshold applied to them. */}
              <label className={lbl}>{say("Nature of activity (§44AB)")}</label>
              <select aria-label={say("Nature of activity (§44AB)")} value={form.nature} onChange={e => upd({ nature: e.target.value as "business" | "profession" })} className={inputCls}>
                <option value="business">{say("Business — §44AB(a)")}</option>
                <option value="profession">{say("Profession — §44AB(b)")}</option>
              </select>
            </div>
          </div>
          <div>
            {/* The first proviso to §44AB (Finance Act 2023, from FY 2023-24) and s.63(2) of the 2025 Act take a person who
                declares on the presumptive basis out of the section altogether. A fact about the client the app does not hold,
                so the CA says; left unstated, an answer that requires an audit says what it would change (POST-A-720). */}
            <label className={lbl} htmlFor="tax-audit-presumptive">Profits declared on the presumptive basis?</label>
            <select id="tax-audit-presumptive" value={form.declaresPresumptive} onChange={e => upd({ declaresPresumptive: e.target.value as "" | "yes" | "no" })} className={inputCls}>
              <option value="">Not stated</option>
              <option value="yes">Yes — presumptive scheme</option>
              <option value="no">No</option>
            </select>
            <p className="text-xs text-ps-label mt-1">
              Under §44AD(1) or §44ADA(1); from FY 2026-27, as per s.58(2) or s.61(2) of the Income-tax Act 2025. From FY 2023-24 a person who declares this way is outside the tax audit section.
            </p>
          </div>
          {form.declaresPresumptive !== "yes" && (
            <div className="space-y-2">
              {/* §44AB(c), (d) and (e) of the 1961 Act, ss.58(3), 58(8) and 63(1) Table Sl. No. 2 of the 2025 Act: a person under a
                  presumptive regime who does not declare the deemed figure (POST-A-611). The facts are the CA's; the server decides. */}
              <label className={lbl} htmlFor="tax-audit-regime">Under a presumptive regime but not declaring its figure?</label>
              <select id="tax-audit-regime" value={form.presumptiveRegime}
                onChange={e => upd({ presumptiveRegime: e.target.value as AuditFormState["presumptiveRegime"] })} className={inputCls}>
                <option value="">No, or not stated</option>
                <option value="44AD">§44AD (s.58(2) Table Sl. No. 1)</option>
                <option value="44ADA">§44ADA (s.58(2) Table Sl. No. 3)</option>
                <option value="44AE">§44AE (s.58(2) Table Sl. No. 2)</option>
                <option value="44BB">§44BB (s.61(2) Table Sl. No. 5)</option>
                <option value="44BBB">§44BBB (s.61(2) Table Sl. No. 4)</option>
              </select>
              {form.presumptiveRegime && (
                <div className="grid gap-2 sm:grid-cols-3">
                  {([
                    ["claimsLower", "tax-audit-claims-lower", "Profits claimed below the deemed figure?"],
                    ["incomeExceeds", "tax-audit-income-exceeds", "Total income above the basic exemption limit?"],
                    ["optedOut", "tax-audit-opted-out", "Scheme left within five years (§44AD(4); s.58(7))?"],
                  ] as const).filter(([key]) => key !== "optedOut" || form.presumptiveRegime === "44AD").map(([key, id, text]) => (
                    <div key={key}>
                      <label className={lbl} htmlFor={id}>{text}</label>
                      <select id={id} value={form[key]} onChange={e => upd({ [key]: e.target.value as "" | "yes" | "no" })}
                        className={inputCls}>
                        <option value="">Not stated</option>
                        <option value="yes">Yes</option>
                        <option value="no">No</option>
                      </select>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
          {form.nature === "profession" && form.declaresPresumptive === "yes" && (
            <div>
              {/* §44ADA's higher receipts limit applies only where cash receipts are within the share the Finance Act 2023's
                  s.17 sets; the served answer states the figures. */}
              <label className={lbl} htmlFor="tax-audit-profession-cash">Cash receipts (₹)</label>
              <input id="tax-audit-profession-cash" type="number" min="0" step="0.01" value={form.cashReceiptsRs} onChange={e => upd({ cashReceiptsRs: e.target.value })} className={inputCls} />
              <p className="text-xs text-ps-label mt-1">
                Needed only where gross receipts are above the presumptive scheme&apos;s base limit: the higher limit applies
                only where cash receipts are a small enough share. A cheque or bank draft that is not account payee counts as cash.
              </p>
            </div>
          )}

          {/* THE PROVISO TO §44AB(a), behind a disclosure because most clients
              do not need it and an always-open block of three more amount
              boxes is how a form stops being read. Absent, the base figure
              applies — the direction that cannot cause a missed audit. */}
          {form.nature === "business" && (
            <div className="border border-ps-border rounded-lg">
              <button
                type="button"
                onClick={() => setShowProviso(v => !v)}
                className="w-full text-left px-3 py-2 text-xs font-medium text-ps-body flex items-center justify-between"
              >
                <span>{say("Cash receipts and payments (the proviso to §44AB(a))")}</span>
                <span className="text-ps-hint">{showProviso ? "−" : "+"}</span>
              </button>
              {showProviso && (
                <div className="px-3 pb-3 space-y-3">
                  <p className="text-xs text-ps-label">
                    The proviso reads clause (a) with a higher figure where cash receipts
                    AND cash payments are each within a small share of their own aggregate.
                    Both sides are needed — the payments side has its own denominator,
                    which turnover cannot supply — and leaving any of the three blank
                    applies the base figure, which is the direction that cannot cause a
                    missed audit. From FY 2020-21 a cheque or bank draft that is not account
                    payee counts as cash for this test. The cash receipts box is also what the
                    presumptive scheme&apos;s higher limit reads. The answer below states the
                    figures it used.
                  </p>
                  <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
                    <div>
                      <label className={lbl}>Cash receipts (₹)</label>
                      <input aria-label="Cash receipts (₹)" type="number" min="0" step="0.01" value={form.cashReceiptsRs} onChange={e => upd({ cashReceiptsRs: e.target.value })} className={inputCls} />
                    </div>
                    <div>
                      <label className={lbl}>Cash payments (₹)</label>
                      <input aria-label="Cash payments (₹)" type="number" min="0" step="0.01" value={form.cashPaymentsRs} onChange={e => upd({ cashPaymentsRs: e.target.value })} className={inputCls} />
                    </div>
                    <div>
                      <label className={lbl}>Total payments (₹)</label>
                      <input aria-label="Total payments (₹)" type="number" min="0" step="0.01" value={form.totalPaymentsRs} onChange={e => upd({ totalPaymentsRs: e.target.value })} className={inputCls} />
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          {applicabilityError && (
            <p className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2">
              {applicabilityError}
            </p>
          )}
          {applicability && (
            <div className={`rounded-lg border px-3 py-2 space-y-2 ${
              applicability.required
                ? "bg-state-attention-surface border-state-attention-border"
                : "bg-ps-bg border-ps-border"}`}>
              <p className="text-xs font-medium text-ps-ink">{applicability.basis}</p>
              {applicability.required && applicability.report_due_date && (
                <p className="text-xs text-ps-body">
                  Report ({applicability.form_name ?? `Form ${applicability.form_type}`}) due {formatDate(applicability.report_due_date)};
                  return due {formatDate(applicability.return_due_date)}. The report is due one month before the return (Explanation (ii) to §44AB; section 63(5) of the 2025 Act from FY 2026-27).
                  {applicability.due_dates_extension_note && <> {applicability.due_dates_extension_note}</>}
                </p>
              )}
              {applicability.caveats.length > 0 && (
                <ul className="text-xs text-ps-label list-disc pl-4 space-y-1">
                  {applicability.caveats.map((c, i) => <li key={i}>{c}</li>)}
                </ul>
              )}
              {/* Always shown, including on a "not required" answer: §44AB is
                  not exhausted by clauses (a) and (b), and an answer that
                  reads as if it were is the one a CA would rely on. */}
              <details className="text-xs text-ps-label">
                <summary className="cursor-pointer">
                  Limbs not tested here ({applicability.limbs_not_tested.length})
                </summary>
                <ul className="list-disc pl-4 mt-1 space-y-1">
                  {applicability.limbs_not_tested.length === 0 && (
                    <li>None: on the facts stated the section does not apply at all.</li>
                  )}
                  {applicability.limbs_not_tested.map((l, i) => <li key={i}>{l}</li>)}
                </ul>
              </details>
            </div>
          )}
          <div>
            <label className={lbl} htmlFor="tax-audit-status">Status</label>
            <select id="tax-audit-status" value={form.status} disabled={lockedForYou}
              onChange={e => upd({ status: e.target.value as AuditStatus })} className={inputCls}>
              {statusChoices.map(s => <option key={s} value={s}>{statusBadge(s).label}</option>)}
            </select>
            {!mayClose && (
              <p className="mt-1 text-xs text-ps-label" role="note">{APPROVER_ONLY}</p>
            )}
          </div>
          <div>
            <label className={lbl}>Auditor Name</label>
            <input aria-label="Auditor Name" type="text" value={form.auditorName} onChange={e => upd({ auditorName: e.target.value })} className={inputCls} placeholder="CA firm / individual name" />
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label htmlFor="tax-audit-date" className={lbl}>Audit Date</label>
              <DateInput id="tax-audit-date" notAfter={auditBound} value={form.auditDate} onChange={v => upd({ auditDate: v })} onStateChange={dates.watch("audit", "Audit date", { afterMax: auditBound !== null })} className={inputCls} />
            </div>
            <div>
              <label htmlFor="tax-audit-filing-date" className={lbl}>Filing Date</label>
              <DateInput id="tax-audit-filing-date" anchor={form.auditDate || null} notBefore={form.auditDate || null} notAfter={filingBound} value={form.filingDate} onChange={v => upd({ filingDate: v })} onStateChange={dates.watch("filing", "Filing date", { afterMax: filingBound !== null })} className={inputCls} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className={lbl}>UDIN</label>
              <input aria-label="UDIN" type="text" value={form.udin} onChange={e => upd({ udin: e.target.value })} className={inputCls} placeholder="ICAI UDIN" />
            </div>
            <div>
              <label className={lbl}>Acknowledgement Number</label>
              <input aria-label="Acknowledgement Number" type="text" value={form.ackNumber} onChange={e => upd({ ackNumber: e.target.value })} className={inputCls} placeholder="ITD ack number" />
            </div>
          </div>
        </div>
    </Modal>
  );
}

// ─── Main Page ────────────────────────────────────────────────────────────────

/** The tax audit tracker. The firm page passes no client and lists every client's; a client's Tax passes the client, and only that
 *  client's are read, counted and offered, with the page's own heading not drawn (the owner's rule of 11-12-2026, IST: a
 *  tool opens where the client is). */
export default function TaxAuditTracker({ clientId: fixedClientId }: { clientId?: string }) {
  // `POST` and `PATCH /api/income-tax/tax-audits` ask `income_tax` `write`.
  const mayWork = usePermissions().can("income_tax", "write");
  const [audits, setAudits] = useState<TaxAudit[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [fyFilter, setFyFilter] = useState(FY_OPTIONS[0]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // What became of the calendar's Tax Audit obligation when an audit was saved as filed: the server's own sentence, shown once.
  const [obligationNote, setObligationNote] = useState<string | null>(null);
  const [showAdd, setShowAdd] = useState(false);
  const [editAudit, setEditAudit] = useState<TaxAudit | null>(null);
  // sweep-income-tax-hub-04: the client to preselect in the Add Audit modal
  // when this page was opened from a client's own workspace. This tracker
  // lists every client's audits (no per-client filter of its own), so the
  // one place a client selection matters is the Add form.
  const [queryClientId, setQueryClientId] = useState("");
  useEffect(() => {
    const cid = new URLSearchParams(window.location.search).get("client_id");
    if (cid) setQueryClientId(cid);
  }, []);
  const presetClientId = fixedClientId ?? (clients.some(c => c.id === queryClientId) ? queryClientId : "");
  // IT-12. The header used to read "Due: 30 November" as a hardcoded string —
  // wrong by two months against the report and by one against the return, and
  // unfixable by any backend change because no backend was involved. Both
  // dates are §44AB Explanation (ii) arithmetic and belong in apps/api
  // (CLAUDE.md), so the page asks.
  const [dueDates, setDueDates] = useState<TaxAuditDueDates | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // The server lists the year's audits of the clients the caller reaches, newest first (POST-B-014).
      const [cls, res] = await Promise.all([getClients(), api.taxAudits.list(fyFilter)]);
      setClients(cls);
      if (!res.success) throw new Error(res.error ?? "The tax audits could not be read.");
      setAudits(arrayOrEmpty<TaxAudit>(res.data?.audits).filter(a => !fixedClientId || a.client_id === fixedClientId));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [fyFilter, fixedClientId]);

  useEffect(() => { loadData(); }, [loadData]);

  useEffect(() => {
    let live = true;
    // A failure leaves the dates absent rather than showing a guess: a wrong
    // statutory date on a compliance screen is worse than no date, because the
    // CA acts on it. §271B is 0.5% of turnover, capped at ₹1,50,000.
    api.compliance.taxAuditDueDates(fyFilter)
      .then((r) => { if (live) setDueDates(r.success ? r.data : null); })
      .catch(() => { if (live) setDueDates(null); });
    return () => { live = false; };
  }, [fyFilter]);

  const clientName = (id: string) => clients.find(c => c.id === id)?.client_name ?? id;

  const headerActions = (
    <>
      <YearPicker value={fyFilter} onChange={setFyFilter} className="w-auto" />
      <Link href={fixedClientId ? `/clients/${fixedClientId}/tax?tool=form-3cd` : "/income-tax/tax-audit/form-3cd"}>
        <Button size="sm" variant="outline">Form 3CD</Button>
      </Link>
      {mayWork && (
        <Button size="sm" onClick={() => setShowAdd(true)}>
          <Plus size={14} className="mr-1" /> Add Audit
        </Button>
      )}
    </>
  );

  const list = useList(audits, {
    client: (a) => clientName(a.client_id),
    form: (a) => a.form_name ?? a.form_type,
    turnover: (a) => a.turnover_paise,
    status: (a) => statusBadge(a.status).label,
    auditor: (a) => a.auditor_name,
    audited: (a) => a.audit_date,
    filed: (a) => a.filing_date,
    udin: (a) => a.udin,
  });
  return (
    <div className={fixedClientId ? "space-y-6" : "p-4 sm:p-6 max-w-ps-data mx-auto space-y-6"}>
      {fixedClientId ? <div className="flex flex-wrap items-center justify-end gap-2">{headerActions}</div> : (
      <PageHeader
        back={{ href: "/income-tax", label: "Income Tax" }}
        title="Tax Audit Tracker"
        subtitle={
          <span title={dueDates?.basis ?? undefined}>
            Section 44AB; section 63 of the Income-tax Act 2025 from FY 2026-27 — Form 3CA/3CB/3CD (Form No. 26 from FY 2026-27)
            {dueDates
              ? <> | Report due {formatDate(dueDates.report_due_date)} · return due {formatDate(dueDates.return_due_date)}</>
              : <> | due dates unavailable</>}
          </span>
        }
        actions={headerActions}
      />
      )}

      {dueDates?.transfer_pricing_note && <p className="text-xs text-ps-label">{dueDates.transfer_pricing_note}</p>}

      {/* Notice */}
      <div className="bg-state-attention-surface border border-state-attention-border rounded-xl px-5 py-3 flex items-start gap-3">
        <AlertTriangle size={16} className="text-state-attention shrink-0 mt-0.5" />
        <p className="text-sm text-state-attention">
          The section reaches a business and a profession on different figures — enter the turnover and say which, and the check below states the answer and what it rests on. UDIN required from the ICAI portal for every audit report.
          {/* CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT */}
        </p>
      </div>

      {/* Summary */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {STATUS_OPTIONS.map(s => {
          const badge = statusBadge(s);
          return (
            <Card key={s}>
              <CardContent className="pt-4 pb-3">
                <p className="text-2xl font-bold text-ps-ink">{audits.filter(a => a.status === s).length}</p>
                <p className="text-xs text-ps-label mt-0.5">{badge.label}</p>
              </CardContent>
            </Card>
          );
        })}
      </div>

      {error && <Callout tone="problem">{error}</Callout>}
      {obligationNote && <Callout tone="note">{obligationNote}</Callout>}

      {/* Table */}
      <Card>
        {loading ? (
          <TableSkeleton cols={9} bare />
        ) : audits.length === 0 ? (
          <div className="p-10 text-center text-ps-hint text-sm">
            No tax audits for FY {fyFilter}. Click &quot;Add Audit&quot; to track one.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <ListSearch list={list} label="Search the tax audits" />
            <table className="w-full text-sm min-w-[900px]">
              <thead>
                <tr className="border-b border-ps-border text-xs text-ps-label bg-ps-bg">
                  <SortTh list={list} by="client" className="px-5 py-3 text-left">Client</SortTh>
                  <SortTh list={list} by="form" className="px-3 py-3 text-left">Form</SortTh>
                  <SortTh list={list} by="turnover" className="px-3 py-3 text-right">Turnover</SortTh>
                  <SortTh list={list} by="status" className="px-3 py-3 text-left">Status</SortTh>
                  <SortTh list={list} by="auditor" className="px-3 py-3 text-left">Auditor</SortTh>
                  <SortTh list={list} by="audited" className="px-3 py-3 text-left">Audit Date</SortTh>
                  <SortTh list={list} by="filed" className="px-3 py-3 text-left">Filing Date</SortTh>
                  <SortTh list={list} by="udin" className="px-3 py-3 text-left">UDIN</SortTh>
                  <th className="px-5 py-3 text-left">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {list.rows.map(a => {
                  const badge = statusBadge(a.status);
                  const Icon = badge.icon;
                  return (
                    <tr key={a.id} className="hover:bg-ps-bg">
                      <td className="px-5 py-3 text-sm font-medium">{clientName(a.client_id)}</td>
                      <td className="px-3 py-3 text-xs font-mono text-ps-label">{a.form_name ?? a.form_type}</td>
                      <td className="px-3 py-3 text-sm tabular-nums text-right">
                        {a.turnover_paise > 0 ? formatPaise(a.turnover_paise) : "—"}
                      </td>
                      <td className="px-3 py-3">
                        <span className={`inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full font-medium ${badge.cls}`}>
                          <Icon size={11} /> {badge.label}
                        </span>
                      </td>
                      <td className="px-3 py-3 text-xs text-ps-label">{a.auditor_name ?? "—"}</td>
                      <td className="px-3 py-3 text-xs text-ps-label">{formatDate(a.audit_date)}</td>
                      <td className="px-3 py-3 text-xs text-ps-label">{formatDate(a.filing_date)}</td>
                      <td className="px-3 py-3 text-xs font-mono text-ps-label max-w-[120px] truncate" title={a.udin ?? undefined}>{a.udin ?? "—"}</td>
                      <td className="px-5 py-3">
                        {mayWork && (
                          <button onClick={() => setEditAudit(a)}
                            className="flex items-center gap-1 text-xs text-link hover:underline">
                            <Pencil size={11} /> Edit
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}

                <NoMatchRow list={list} span={9} />
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <p className="text-xs text-ps-hint text-center">
        {/* CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT */}
        All audit details are for internal tracking only. UDIN must be verified on the ICAI portal before report submission.
      </p>

      {(showAdd || editAudit) && clients.length > 0 && (
        <AuditModal
          clients={clients}
          editAudit={editAudit}
          presetClientId={presetClientId}
          onClose={() => { setShowAdd(false); setEditAudit(null); }}
          onSaved={(obligation) => { setObligationNote(obligation?.message ?? null); void loadData(); }}
        />
      )}
    </div>
  );
}

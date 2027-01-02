"use client";

/**
 * THE EMPLOYEE DRAWER — six finished capabilities that had no screen (PAY-11).
 *
 * The payroll roster rendered seven read-only cells and no row action, so an
 * employee could be created and paid and nothing else. Meanwhile the API had,
 * finished and mounted:
 *
 *   POST   /employees/{id}/settlement          the leaver's F&F, computed
 *   POST   /employees/{id}/settlement/record   …and recorded: withheld, posted, closed
 *   GET/POST /employees/{id}/salary-revisions  pay history and a new revision
 *   GET/POST /employees/{id}/loans             an advance recovered through the payslip
 *   POST   /employees/{id}/perquisites/value   the valuation, by the year's own Rules
 *   POST   /employees/{id}/arrears-relief      §89(1) relief, Rule 21A(2)
 *
 * docs/audits/2026-09-01-payroll-can-it-run-a-year.md answers its own question
 * "yes for the monthly cycle, the leaver and the statutory returns" — and the
 * leaver and the year-end were not reachable from anywhere in the product.
 *
 * ZERO BUSINESS LOGIC HERE. Every figure below is computed by apps/api and
 * displayed. The only arithmetic in this file is `fmt`, which divides paise by
 * 100 for display, and every typed amount goes through lib/money/rupeeInput.
 *
 * PREVIEW AND RECORD ARE TWO BUTTONS, deliberately. Recording a settlement ends
 * employment, releases money, posts an immutable journal and fixes the
 * employee's §17(1) for the year. It is not a side effect of looking.
 */

import { EmptyState } from "@/components/ui/states";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type {
  ArrearsReliefResult, EmployeeLoanRow, PerquisiteResult,
  SalaryRevisionRow, SettlementInput, SettlementResult,
} from "@/lib/api";
import { paiseFromRupeeInput, bpsFromPercentInput, parseQuantity, AMOUNT_MAY_LOOK_LIKE, unreadableBoxesSentence } from "@/lib/money/rupeeInput";
import { financialYearOfMonth } from "@/lib/dates/periods";
import { AskYesNo } from "@/components/ui/ask-yes-no";
import { NO_BOXES, revisionQuestion, revisionStart, type RevisionBoxes } from "@/lib/payroll/revisionStart";
import { Callout, GapList } from "@/components/ui/callout";
import { YearPicker } from "@/components/ui/year-picker";
import { formatPaise } from "@/lib/money/format";
import { formatDate } from "@/lib/services/formatting";
import { objectOrNull, objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { useDirtyFields, useReportDirty } from "@/lib/forms/useDirtyFields";
import { removedEmployeeIdentifiers, type EmployeeIdentifier, type IdentifierValues } from "@/lib/payroll/employeeIdentifiers";
import { esiNumberNotice } from "@/lib/payroll/esiNumber";
import { useUnsavedChanges } from "@/lib/invoices/dirtyState";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { LeaveOwed } from "@/components/payroll/LeaveOwed";
import { OwnPayHeadsSection } from "@/components/payroll/OwnPayHeads";
import { VoluntaryPfSection } from "@/components/payroll/VoluntaryPf";
import { EmployerNpsSection } from "@/components/payroll/EmployerNps";
import { PfTermsSection } from "@/components/payroll/PfTerms";
import { InLieuLines } from "@/components/payroll/InLieuLines";
import { LeaverBonusFields } from "@/components/payroll/LeaverBonusFields";
import { bonusBoxesNotRead, bonusPayload, NO_BONUS, type LeaverBonus } from "@/lib/payroll/leaverBonus";
import { InLieuRelief } from "@/components/payroll/InLieuRelief";
import { PaidAfterLeaving } from "@/components/payroll/PaidAfterLeaving";
import { inLieuBoxes, inLieuPayload, type InLieuLine } from "@/lib/payroll/inLieu";
import { EmployeePapersSection } from "@/components/payroll/EmployeePapers";
import { LineCostCentre, useCostCentres } from "@/components/journal/LineCostCentre";

export type DrawerEmployee = {
  id: string;
  name: string;
  designation?: string | null;
  department?: string | null;
  status?: string;
  basic_paise?: number;
  joining_date?: string | null;
  // PAY-11's other half: the master-data fields three finished statutory
  // builders need (domain/payroll/ecr.py, esic.py, the s.192 projection) and
  // which, until the Profile section below, had no editable surface reachable
  // from this drawer at all — only AddEmployeeModal's own create/edit form
  // touched them. Optional because the roster's own row type (a subset,
  // app/clients/[id]/payroll/page.tsx) does not declare every one of them;
  // the API still returns them (`select("*")`), so they are simply undefined
  // to TypeScript and present at runtime.
  pan?: string | null;
  uan?: string | null;
  esi_number?: string | null;
  bank_account_no?: string | null;
  bank_ifsc?: string | null;
  hra_percent?: number | null;
  da_percent?: number | null;
  lta_paise?: number | null;
  medical_paise?: number | null;
  special_allowance_paise?: number | null;
  other_allowances_paise?: number | null;
  cost_centre_id?: string | null;
  // Fixed-term employment (POST-A-526, migration 770): returned by the API with the rest of the row and read here only to decide whether
  // the settlement asks if the term has expired.
  fixed_term_employment?: boolean | null;
  fixed_term_end_date?: string | null;
};

type Section = "profile" | "settlement" | "revisions" | "pay-heads" | "loans" | "pf-terms" | "voluntary-pf" | "employer-nps" | "perquisites" | "relief" | "papers";

const SECTIONS: { key: Section; label: string; hint: string }[] = [
  { key: "profile", label: "Profile",
    hint: "PAN, UAN, ESI number, bank account and IFSC, joining date and the basic/HRA/DA the payslip computes from." },
  { key: "settlement", label: "Full & final",
    hint: "Gratuity, leave encashment, compensation, bonus and recoveries — computed, then recorded. Somebody who has already left is paid here too." },
  { key: "revisions", label: "Salary revisions",
    hint: "The whole component set as at a date. A backdated one gives arrears something to be computed from." },
  { key: "pay-heads", label: "Own pay heads",
    hint: "This client's own allowances and deductions, such as a shift allowance or a canteen. The heads themselves are made in payroll Setup." },
  { key: "loans", label: "Loans & advances",
    hint: "Recovered through the payslip, after the statutory deductions." },
  { key: "pf-terms", label: "PF on higher wages",
    hint: "What the joint option for provident fund says beyond the whole wage: an agreed figure, or pension on higher wages." },
  { key: "voluntary-pf", label: "Voluntary PF",
    hint: "Provident fund the employee pays above what the employer matches." },
  { key: "employer-nps", label: "Employer NPS",
    hint: "What the employer pays into the employee's National Pension System account." },
  { key: "perquisites", label: "Perquisites",
    hint: "Benefits valued by the year's own rule, then recorded for the year." },
  { key: "relief", label: "§89 relief",
    hint: "On arrears of salary, and on gratuity, compensation or a commuted pension. Needs a Form 10E acknowledgement before relief is available." },
  { key: "papers", label: "Papers", hint: "The appointment letter and the proofs of identity and address, for payroll's eyes only." },
];

function fmt(paise?: number | null) {
  const p = Number(paise ?? 0);
  // D5: two decimals. `toLocaleString("en-IN")` with no options
  // defaults to maximumFractionDigits 3 and minimumFractionDigits 0, so a
  // paise figure came out as ₹1,18,000.5 — and with Math.floor/trunc in
  // front of it, as ₹1,18,000 with the paise gone. A column where some rows
  // carry paise and some do not cannot be added up by eye.
  return formatPaise(Math.abs(p)) + (p < 0 ? " Cr" : "");
}
const LABEL = "text-2xs text-ps-label block";

/** A typed rupee amount, through the one parser. Returns null for anything that
 *  is not an amount — see lib/money/rupeeInput. Never parseFloat. */
function Money({ label, value, onChange, hint, placeholder = "0" }: {
  label: string; value: string; onChange: (v: string) => void; hint?: string; placeholder?: string;
}) {
  const bad = value.trim() !== "" && paiseFromRupeeInput(value) === null;
  return (
    <label className={LABEL}>
      {label}
      <Input value={value} onChange={(e) => onChange(e.target.value)}
        type="text" inputMode="decimal" placeholder={placeholder}
        size="sm" className={`mt-1 ${bad ? "border-state-problem-border" : ""}`} />
      {bad && <span className="text-3xs text-state-problem">Not an amount.</span>}
      {hint && !bad && <span className="text-3xs text-ps-hint">{hint}</span>}
    </label>
  );
}

/** Sentences the SERVER composed about what it could not establish. Rendered
 *  verbatim: each names a statute and who holds the missing fact, and
 *  paraphrasing them here would be the business logic this codebase keeps out
 *  of the browser. */
function Notes({ gaps, problems }: { gaps?: string[]; problems?: string[] }) {
  if (!gaps?.length && !problems?.length) return null;
  return (
    <div className="space-y-2">
      {!!problems?.length && (
        <div className="rounded-lg border border-state-problem-border bg-state-problem-surface p-2.5">
          <p className="text-2xs font-semibold text-state-problem">
            {problems.length} problem{problems.length === 1 ? "" : "s"}
          </p>
          {problems.map((p, i) => <p key={i} className="text-2xs text-state-problem mt-0.5">· {p}</p>)}
        </div>
      )}
      <GapList gaps={gaps ?? []} tone="withheld" title="What payroll cannot know" />
    </div>
  );
}

export default function EmployeeDrawer({ employee, clientId, canFinalize, onClose, onChanged }: {
  employee: DrawerEmployee;
  clientId: string;
  /** payroll:finalize. Recording a settlement posts to the general ledger and
   *  closes the employee, so the button is absent rather than disabled for a
   *  caller who cannot do it — a disabled control invites the question. */
  canFinalize: boolean;
  onClose: () => void;
  onChanged: () => void;
}) {
  // Defaults to the neutral Profile section rather than the leaver's Full &
  // Final screen — apex-payroll-yearend-07: an active employee opened here was
  // landing on the settlement flow every time, and settlement is not the
  // common case a roster's "Open" button is pressed for.
  const [section, setSection] = useState<Section>("profile");

  // UNSAVED TYPING (frontend_ux-23). Each section is its own form and only one
  // is mounted, so switching sections used to discard what had been typed in the
  // last one without a word, and so did Escape, a click on the backdrop and the
  // Close button. The open section reports whether it holds typing nobody has
  // saved; every way out of it asks first, and a tab close or reload gets the
  // browser's own warning.
  const [dirty, setDirty] = useState(false);
  const { confirmLeave } = useUnsavedChanges(dirty, undefined, confirmDialog);
  // ONE question at a time. Escape is heard by this drawer AND by the dialog
  // that asks (it is dismissed with Escape too), and without this the second
  // press that dismisses the question would also start another.
  const asking = useRef(false);
  const guarded = useCallback(async (then: () => void) => {
    if (asking.current) return;
    asking.current = true;
    try {
      if (await confirmLeave()) { setDirty(false); then(); }
    } finally { asking.current = false; }
  }, [confirmLeave]);
  const requestClose = useCallback(() => { void guarded(onClose); }, [guarded, onClose]);

  // THE SHARED SIDE SHEET (POST-A-130) hears Escape, a click beside it and its × and asks `requestClose` for each, so every way out
  // still asks about unsaved typing first. It also keeps Tab inside, locks the page and gives focus back to the employee's row, which the
  // hand-built panel did not.
  //
  // A date box commits on blur, not per keystroke, so Escape pressed while one is still focused would be asked about before the typed
  // date had reached the section that reports unsaved typing: the question would be skipped and the date lost. The shared sheet leaves
  // the focused date box first and closes on the next tick, through the latest `onClose`, which has seen the commit (frontend_ux-19).

  return (
    <Drawer open widthClass="sm:max-w-[720px]" ariaLabel={employee.name} onClose={requestClose}
      title={<span className="font-sans truncate">{employee.name}</span>}>
        <p className="px-5 pt-3 text-2xs text-ps-hint">
          {[employee.designation, employee.department].filter(Boolean).join(" · ") || "—"}
          {employee.status && employee.status !== "active" ? ` · ${employee.status}` : ""}
        </p>

        <div className="px-5 pt-3 flex gap-1.5 flex-wrap border-b border-ps-border pb-3">
          {SECTIONS.map((s) => (
            <button key={s.key}
              onClick={() => { if (s.key !== section) void guarded(() => setSection(s.key)); }}
              className={`px-2.5 py-1 text-xs rounded-lg border ${
                section === s.key
                  ? "bg-brand-dark text-white border-brand-dark"
                  : "border-ps-border text-ps-label hover:bg-ps-bg"}`}>
              {s.label}
            </button>
          ))}
        </div>

        <p className="px-5 pt-3 text-2xs text-ps-hint">
          {SECTIONS.find((s) => s.key === section)?.hint}
        </p>

        <div className="p-5">
          {section === "profile" && (
            <ProfileSection employee={employee} clientId={clientId} onSaved={onChanged} onDirtyChange={setDirty} />
          )}
          {section === "settlement" && (
            <SettlementSection employee={employee} clientId={clientId}
              canFinalize={canFinalize} onRecorded={onChanged} onDirtyChange={setDirty} />
          )}
          {section === "revisions" && (
            <RevisionsSection employee={employee} clientId={clientId} onSaved={onChanged}
              onDirtyChange={setDirty} />
          )}
          {section === "pay-heads" && <OwnPayHeadsSection employeeId={employee.id} clientId={clientId} onDirtyChange={setDirty} />}
          {section === "loans" && (
            <LoansSection employee={employee} clientId={clientId} onDirtyChange={setDirty} />
          )}
          {section === "pf-terms" && <PfTermsSection employeeId={employee.id} clientId={clientId} onDirtyChange={setDirty} />}
          {section === "voluntary-pf" && (
            <VoluntaryPfSection employeeId={employee.id} clientId={clientId} onDirtyChange={setDirty} />
          )}
          {section === "employer-nps" && <EmployerNpsSection employeeId={employee.id} clientId={clientId} onDirtyChange={setDirty} />}
          {section === "perquisites" && (
            <PerquisitesSection employee={employee} clientId={clientId} onDirtyChange={setDirty} />
          )}
          {section === "relief" && (
            <ReliefSection employee={employee} clientId={clientId} onDirtyChange={setDirty} />
          )}
          {section === "papers" && <EmployeePapersSection employeeId={employee.id} />}
        </div>
    </Drawer>
  );
}

// ─── Profile / master data ───────────────────────────────────────────────────

/** PAY-11's other half. The roster showed seven read-only cells and offered no
 *  way to correct a PAN, UAN, ESI number, bank detail, joining date or the
 *  basic/HRA/DA a payslip is computed from, once the employee was created —
 *  every field here already exists on `EmployeeUpdateIn`
 *  (apps/api/models/payroll.py) and saves through the door AddEmployeeModal
 *  already uses. This is a second SURFACE onto that one door, not a second
 *  employee form: it sends exactly the fields below and nothing this drawer
 *  invents, and the format checks (UAN twelve digits, IFSC's RBI shape,
 *  0-100% for HRA/DA, non-negative paise) live once, server-side — an error
 *  here is the server's own sentence, not a client-side guess at its rule. */
function ProfileSection({ employee, clientId, onSaved, onDirtyChange }: {
  employee: DrawerEmployee; clientId: string; onSaved: () => void; onDirtyChange: (dirty: boolean) => void;
}) {
  const [pan, setPan] = useState(employee.pan ?? "");
  const [uan, setUan] = useState(employee.uan ?? "");
  const [esiNumber, setEsiNumber] = useState(employee.esi_number ?? "");
  const [bankAccountNo, setBankAccountNo] = useState(employee.bank_account_no ?? "");
  const [bankIfsc, setBankIfsc] = useState(employee.bank_ifsc ?? "");
  // What is on file: as the drawer opened, then as last saved. A box emptied over one of these is refused at the box, in the server's words,
  // before anything is sent (POST-A-465); the server refuses the same edit whatever is sent.
  const [onFile, setOnFile] = useState<IdentifierValues>({
    pan: employee.pan, uan: employee.uan, esi_number: employee.esi_number,
    bank_account_no: employee.bank_account_no, bank_ifsc: employee.bank_ifsc,
  });
  const identifiersNow: IdentifierValues = { pan, uan, esi_number: esiNumber, bank_account_no: bankAccountNo, bank_ifsc: bankIfsc };
  const removed = removedEmployeeIdentifiers(onFile, identifiersNow);
  const removedAt = (field: EmployeeIdentifier) => removed.find((r) => r.field === field)?.sentence ?? null;
  const [joiningDate, setJoiningDate] = useState(employee.joining_date ?? "");
  const [basic, setBasic] = useState(
    employee.basic_paise != null ? String(employee.basic_paise / 100) : "");
  const [hraPercent, setHraPercent] = useState(
    employee.hra_percent != null ? String(employee.hra_percent) : "");
  const [daPercent, setDaPercent] = useState(
    employee.da_percent != null ? String(employee.da_percent) : "");
  const costCentres = useCostCentres(clientId);
  const [centre, setCentre] = useState(employee.cost_centre_id ?? "");

  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  // Text that is not a date reads as blank, and a blank joining date means "unchanged" (frontend_ux-19): the save is refused instead.
  const dates = useDateProblems();
  const { dirty, markSaved } = useDirtyFields({
    pan, uan, esiNumber, bankAccountNo, bankIfsc, joiningDate, basic, hraPercent, daPercent, centre,
  });
  useReportDirty(onDirtyChange, dirty);

  async function save() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    if (removed.length) { setErr(removed[0].sentence); setDone(false); return; }
    setBusy(true); setErr(null); setDone(false);
    try {
      // A typed value not a number REFUSES here rather than being silently
      // dropped as "blank" — parseFloat("1,25,000") is 1, and a percent typo
      // read as "unchanged" would leave the CA believing a correction saved
      // when it did not. Genuinely blank (never touched) still means
      // unchanged, the same reading EmployeeUpdateIn's own `exclude_none`
      // gives every field here, and the one AddEmployeeModal already relies
      // on.
      const hraBps = hraPercent.trim() === "" ? null : bpsFromPercentInput(hraPercent);
      const daBps = daPercent.trim() === "" ? null : bpsFromPercentInput(daPercent);
      const basicPaise = basic.trim() === "" ? null : paiseFromRupeeInput(basic);
      const rejected = [
        hraPercent.trim() !== "" && hraBps === null ? "HRA %" : null,
        daPercent.trim() !== "" && daBps === null ? "DA %" : null,
        basic.trim() !== "" && basicPaise === null ? "Basic" : null,
      ].filter((f): f is string => f !== null);
      if (rejected.length) {
        throw new Error(`${rejected.join(", ")} ${rejected.length === 1 ? "is" : "are"} not `
          + "a number — type numbers only (an amount may be grouped like 1,25,000; a percentage takes no comma).");
      }
      await api.payroll.updateEmployee(employee.id, {
        pan: pan.trim() ? pan.trim().toUpperCase() : null,
        uan: uan.trim() || null,
        esi_number: esiNumber.trim() || null,
        bank_account_no: bankAccountNo.trim() || null,
        bank_ifsc: bankIfsc.trim() ? bankIfsc.trim().toUpperCase() : null,
        joining_date: joiningDate || null,
        basic_paise: basicPaise,
        hra_percent: hraBps === null ? null : hraBps / 100,
        da_percent: daBps === null ? null : daBps / 100,
        // Sent only where it was changed: an empty one takes the person off their centre (POST-A-965).
        ...(centre !== (employee.cost_centre_id ?? "") ? { cost_centre_id: centre || null } : {}),
      });
      setDone(true);
      markSaved();
      setOnFile({
        pan: pan.trim().toUpperCase(), uan: uan.trim(), esi_number: esiNumber.trim(),
        bank_account_no: bankAccountNo.trim(), bank_ifsc: bankIfsc.trim().toUpperCase(),
      });
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "That did not save.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>PAN
          <Input value={pan} onChange={(e) => setPan(e.target.value.toUpperCase())}
            maxLength={10} invalid={!!removedAt("pan")}
            size="sm" className="mt-1 uppercase" />
          {removedAt("pan") && <span role="alert" className="text-3xs text-state-problem">{removedAt("pan")}</span>}
        </label>
        <label className={LABEL}>UAN
          <Input value={uan} onChange={(e) => setUan(e.target.value.replace(/[^0-9]/g, ""))}
            inputMode="numeric" maxLength={12} invalid={!!removedAt("uan")}
            size="sm" className="mt-1" />
          {removedAt("uan") && <span role="alert" className="text-3xs text-state-problem">{removedAt("uan")}</span>}
          <span className="text-3xs text-ps-hint">
            Twelve digits — the EPFO&apos;s own format. The ECR refuses anything else.
          </span>
        </label>
        <label className={LABEL}>ESI number
          <Input value={esiNumber} onChange={(e) => setEsiNumber(e.target.value)}
            invalid={!!removedAt("esi_number")}
            size="sm" className="mt-1" />
          {removedAt("esi_number") && <span role="alert" className="text-3xs text-state-problem">{removedAt("esi_number")}</span>}
          {esiNumberNotice(esiNumber) && <span role="status" className="text-3xs text-state-attention">{esiNumberNotice(esiNumber)}</span>}
        </label>
        <label className={LABEL}>Joining date
          <DateInput id="drawer-joining-date" value={joiningDate} onChange={setJoiningDate} onStateChange={dates.watch("joining", "Joining date")}
            size="sm" className="mt-1" />
          <span className="text-3xs text-ps-hint">
            Gratuity&apos;s five years, EPS eligibility on first joining, and whether the
            yearly tax estimate annualises a mid-year joiner&apos;s pay all read this.
          </span>
        </label>
        <label className={LABEL}>Bank account number
          <Input value={bankAccountNo} onChange={(e) => setBankAccountNo(e.target.value)}
            invalid={!!removedAt("bank_account_no")}
            size="sm" className="mt-1" />
          {removedAt("bank_account_no") && <span role="alert" className="text-3xs text-state-problem">{removedAt("bank_account_no")}</span>}
        </label>
        <label className={LABEL}>Bank IFSC
          <Input value={bankIfsc} onChange={(e) => setBankIfsc(e.target.value.toUpperCase())}
            maxLength={11} invalid={!!removedAt("bank_ifsc")}
            size="sm" className="mt-1 uppercase" />
          {removedAt("bank_ifsc") && <span role="alert" className="text-3xs text-state-problem">{removedAt("bank_ifsc")}</span>}
        </label>
        <Money label="Basic" value={basic} onChange={setBasic} />
        <label className={LABEL}>HRA %
          <Input value={hraPercent} onChange={(e) => setHraPercent(e.target.value)}
            type="text" inputMode="decimal" size="sm" className="mt-1" />
        </label>
        <label className={LABEL}>DA %
          <Input value={daPercent} onChange={(e) => setDaPercent(e.target.value)}
            type="text" inputMode="decimal" size="sm" className="mt-1" />
        </label>
        {costCentres.list.length > 0 && (
          <div className={LABEL}>Cost centre
            <LineCostCentre centres={costCentres} value={centre} disabled={busy} onChange={setCentre} inAForm="sm" />
            <span className="text-3xs text-ps-hint">Pay and the employer&apos;s contributions are shown under it, from the next month worked out.</span>
          </div>
        )}
      </div>

      {err && <Callout tone="problem">{err}</Callout>}
      {done && <p className="text-xs px-3 py-2 rounded-lg bg-state-ready-surface text-state-ready">Saved.</p>}

      <div className="flex justify-end">
        <Button variant="plain" size="none" onClick={save} disabled={busy}
          className="px-3 py-1.5 text-xs rounded-lg bg-brand-dark text-white disabled:opacity-40">
          {busy ? "Saving…" : "Save"}
        </Button>
      </div>
    </div>
  );
}

// ─── Full and final settlement ───────────────────────────────────────────────

/** An amount, or null where nothing was typed. */
const blankOr = (text: string) => (text.trim() === "" ? null : paiseFromRupeeInput(text));

function SettlementSection({ employee, clientId, canFinalize, onRecorded, onDirtyChange }: {
  employee: DrawerEmployee; clientId: string; canFinalize: boolean; onRecorded: () => void;
  onDirtyChange: (dirty: boolean) => void;
}) {
  const [leavingDate, setLeavingDate] = useState("");
  const [onRetirement, setOnRetirement] = useState<boolean | null>(null);
  const [onDeath, setOnDeath] = useState<boolean | null>(null);
  const [fixedTermExpired, setFixedTermExpired] = useState(false);
  const [paidThoughLeftEarly, setPaidThoughLeftEarly] = useState(false);
  const [isGovernment, setIsGovernment] = useState(false);
  const [salaryToLastDay, setSalaryToLastDay] = useState("");
  const [leaveDays, setLeaveDays] = useState("");
  const [leaveAmount, setLeaveAmount] = useState("");
  const [noticePay, setNoticePay] = useState("");
  const [loansOutstanding, setLoansOutstanding] = useState("");
  const [otherRecoveries, setOtherRecoveries] = useState("");
  const [inLieu, setInLieu] = useState<InLieuLine[]>([]);
  const [bonus, setBonus] = useState<LeaverBonus>(NO_BONUS);
  const [averageTenMonths, setAverageTenMonths] = useState("");
  const [gratuityUsed, setGratuityUsed] = useState("");
  const [leaveUsed, setLeaveUsed] = useState("");
  const [newStatus, setNewStatus] = useState("");
  const [paymentDate, setPaymentDate] = useState("");

  const [result, setResult] = useState<SettlementResult | null>(null);
  const [busy, setBusy] = useState<"preview" | "record" | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  // The last working day decides the settlement and a blank payment date takes the last working day on the server (so the journal falls in
  // that day's period, which can be a different one from the day of the click): text that is not a date reads as
  // blank in both, so a preview or a record over one is refused in the date's own sentence (frontend_ux-19).
  const dates = useDateProblems();
  const { dirty, markSaved } = useDirtyFields({
    leavingDate, onRetirement, onDeath, fixedTermExpired, paidThoughLeftEarly, isGovernment, salaryToLastDay, leaveDays, leaveAmount,
    noticePay, loansOutstanding, otherRecoveries, averageTenMonths, gratuityUsed, leaveUsed,
    newStatus, paymentDate, inLieu, bonus,
  });
  // The payment to somebody who has already left is a form of its own in this section, so either of the two holding typing keeps the question.
  const [laterDirty, setLaterDirty] = useState(false);
  useReportDirty(onDirtyChange, dirty || laterDirty);

  function body(): SettlementInput {
    return {
      client_id: clientId,
      leaving_date: leavingDate,
      on_retirement: onRetirement,
      on_death_or_disablement: onDeath,
      // Named only for an employee recorded as on fixed-term employment: for anybody else the answer means nothing (POST-A-526).
      ...(employee.fixed_term_employment === true
        ? { fixed_term_contract_expired: fixedTermExpired, fixed_term_one_year_though_left_early: paidThoughLeftEarly && !fixedTermExpired }
        : {}),
      is_government_employee: isGovernment,
      salary_to_last_day_paise: paiseFromRupeeInput(salaryToLastDay) ?? 0,
      leave_days_encashed: Number(leaveDays || 0),
      leave_encashment_paise: paiseFromRupeeInput(leaveAmount) ?? 0,
      notice_pay_recovered_paise: paiseFromRupeeInput(noticePay) ?? 0,
      loans_outstanding_paise: blankOr(loansOutstanding),
      other_recoveries_paise: paiseFromRupeeInput(otherRecoveries) ?? 0,
      // A box left blank is not nil: 0 would CLAIM that no limit was used, and that the pay averaged nothing. The server asks for each where the tax
      // turns on it. (`paiseFromRupeeInput` reads a blank as 0, which is how each was sent until POST-A-998.)
      average_last_ten_months_paise: blankOr(averageTenMonths),
      gratuity_exemption_already_used_paise: blankOr(gratuityUsed),
      leave_exemption_already_used_paise: blankOr(leaveUsed),
      in_lieu: inLieuPayload(inLieu),
      ...bonusPayload(bonus),
    };
  }

  /** The amount boxes whose text is not an amount. A box that is typed in and unreadable used to be sent as 0 (`?? 0` above), so a settlement over
   *  "12,50" of notice pay recovered went to the ledger with none recovered while the box said "Not an amount." beside it. */
  function unreadableAmounts(): string | null {
    const boxes: Array<[string, string]> = [
      ["Salary to last day", salaryToLastDay], ["Leave encashment", leaveAmount], ["Notice pay recovered", noticePay],
      ["Loan recovered", loansOutstanding], ["Other recoveries", otherRecoveries], ["Average of the last ten months", averageTenMonths],
      ["Gratuity exempted before", gratuityUsed], ["Leave pay exempted before", leaveUsed], ...inLieuBoxes(inLieu),
    ];
    const bad = boxes.filter(([, text]) => text.trim() !== "" && paiseFromRupeeInput(text) === null).map(([name]) => name);
    if (bad.length > 0) return `${bad.join(", ")} ${bad.length === 1 ? "is not an amount" : "are not amounts"}. ${AMOUNT_MAY_LOOK_LIKE} Nothing was sent.`;
    const ofBonus = bonusBoxesNotRead(bonus);
    return ofBonus.length === 0 ? null : `Statutory bonus: ${ofBonus.join(", ")} cannot be read. Months and days are whole numbers and the rate takes no comma. Nothing was sent.`;
  }

  async function preview() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    const unreadable = unreadableAmounts();
    if (unreadable) { setErr(unreadable); return; }
    setBusy("preview"); setErr(null); setDone(null); setConfirming(false);
    try {
      const res = await api.payroll.previewSettlement(employee.id, body());
      if (!res?.success) throw new Error(res?.error ?? "That did not compute.");
      setResult(objectWithLists<SettlementResult>(res.data, "components", "deductions"));
    } catch (e) {
      setResult(null);
      setErr(e instanceof Error ? e.message : "That did not compute.");
    } finally { setBusy(null); }
  }

  async function record() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    const unreadable = unreadableAmounts();
    if (unreadable) { setErr(unreadable); return; }
    if (!newStatus) { setErr("Choose how they left: Recorded as."); return; }
    setBusy("record"); setErr(null);
    try {
      const res = await api.payroll.recordSettlement(employee.id, {
        ...body(), new_status: newStatus,
        payment_date: paymentDate || undefined,
      });
      if (!res?.success) throw new Error(res?.error ?? "That did not record.");
      setResult(objectWithLists<SettlementResult>(res.data, "components", "deductions"));
      setDone(`Settlement recorded. ${employee.name} is now ${newStatus}, the `
        + "withholding is on the year and the ledger entry is posted.");
      setConfirming(false);
      markSaved();
      onRecorded();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "That did not record.");
    } finally { setBusy(null); }
  }

  const canPreview = leavingDate.trim() !== "";

  return (
    <div className="space-y-4">
      {employee.status && employee.status !== "active" && (
        <PaidAfterLeaving employeeId={employee.id} name={employee.name} clientId={clientId} canFinalize={canFinalize} onDirtyChange={setLaterDirty} />
      )}
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>Last working day
          <DateInput id="drawer-last-working-day" value={leavingDate} onChange={setLeavingDate} onStateChange={dates.watch("leaving", "Last working day")}
            size="sm" className="mt-1" />
          <span className="text-3xs text-ps-hint">
            Joined {employee.joining_date ? formatDate(employee.joining_date) : "— not recorded, so gratuity cannot be computed"}.
          </span>
        </label>
        <label className={LABEL}>Recorded as
          <Select value={newStatus} onChange={(e) => setNewStatus(e.target.value)}
            size="sm" className="mt-1">
            <option value="">Choose</option>
            <option value="resigned">Resigned</option>
            <option value="retired">Retired</option>
            <option value="terminated">Terminated</option>
            <option value="deceased">Deceased</option>
          </Select>
          <span className="text-3xs text-ps-hint">
            Section 29 of the Code on Wages (§9 of the Bonus Act before 21-11-2025) turns on
            dismissal, so this is not cosmetic.
          </span>
        </label>
      </div>

      <div className="flex flex-wrap gap-4">
        {employee.fixed_term_employment === true && (
          <label className="text-2xs text-ps-label flex items-start gap-1.5">
            <input type="checkbox" className="mt-0.5" checked={fixedTermExpired}
              onChange={(e) => setFixedTermExpired(e.target.checked)} />
            <span>
              The fixed term has expired
              <span className="block text-3xs text-ps-hint">
                Section 53(1) waives the five years of service only where the employment ends by the expiry of the fixed
                term, so gratuity on one year of service needs this (a recorded contract end date that has been reached
                counts without it).
              </span>
            </span>
          </label>
        )}
        {employee.fixed_term_employment === true && !fixedTermExpired && (
          <label className="text-2xs text-ps-label flex items-start gap-1.5">
            <input type="checkbox" className="mt-0.5" checked={paidThoughLeftEarly}
              onChange={(e) => setPaidThoughLeftEarly(e.target.checked)} />
            <span>
              Left before the term ended, and the employer pays gratuity on one year of service
              <span className="block text-3xs text-ps-hint">
                The section&apos;s own words need five years here. The Ministry of Labour&apos;s answers of 25 October 2026 say
                one year under the contract is enough. Compute without this tick to see the amount each reading gives.
              </span>
            </span>
          </label>
        )}
        <label className="text-2xs text-ps-label flex items-center gap-1.5">
          <input type="checkbox" checked={isGovernment}
            onChange={(e) => setIsGovernment(e.target.checked)} />
          Government employee
        </label>
      </div>

      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <AskYesNo label="Left by death or disablement" value={onDeath} onChange={setOnDeath}
          hint="Gratuity then needs no minimum years of service." />
        <Money label="Salary to the last day" value={salaryToLastDay} onChange={setSalaryToLastDay} />
        <Money label="Leave encashment paid" value={leaveAmount} onChange={setLeaveAmount} />
        <label className={LABEL}>Leave days encashed
          <Input value={leaveDays} onChange={(e) => setLeaveDays(e.target.value.replace(/[^0-9]/g, ""))}
            inputMode="numeric" size="sm" className="mt-1" />
          <LeaveOwed clientId={clientId} employeeId={employee.id} leftOn={leavingDate} />
        </label>
        <Money label="Average of the last ten months (basic + DA)"
          value={averageTenMonths} onChange={setAverageTenMonths} placeholder=""
          hint="The exemption on leave pay, and on a gratuity outside the gratuity law, is worked on it." />
        {/* §10(10AA) is decided ENTIRELY by this: on retirement the leave pay is exempt up to the limit, otherwise it is fully taxable. */}
        <AskYesNo label="The leave is paid on retirement" value={onRetirement} onChange={setOnRetirement} yes="Yes, on retirement (at the age for it or otherwise)" no="No"
          hint="Decides whether the leave pay is exempt." />
        <Money label="Notice pay recovered" value={noticePay} onChange={setNoticePay}
          hint="Reduces what is PAID and never reduces the salary taxed." />
        <Money label="Loan recovered (0 if none)" value={loansOutstanding} onChange={setLoansOutstanding} placeholder="" />
        <Money label="Other recoveries" value={otherRecoveries} onChange={setOtherRecoveries} />
        <Money label="Gratuity exempted before (0 if none)" value={gratuityUsed} onChange={setGratuityUsed} placeholder=""
          hint="A lifetime limit across employers. For an employee covered by gratuity who leaves from 1 April 2026 it changes nothing, and the server says so." />
        <Money label="Leave pay exempted before (0 if none)" value={leaveUsed} onChange={setLeaveUsed} placeholder=""
          hint="A LIFETIME limit across employers." />
      </div>

      <LeaverBonusFields value={bonus} onChange={(next) => { setBonus(next); setResult(null); setConfirming(false); }} />

      <section aria-label="Other payments for leaving">
        <h3 className="text-2xs font-semibold text-ps-ink">Other payments for leaving</h3>
        <p className="text-3xs text-ps-hint mb-2">Severance, retrenchment or voluntary-retirement money. It goes on its own line of the year&apos;s salary statement.</p>
        <InLieuLines lines={inLieu} door="at_leaving" onChange={(next) => { setInLieu(next); setResult(null); setConfirming(false); }} />
      </section>

      <div className="flex items-center gap-2">
        <button onClick={preview} disabled={!canPreview || busy !== null}
          className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-40">
          {busy === "preview" ? "Computing…" : "Compute"}
        </button>
        {!canPreview && <span className="text-2xs text-ps-hint">A last working day first.</span>}
      </div>

      {err && <Callout tone="problem">{err}</Callout>}
      {done && <p className="text-xs px-3 py-2 rounded-lg bg-state-ready-surface text-state-ready">{done}</p>}

      {result && (
        <div className="space-y-3">
          <div className="ps-table-scroll">
            <table className="w-full text-2xs">
              <thead>
                <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                  <th className="py-1.5 pr-2">Component</th>
                  <th className="py-1.5 pr-2">Statute</th>
                  <th className="py-1.5 pr-2 text-right">Gross</th>
                  <th className="py-1.5 pr-2 text-right">Exempt</th>
                  <th className="py-1.5 text-right">Taxable</th>
                </tr>
              </thead>
              <tbody>
                {result.components.map((c, i) => (
                  <tr key={i} className="border-b border-ps-border">
                    <td className="py-1.5 pr-2 text-ps-ink">{c.label}</td>
                    <td className="py-1.5 pr-2 text-ps-hint">
                      {c.statute}{c.exempt_section ? `, exempt under ${c.exempt_words ?? c.exempt_section}` : ""}
                    </td>
                    <td className="py-1.5 pr-2 text-right">{fmt(c.gross_paise)}</td>
                    <td className="py-1.5 pr-2 text-right">{fmt(c.exempt_paise)}</td>
                    <td className="py-1.5 text-right">{fmt(c.taxable_paise)}</td>
                  </tr>
                ))}
                {result.deductions.map((d, i) => (
                  <tr key={`d${i}`} className="border-b border-ps-border text-state-attention">
                    <td className="py-1.5 pr-2">{d.label}</td>
                    <td className="py-1.5 pr-2 text-ps-hint">{d.statute}</td>
                    <td className="py-1.5 pr-2 text-right">− {fmt(d.gross_paise)}</td>
                    <td className="py-1.5 pr-2 text-right">—</td>
                    <td className="py-1.5 text-right">—</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            {[["Gross", result.totals.gross_paise],
              ["Taxable salary", result.totals.taxable_paise],
              ["Net payable", result.totals.net_payable_paise]].map(([label, value]) => (
              <div key={String(label)} className="rounded-lg border border-ps-border p-2.5">
                <p className="text-3xs text-ps-hint">{label}</p>
                <p className="text-sm font-semibold text-ps-ink">{fmt(Number(value ?? 0))}</p>
              </div>
            ))}
          </div>
          {/* The one thing about a settlement that is easy to get backwards. */}
          <p className="text-3xs text-ps-hint">
            A recovery reduces what the employer pays and never reduces the taxable salary —
            taking notice pay back does not un-earn the salary, so the two figures
            above legitimately differ.
          </p>

          {result.workings?.map((w, i) => <p key={i} className="text-2xs text-ps-label">{w}</p>)}
          <Notes gaps={result.gaps} problems={result.problems} />

          {canFinalize && !done && (
            <div className="rounded-xl border border-ps-border p-3">
              <p className="text-2xs font-semibold text-ps-ink">Record this settlement</p>
              <p className="text-3xs text-ps-hint mt-1">
                This ends the employment, withholds the year&apos;s tax on it, posts
                an immutable journal and closes the employee. It cannot be undone by
                editing — a correction is a reversal.
              </p>
              <div className="mt-2 flex items-end gap-3">
                <label className={LABEL}>Payment date
                  <DateInput id="settlement-payment-date" anchor={leavingDate || null} near={leavingDate || null} value={paymentDate} onChange={setPaymentDate} onStateChange={dates.watch("payment", "Payment date")}
                    size="sm" className="mt-1" />
                </label>
                {confirming ? (
                  <>
                    <Button variant="plain" size="none" onClick={record} disabled={busy !== null}
                      className="px-3 py-1.5 text-xs rounded-lg bg-state-problem text-white disabled:opacity-40">
                      {busy === "record" ? "Recording…" : "Yes, record it"}
                    </Button>
                    <button onClick={() => setConfirming(false)}
                      className="px-3 py-1.5 text-xs border border-ps-border rounded-lg text-ps-body">
                      Cancel
                    </button>
                  </>
                ) : (
                  <button onClick={() => setConfirming(true)} disabled={busy !== null}
                    className="px-3 py-1.5 text-xs rounded-lg bg-brand-dark text-white disabled:opacity-40">
                    Record settlement
                  </button>
                )}
              </div>
            </div>
          )}
          {!canFinalize && (
            <p className="text-2xs text-ps-hint">
              Recording a settlement needs payroll finalise rights. This is the
              computation only.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

// ─── Salary revisions ────────────────────────────────────────────────────────

function RevisionsSection({ employee, clientId, onSaved, onDirtyChange }: {
  employee: DrawerEmployee; clientId: string; onSaved: () => void;
  onDirtyChange: (dirty: boolean) => void;
}) {
  const [rows, setRows] = useState<SalaryRevisionRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [pay, setPay] = useState<RevisionBoxes>(NO_BOXES);
  const { basic, hraPercent, daPercent, lta, medical, special, other } = pay;
  const box = (key: keyof RevisionBoxes) => (value: string) => setPay((was) => ({ ...was, [key]: value }));
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [unread, setUnread] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // The date a new salary applies from: text that is not a date reads as blank (frontend_ux-19).
  const dates = useDateProblems();
  const { dirty, markSaved } = useDirtyFields({ effectiveFrom, pay, reason });
  useReportDirty(onDirtyChange, dirty);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.payroll.listSalaryRevisions(employee.id, clientId);
      const revisions = res?.data?.revisions;
      if (!revisions) throw new Error("unread");
      setRows(revisions);
      setUnread(false);
      // The server sends the newest first. A box already typed in is left alone.
      const start = revisionStart(revisions[0] ?? employee);
      setPay((was) => ({ ...start, ...Object.fromEntries(Object.entries(was).filter(([, typed]) => typed !== "")) }));
      markSaved();
    } catch { setRows([]); setUnread(true); } finally { setLoading(false); }
  }, [employee, clientId, markSaved]);

  useEffect(() => { load(); }, [load]);

  async function save() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    // A box that is typed in and cannot be read is asked about before anything is built: read as nothing, a revised basic of 45,00 would be a
    // basic of nil from that day (POST-A-571).
    const unreadable = unreadableBoxesSentence([
      ["Basic", basic], ["HRA %", hraPercent, "percent"], ["DA %", daPercent, "percent"], ["LTA", lta], ["Medical", medical],
      ["Special allowance", special], ["Other allowances", other],
    ]);
    const unsaid = unreadable ?? revisionQuestion(pay);
    if (unsaid) { setErr(unsaid); return; }
    setBusy(true); setErr(null);
    try {
      const res = await api.payroll.addSalaryRevision(employee.id, {
        client_id: clientId,
        effective_from: effectiveFrom,
        basic_paise: paiseFromRupeeInput(basic) ?? 0,
        // A PERCENTAGE, not paise — bps/100 back to the percent the router
        // takes, through the one parser rather than parseFloat.
        hra_percent: (bpsFromPercentInput(hraPercent) ?? 0) / 100,
        da_percent: (bpsFromPercentInput(daPercent) ?? 0) / 100,
        lta_paise: paiseFromRupeeInput(lta) ?? 0,
        medical_paise: paiseFromRupeeInput(medical) ?? 0,
        special_allowance_paise: paiseFromRupeeInput(special) ?? 0,
        other_allowances_paise: paiseFromRupeeInput(other) ?? 0,
        reason: reason.trim(),
      });
      if ((res as { success?: boolean })?.success === false) {
        throw new Error((res as { error?: string })?.error ?? "That did not save.");
      }
      setEffectiveFrom(""); setPay(NO_BOXES); setReason("");
      markSaved();
      await load();
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "That did not save.");
    } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-ps-border p-3">
        <p className="text-2xs font-semibold text-ps-ink">New revision</p>
        <p className="text-3xs text-ps-hint mt-1">
          The WHOLE component set as at the date, not a change to it. Months already
          finalised keep the figures they were paid on; a backdated revision creates a
          difference, and settling it is a separate decision — see §89 relief. The boxes
          start at the pay on file now, so type over only what changes.
        </p>
        <div className="grid grid-cols-2 gap-3 mt-3 max-sm:grid-cols-1">
          <label className={LABEL}>Effective from
            <DateInput id="drawer-revision-effective-from" value={effectiveFrom} onChange={setEffectiveFrom} onStateChange={dates.watch("effectiveFrom", "Effective from")}
              size="sm" className="mt-1" />
          </label>
          <Money label="Basic" value={basic} onChange={box("basic")} />
          <label className={LABEL}>HRA %
            <Input value={hraPercent} onChange={(e) => box("hraPercent")(e.target.value)}
              type="text" inputMode="decimal" size="sm" className="mt-1" />
          </label>
          <label className={LABEL}>DA %
            <Input value={daPercent} onChange={(e) => box("daPercent")(e.target.value)}
              type="text" inputMode="decimal" size="sm" className="mt-1" />
          </label>
          <Money label="LTA" value={lta} onChange={box("lta")} />
          <Money label="Medical" value={medical} onChange={box("medical")} />
          <Money label="Special allowance" value={special} onChange={box("special")} />
          <Money label="Other allowances" value={other} onChange={box("other")} />
          <label className={`${LABEL} col-span-2 max-sm:col-span-1`}>Reason
            <Input value={reason} onChange={(e) => setReason(e.target.value)}
              placeholder="Annual increment, promotion, correction…"
              size="sm" className="mt-1" />
          </label>
        </div>
        {err && <Callout tone="problem">{err}</Callout>}
        <div className="mt-3 flex justify-end">
          <Button variant="plain" size="none" onClick={save} disabled={busy || !effectiveFrom}
            className="px-3 py-1.5 text-xs rounded-lg bg-brand-dark text-white disabled:opacity-40">
            {busy ? "Saving…" : "Record revision"}
          </Button>
        </div>
      </div>

      {loading ? <LoadingRegion label="Loading the salary revisions"><SkeletonText lines={3} /></LoadingRegion>
        : unread ? <Callout tone="problem">The salary revisions could not be read, so whether there are any is not known and the boxes above do not start from them.</Callout>
        : rows.length === 0
          ? <EmptyState className="py-4" title="No revisions recorded" description="The employee master's own figures apply. Record a revision with the form above when the pay changes from a date." />
          : (
            <div className="ps-table-scroll">
              <table className="w-full text-2xs">
                <thead>
                  <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                    <th className="py-1.5 pr-2">Effective from</th>
                    <th className="py-1.5 pr-2 text-right">Basic</th>
                    <th className="py-1.5 pr-2 text-right">HRA %</th>
                    <th className="py-1.5 pr-2 text-right">DA %</th>
                    <th className="py-1.5">Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id} className="border-b border-ps-border">
                      <td className="py-1.5 pr-2 text-ps-ink">{formatDate(r.effective_from)}</td>
                      <td className="py-1.5 pr-2 text-right">{fmt(r.basic_paise)}</td>
                      <td className="py-1.5 pr-2 text-right">{r.hra_percent ?? 0}</td>
                      <td className="py-1.5 pr-2 text-right">{r.da_percent ?? 0}</td>
                      <td className="py-1.5 text-ps-label">{r.reason || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
    </div>
  );
}

// ─── Loans and advances ──────────────────────────────────────────────────────

function LoansSection({ employee, clientId, onDirtyChange }: {
  employee: DrawerEmployee; clientId: string; onDirtyChange: (dirty: boolean) => void;
}) {
  const [rows, setRows] = useState<EmployeeLoanRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [principal, setPrincipal] = useState("");
  const [instalment, setInstalment] = useState("");
  // Blank, never nought: an interest-free loan is a taxed benefit (Rule 3(7)(i)), so it is the CA who says it is one (POST-A-998).
  const [ratePercent, setRatePercent] = useState("");
  const [unread, setUnread] = useState(false);
  const [purpose, setPurpose] = useState("");
  const [startedOn, setStartedOn] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  // OPTIONAL date: text that is not a date reads as blank and the loan would be recorded with no start date (frontend_ux-19).
  const dates = useDateProblems();
  const { dirty, markSaved } = useDirtyFields({ principal, instalment, ratePercent, purpose, startedOn });
  useReportDirty(onDirtyChange, dirty);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.payroll.listEmployeeLoans(employee.id, clientId);
      const loans = res?.data?.loans;
      if (!loans) throw new Error("unread");
      setRows(loans);
      setUnread(false);
    } catch { setRows([]); setUnread(true); } finally { setLoading(false); }
  }, [employee.id, clientId]);

  useEffect(() => { load(); }, [load]);

  async function save() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    const unreadable = unreadableBoxesSentence([
      ["Principal", principal], ["Monthly instalment", instalment], ["Interest rate", ratePercent, "percent"],
    ]);
    const unsaid = unreadable ?? (ratePercent.trim() ? null : "Give the interest rate, 0 where the loan is interest-free.");
    if (unsaid) { setErr(unsaid); return; }
    setBusy(true); setErr(null); setNotes([]);
    try {
      const res = await api.payroll.addEmployeeLoan(employee.id, {
        client_id: clientId,
        principal_paise: paiseFromRupeeInput(principal) ?? 0,
        monthly_instalment_paise: paiseFromRupeeInput(instalment) ?? 0,
        interest_rate_bps: bpsFromPercentInput(ratePercent) ?? 0,
        purpose: purpose.trim(),
        started_on: startedOn || undefined,
      });
      if (!res?.success) throw new Error(res?.error ?? "That did not save.");
      setNotes(res.data?.notes ?? []);
      setPrincipal(""); setInstalment(""); setRatePercent(""); setPurpose("");
      markSaved();
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "That did not save.");
    } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-ps-border p-3">
        <p className="text-2xs font-semibold text-ps-ink">New loan or advance</p>
        <p className="text-3xs text-ps-hint mt-1">
          Recovered through the payslip AFTER the statutory deductions and only out of
          what is left — PF, ESI, professional tax and TDS are owed to somebody else.
        </p>
        <div className="grid grid-cols-2 gap-3 mt-3 max-sm:grid-cols-1">
          <Money label="Principal" value={principal} onChange={setPrincipal} />
          <Money label="Monthly instalment" value={instalment} onChange={setInstalment} />
          <label className={LABEL}>Interest rate %
            <Input value={ratePercent} onChange={(e) => setRatePercent(e.target.value)}
              type="text" inputMode="decimal" size="sm" className="mt-1" />
            <span className="text-3xs text-ps-hint">
              Zero is interest-free, and the shortfall against the SBI rate is then a
              perquisite. Recording the recovery does not value it.
            </span>
          </label>
          <label className={LABEL}>Started on
            <DateInput id="drawer-loan-started-on" value={startedOn} onChange={setStartedOn} onStateChange={dates.watch("startedOn", "Started on")}
              size="sm" className="mt-1" />
          </label>
          <label className={`${LABEL} col-span-2 max-sm:col-span-1`}>Purpose
            <Input value={purpose} onChange={(e) => setPurpose(e.target.value)}
              size="sm" className="mt-1" />
          </label>
        </div>
        {err && <Callout tone="problem">{err}</Callout>}
        {!!notes.length && (
          <div className="mt-2 rounded-lg border border-state-attention-border bg-state-attention-surface p-2.5">
            {notes.map((n, i) => <p key={i} className="text-2xs text-state-attention">· {n}</p>)}
          </div>
        )}
        <div className="mt-3 flex justify-end">
          <Button variant="plain" size="none" onClick={save} disabled={busy || !principal.trim()}
            className="px-3 py-1.5 text-xs rounded-lg bg-brand-dark text-white disabled:opacity-40">
            {busy ? "Saving…" : "Record loan"}
          </Button>
        </div>
      </div>

      {loading ? <LoadingRegion label="Loading the loans and advances"><SkeletonText lines={3} /></LoadingRegion>
        : unread ? <Callout tone="problem">The loans and advances could not be read, so whether there are any is not known.</Callout>
        : rows.length === 0
          ? <EmptyState className="py-4" title="No loans or advances recorded" description="Record a loan or salary advance with the form above; its recovery is then deducted from the payslips." />
          : (
            <div className="ps-table-scroll">
              <table className="w-full text-2xs">
                <thead>
                  <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                    <th className="py-1.5 pr-2">Purpose</th>
                    <th className="py-1.5 pr-2 text-right">Principal</th>
                    <th className="py-1.5 pr-2 text-right">Instalment</th>
                    <th className="py-1.5 pr-2 text-right">Outstanding</th>
                    <th className="py-1.5">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id} className="border-b border-ps-border">
                      <td className="py-1.5 pr-2 text-ps-ink">{r.purpose || "—"}</td>
                      <td className="py-1.5 pr-2 text-right">{fmt(r.principal_paise)}</td>
                      <td className="py-1.5 pr-2 text-right">{fmt(r.monthly_instalment_paise)}</td>
                      <td className="py-1.5 pr-2 text-right">{fmt(r.outstanding_paise)}</td>
                      <td className="py-1.5 text-ps-label">{r.status || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
    </div>
  );
}

// ─── Perquisites: rule 3 of the 1962 Rules, rule 15 of the 2026 Rules ──────────────────────────────────────────────

/** How many of the year's months, starting on no answer: twelve was what nobody had said (POST-A-998). */
function MonthsInTheYear({ label, value, onChange }: { label: string; value: string; onChange: (months: string) => void }) {
  return (
    <label className={LABEL}>{label}
      <Select value={value} onChange={(e) => onChange(e.target.value)} size="sm" className="mt-1">
        <option value="">Not stated</option>
        {Array.from({ length: 12 }, (_, i) => String(12 - i)).map((m) => <option key={m} value={m}>{m}</option>)}
      </Select>
    </label>
  );
}

function PerquisitesSection({ employee, clientId, onDirtyChange }: {
  employee: DrawerEmployee; clientId: string; onDirtyChange: (dirty: boolean) => void;
}) {
  const [fy, setFy] = useState(() => financialYearOfMonth(null));
  const [salaryForRule3, setSalaryForRule3] = useState("");
  const [accommodation, setAccommodation] = useState(false);
  const [populationLakh, setPopulationLakh] = useState("");
  const [accommodationMonths, setAccommodationMonths] = useState("");
  const [employerOwns, setEmployerOwns] = useState<boolean | null>(null);
  const [leaseRent, setLeaseRent] = useState("");
  const [rentRecovered, setRentRecovered] = useState("");
  const [motorCar, setMotorCar] = useState(false);
  const [engineLitres, setEngineLitres] = useState("");
  const [withDriver, setWithDriver] = useState<boolean | null>(null);
  const [employerBearsRunning, setEmployerBearsRunning] = useState<boolean | null>(null);
  // How the car is used picks the row of the rule's table; a wholly private one is valued on what it cost to buy and to run.
  const [carUse, setCarUse] = useState<"" | "partly" | "private" | "official">("");
  const [carMonths, setCarMonths] = useState("");
  const [carRunning, setCarRunning] = useState("");
  const [carCost, setCarCost] = useState("");
  const [carCharged, setCarCharged] = useState("");
  const [loan, setLoan] = useState(false);
  const [loanOutstanding, setLoanOutstanding] = useState("");
  const [loanMonths, setLoanMonths] = useState("");
  const [loanForDisease, setLoanForDisease] = useState<boolean | null>(null);
  const [sbiRatePercent, setSbiRatePercent] = useState("");
  const [loanInterestCharged, setLoanInterestCharged] = useState("");
  const [gifts, setGifts] = useState("");
  // The rule charges the whole of the year's gifts once they reach its limit; charging only the excess is the CA's own choice.
  const [giftsOnlyExcess, setGiftsOnlyExcess] = useState(false);
  const [electricCar, setElectricCar] = useState<boolean | null>(null);

  const [result, setResult] = useState<PerquisiteResult | null>(null);
  const [busy, setBusy] = useState<"value" | "record" | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const { dirty, markSaved } = useDirtyFields({
    fy, salaryForRule3, accommodation, populationLakh, accommodationMonths, employerOwns, leaseRent, rentRecovered, loanMonths, loanForDisease,
    motorCar, engineLitres, withDriver, employerBearsRunning, carUse, carMonths, carRunning, carCost, carCharged, loan, loanOutstanding,
    sbiRatePercent, loanInterestCharged, gifts, giftsOnlyExcess, electricCar,
  });
  useReportDirty(onDirtyChange, dirty);

  async function value() {
    // What is valued here is what Record then stores, so a box that cannot be read stops the valuation and is named (POST-A-571).
    const unreadable = unreadableBoxesSentence([
      ["Salary for valuing benefits", salaryForRule3], ["Actual lease rent", leaseRent], ["Rent recovered from the employee", rentRecovered],
      ["Maximum loan outstanding", loanOutstanding], ["SBI rate", sbiRatePercent, "percent"], ["Interest charged on the loan", loanInterestCharged],
      ["Gifts", gifts], ["Engine capacity (litres)", engineLitres, "quantity"], ["Running and maintenance for the year", carRunning],
      ["Actual cost of the car", carCost], ["Charged to the employee", carCharged],
    ]);
    if (unreadable) { setResult(null); setDone(null); setErr(unreadable); return; }
    setBusy("value"); setErr(null); setDone(null);
    try {
      const res = await api.payroll.valuePerquisites(employee.id, {
        client_id: clientId, fy,
        // ABSENT where a box is empty: the server values nothing until each thing the value turns on is said, and names what is missing (POST-A-998).
        salary_for_rule_3_paise: salaryForRule3.trim() ? paiseFromRupeeInput(salaryForRule3) : null,
        accommodation,
        population_lakh: populationLakh ? Number(populationLakh) : null,
        accommodation_months: accommodationMonths ? Number(accommodationMonths) : null,
        employer_owns_accommodation: employerOwns,
        actual_lease_rent_paise: leaseRent.trim() ? paiseFromRupeeInput(leaseRent) : null,
        rent_recovered_from_employee_paise: paiseFromRupeeInput(rentRecovered) ?? 0,
        motor_car: motorCar,
        engine_litres: engineLitres.trim() ? parseQuantity(engineLitres) : null,   // text that cannot be read was refused above
        with_driver: withDriver,
        car_is_electric: electricCar,
        employer_bears_running_costs: employerBearsRunning,
        car_months: carMonths ? Number(carMonths) : null,
        car_wholly_official: carUse ? carUse === "official" : null,
        car_wholly_personal: carUse ? carUse === "private" : null,
        // The box is drawn for a private car alone, so what it held before the use was changed is not sent.
        car_amount_recovered_paise: carUse === "private" ? paiseFromRupeeInput(carCharged) ?? 0 : 0,
        // ABSENT, not zero: a private car with a figure missing is not valued, and the answer names the figure.
        car_running_expenditure_paise: carRunning.trim() === "" ? null : paiseFromRupeeInput(carRunning),
        car_actual_cost_paise: carCost.trim() === "" ? null : paiseFromRupeeInput(carCost),
        loan,
        loan_maximum_outstanding_paise: loanOutstanding.trim() ? paiseFromRupeeInput(loanOutstanding) : null,
        loan_months: loanMonths ? Number(loanMonths) : null,
        loan_for_specified_disease: loanForDisease,
        // ABSENT, not zero. Sending 0 would claim SBI lends free; absent, the server values nothing and lists what SBI
        // published for the first day of the year, by kind of loan.
        sbi_rate_bps: sbiRatePercent.trim() === "" ? null : bpsFromPercentInput(sbiRatePercent),
        loan_interest_charged_paise: paiseFromRupeeInput(loanInterestCharged) ?? 0,
        gifts_total_paise: paiseFromRupeeInput(gifts) ?? 0,
        gifts_only_the_excess: giftsOnlyExcess,
      });
      if (!res?.success) throw new Error(res?.error ?? "That did not compute.");
      setResult(objectWithLists<PerquisiteResult>(res.data, "items"));
    } catch (e) {
      setResult(null);
      setErr(e instanceof Error ? e.message : "That did not compute.");
    } finally { setBusy(null); }
  }

  async function record() {
    if (!result?.items?.length) return;
    setBusy("record"); setErr(null);
    try {
      const res = await api.payroll.recordPerquisites(employee.id, {
        client_id: clientId, fy, items: result.items,
      }) as { success?: boolean; error?: string;
              data?: { what_it_means?: string; statement_note?: string } | null };
      if (res?.success === false) {
        throw new Error(res?.error ?? "That did not record.");
      }
      // THE SERVER'S OWN SENTENCE, not a second one written here (PAY-07).
      // This message used to say only that the values reach Form 16 through
      // 24Q Annexure II — true, and it read as reassurance, because until
      // migration 368 the Annexure was the ONLY place they reached: not one of
      // the year's twelve §192 deductions included them. They do now, from the
      // next run computed, and only the backend knows that — so it says it.
      // Where they reach and which statement the employee is given is the server's sentence for the year's Act (POST-A-629).
      setDone([res?.data?.what_it_means, res?.data?.statement_note].filter(Boolean).join(" "));
      markSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "That did not record.");
    } finally { setBusy(null); }
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3">
        <label className={LABEL}>Financial year
          <YearPicker className="mt-1" value={fy}
          onChange={v => { setFy(v); setResult(null); setDone(null); }} />
        </label>
        <Money label="Salary for valuing benefits" value={salaryForRule3} onChange={setSalaryForRule3} />
      </div>
      <p className="text-3xs text-ps-hint">
        The rule&apos;s own meaning of salary, not gross: basic, dearness allowance that counts for retirement, bonus,
        commission, fees and taxable allowances. Only accommodation uses it.
      </p>

      <details className="rounded-xl border border-ps-border p-3">
        <summary className="text-2xs font-semibold text-ps-ink cursor-pointer">
          Accommodation
        </summary>
        <label className="text-2xs text-ps-label flex items-center gap-1.5 mt-2">
          <input type="checkbox" checked={accommodation}
            onChange={(e) => setAccommodation(e.target.checked)} />
          Accommodation provided
        </label>
        {accommodation && (
          <div className="grid grid-cols-2 gap-3 mt-2 max-sm:grid-cols-1">
            <label className={LABEL}>City population (lakh)
              <Input value={populationLakh} onChange={(e) => setPopulationLakh(e.target.value.replace(/[^0-9]/g, ""))}
                inputMode="numeric" size="sm" className="mt-1" />
            </label>
            <AskYesNo label="Whose house it is" value={employerOwns} onChange={setEmployerOwns} yes="The employer's own" no="Taken on lease by the employer" />
            <MonthsInTheYear label="Months provided in the year" value={accommodationMonths} onChange={setAccommodationMonths} />
            <Money label="Actual lease rent" value={leaseRent} onChange={setLeaseRent} />
            <Money label="Rent recovered from the employee" value={rentRecovered} onChange={setRentRecovered} />
          </div>
        )}
      </details>

      <details className="rounded-xl border border-ps-border p-3">
        <summary className="text-2xs font-semibold text-ps-ink cursor-pointer">
          Motor car
        </summary>
        <label className="text-2xs text-ps-label flex items-center gap-1.5 mt-2">
          <input type="checkbox" checked={motorCar} onChange={(e) => setMotorCar(e.target.checked)} />
          Car provided
        </label>
        {motorCar && (
          <div className="grid grid-cols-2 gap-3 mt-2 max-sm:grid-cols-1">
            <label className={LABEL}>How the car is used
              <Select value={carUse} onChange={(e) => setCarUse(e.target.value as typeof carUse)} size="sm" className="mt-1">
                <option value="">Not stated</option>
                <option value="partly">Partly for work, partly private</option>
                <option value="private">Wholly private</option>
                <option value="official">Wholly for work</option>
              </Select>
            </label>
            <MonthsInTheYear label="Months provided in the year" value={carMonths} onChange={setCarMonths} />
            {carUse === "private" && (
              <>
                <Money label="Running and maintenance for the year" value={carRunning} onChange={setCarRunning}
                  hint="What the employer spent or reimbursed, the driver's pay included." />
                <Money label="Actual cost of the car" value={carCost} onChange={setCarCost}
                  hint="10% a year of it is added. The rule takes the cost for a hired car too and says nothing of hire charges." />
                <Money label="Charged to the employee" value={carCharged} onChange={setCarCharged} />
              </>
            )}
            {carUse === "partly" && (
            <label className={LABEL}>Engine capacity (litres)
              <Input value={engineLitres} onChange={(e) => setEngineLitres(e.target.value)}
                type="text" inputMode="decimal" size="sm" className="mt-1" />
            </label>
            )}
            {carUse !== "official" && (
            <AskYesNo label="Employer bears running costs" value={employerBearsRunning} onChange={setEmployerBearsRunning} />
            )}
            {carUse === "partly" && (
              <>
                <AskYesNo label="With driver" value={withDriver} onChange={setWithDriver} />
                <AskYesNo label="Electric car" value={electricCar} onChange={setElectricCar} />
              </>
            )}
          </div>
        )}
      </details>

      <details className="rounded-xl border border-ps-border p-3">
        <summary className="text-2xs font-semibold text-ps-ink cursor-pointer">
          Interest-free or low-interest loan
        </summary>
        <label className="text-2xs text-ps-label flex items-center gap-1.5 mt-2">
          <input type="checkbox" checked={loan} onChange={(e) => setLoan(e.target.checked)} />
          Loan provided
        </label>
        {loan && (
          <div className="grid grid-cols-2 gap-3 mt-2 max-sm:grid-cols-1">
            <AskYesNo label="Is it for treating a disease the rule names?" value={loanForDisease} onChange={setLoanForDisease} />
            <Money label="Maximum monthly outstanding" value={loanOutstanding} onChange={setLoanOutstanding} />
            <MonthsInTheYear label="Months owed in the year" value={loanMonths} onChange={setLoanMonths} />
            <label className={LABEL}>SBI rate %
              <Input value={sbiRatePercent} onChange={(e) => setSbiRatePercent(e.target.value)}
                type="text" inputMode="decimal" placeholder="leave blank to see SBI's rates"
                size="sm" className="mt-1" />
              <span className="text-3xs text-ps-hint">
                SBI&apos;s rate on the first day of the year for the same kind of loan. Leave it
                blank and press the button below: the loan is not valued, and what SBI
                published for that year is listed.
              </span>
            </label>
            <Money label="Interest actually charged" value={loanInterestCharged} onChange={setLoanInterestCharged} />
          </div>
        )}
      </details>

      <div>
        <Money label="Gifts and vouchers for the year" value={gifts} onChange={setGifts} />
        <label className="text-2xs text-ps-label flex items-center gap-1.5 mt-1.5">
          <input type="checkbox" checked={giftsOnlyExcess}
            onChange={(e) => setGiftsOnlyExcess(e.target.checked)} />
          Charge only the amount over the yearly limit (the rule itself charges the whole amount)
        </label>
      </div>

      <div className="flex items-center gap-2">
        <button onClick={value} disabled={busy !== null}
          className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-40">
          {busy === "value" ? "Valuing…" : "Value these benefits"}
        </button>
      </div>

      {err && <Callout tone="problem">{err}</Callout>}
      {done && <p className="text-xs px-3 py-2 rounded-lg bg-state-ready-surface text-state-ready">{done}</p>}

      {result && (
        <div className="space-y-3">
          {result.items?.length ? (
            <div className="ps-table-scroll">
              <table className="w-full text-2xs">
                <thead>
                  <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                    <th className="py-1.5 pr-2">Perquisite</th>
                    <th className="py-1.5 pr-2">Rule</th>
                    <th className="py-1.5 text-right">Value</th>
                  </tr>
                </thead>
                <tbody>
                  {result.items.map((i, n) => (
                    <tr key={n} className="border-b border-ps-border">
                      <td className="py-1.5 pr-2 text-ps-ink">{i.label}
                        {i.note && <span className="block text-3xs text-ps-hint">{i.note}</span>}</td>
                      <td className="py-1.5 pr-2 text-ps-hint">{i.rule}</td>
                      <td className="py-1.5 text-right">{fmt(i.value_paise)}</td>
                    </tr>
                  ))}
                  <tr className="font-semibold text-ps-ink">
                    <td className="py-1.5 pr-2" colSpan={2}>Total perquisites</td>
                    <td className="py-1.5 text-right">{fmt(result.total_paise)}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-xs text-ps-hint">Nothing valued — no benefit was described.</p>
          )}

          <Notes gaps={result.gaps} />

          {!!result.items?.length && (
            <div className="rounded-xl border border-ps-border p-3">
              <p className="text-2xs font-semibold text-ps-ink">Record for {fy}</p>
              <p className="text-3xs text-ps-hint mt-1">
                Replaces the year&apos;s whole set rather than adding to it — a car
                returned in June must not stay valued for the full year.
                {result.statement_note ? ` ${result.statement_note}` : ""}
              </p>
              <div className="mt-2 flex justify-end">
                <Button variant="plain" size="none" onClick={record} disabled={busy !== null}
                  className="px-3 py-1.5 text-xs rounded-lg bg-brand-dark text-white disabled:opacity-40">
                  {busy === "record" ? "Recording…" : "Record for the year"}
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ─── §89(1) relief on arrears ────────────────────────────────────────────────

/** One earlier year. `regime` is that year's own: "" is not stated, and the server then asks for it (POST-A-998). */
type ArrearYear = { fy: string; amount: string; income: string; regime: "" | "new" | "old" };
const NEW_ARREAR_YEAR: ArrearYear = { fy: "", amount: "", income: "", regime: "" };

function ReliefSection({ employee, clientId, onDirtyChange }: {
  employee: DrawerEmployee; clientId: string; onDirtyChange: (dirty: boolean) => void;
}) {
  const [receiptFy, setReceiptFy] = useState(() => financialYearOfMonth(null));
  const [totalIncome, setTotalIncome] = useState("");
  const [useNewRegime, setUseNewRegime] = useState<boolean | null>(null);
  const [form10e, setForm10e] = useState("");
  const [slices, setSlices] = useState<ArrearYear[]>([NEW_ARREAR_YEAR]);
  const [result, setResult] = useState<ArrearsReliefResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // A WORKSHEET, NOT A SAVE: nothing here is stored — computing §89 relief
  // answers and keeps nothing — so there is no `markSaved()`. Its typing (a slice
  // per year, each with two amounts) is still what a section switch or a close
  // would throw away, so the drawer asks about it like the others.
  const { dirty } = useDirtyFields({ receiptFy, totalIncome, useNewRegime, form10e, slices });
  const [otherDirty, setOtherDirty] = useState(false);
  useReportDirty(onDirtyChange, dirty || otherDirty);

  async function compute() {
    const unreadable = unreadableBoxesSentence([
      ["Total income of the year of receipt", totalIncome],
      ...slices.flatMap((s, i): Array<[string, string]> => [
        [`Arrears, year ${i + 1}`, s.amount], [`Total income, year ${i + 1}`, s.income],
      ]),
    ]);
    if (unreadable) { setResult(null); setErr(unreadable); return; }
    // A year with a box filled and its name or its arrears left out used to be dropped without a word, and the relief worked on the others.
    const half = slices.findIndex((s) => (s.fy.trim() || s.amount.trim() || s.income.trim()) && !(s.fy.trim() && s.amount.trim()));
    if (half >= 0) { setResult(null); setErr(`Year ${half + 1}: give the financial year and the arrears that belong to it, or clear its boxes.`); return; }
    setBusy(true); setErr(null);
    try {
      const res = await api.payroll.arrearsRelief(employee.id, {
        client_id: clientId,
        receipt_fy: receiptFy,
        // A blank is "not said", which the server asks for. The reader turns it into nought.
        total_income_receipt_year_paise: totalIncome.trim() ? paiseFromRupeeInput(totalIncome) : null,
        use_new_regime: useNewRegime,
        // Absent, not empty string: an employer gives the relief on the form
        // (§192(2A) with Rule 21AA), and the server says so rather than
        // returning a zero that reads as "no relief due".
        form_10e_acknowledgement: form10e.trim() || null,
        arrears: slices
          .filter((s) => s.fy.trim() && s.amount.trim())
          .map((s) => ({
            fy: s.fy.trim(),
            amount_paise: paiseFromRupeeInput(s.amount) ?? 0,
            total_income_that_year_paise: s.income.trim() ? paiseFromRupeeInput(s.income) : null,
            use_new_regime: s.regime === "" ? null : s.regime === "new",
          })),
      });
      if (!res?.success) throw new Error(res?.error ?? "That did not compute.");
      setResult(objectOrNull<ArrearsReliefResult>(res.data));
    } catch (e) {
      setResult(null);
      setErr(e instanceof Error ? e.message : "That did not compute.");
    } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4">
      <p className="text-3xs text-ps-hint">
        Salary is taxed in the year of RECEIPT (§15), so a revision backdated three
        years lands three years&apos; arrears in one year and pushes the employee
        through slabs they would never have reached. §89 compares the tax with what
        would have been paid had each instalment fallen in its own year.
      </p>

      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>Year of receipt
          <YearPicker className="mt-1" value={receiptFy} onChange={setReceiptFy} />
        </label>
        <Money label="Total income in the year of receipt" value={totalIncome} onChange={setTotalIncome} />
        <label className={LABEL}>Form 10E acknowledgement
          <Input value={form10e} onChange={(e) => setForm10e(e.target.value)}
            placeholder="filed on the e-filing portal"
            size="sm" className="mt-1" />
          <span className="text-3xs text-ps-hint">
            §192(2A) with Rule 21AA: the employer gives the relief on Form 10E (Form
            No. 39 from tax year 2026-27, rule 73 of the 2026 Rules). Nothing here
            files it.
          </span>
        </label>
        <AskYesNo label="Regime in the year of receipt (§115BAC)" value={useNewRegime} onChange={setUseNewRegime} yes="New regime" no="Old regime" />
      </div>

      <div className="rounded-xl border border-ps-border p-3">
        <p className="text-2xs font-semibold text-ps-ink">
          Which year each slice of the arrears belongs to
        </p>
        <p className="text-3xs text-ps-hint mt-1">
          The total income for an earlier year comes off the employee&apos;s own
          return — the employer never held it, so it is asked for rather than assumed. So does
          the regime it was taxed under, which may differ from the year of receipt&apos;s.
        </p>
        {slices.map((s, i) => (
          <div key={i} className="grid grid-cols-4 gap-3 mt-2 max-sm:grid-cols-1">
            <label className={LABEL}>Financial year
              <Input value={s.fy} placeholder="2023-24"
                onChange={(e) => setSlices((v) => v.map((x, n) => n === i ? { ...x, fy: e.target.value } : x))}
                size="sm" className="mt-1" />
            </label>
            <Money label="Arrears for that year" value={s.amount}
              onChange={(val) => setSlices((v) => v.map((x, n) => n === i ? { ...x, amount: val } : x))} />
            <Money label="Total income that year" value={s.income}
              onChange={(val) => setSlices((v) => v.map((x, n) => n === i ? { ...x, income: val } : x))} />
            <label className={LABEL}>Regime that year
              <Select value={s.regime} size="sm" className="mt-1"
                onChange={(e) => setSlices((v) => v.map((x, n) => n === i ? { ...x, regime: e.target.value as ArrearYear["regime"] } : x))}>
                <option value="">Not stated</option>
                <option value="new">New regime</option>
                <option value="old">Old regime</option>
              </Select>
            </label>
          </div>
        ))}
        <div className="mt-2 flex gap-2">
          <button onClick={() => setSlices((v) => [...v, NEW_ARREAR_YEAR])}
            className="px-2.5 py-1 text-2xs border border-ps-border rounded-lg text-ps-body hover:bg-ps-bg">
            Add a year
          </button>
          {slices.length > 1 && (
            <button onClick={() => setSlices((v) => v.slice(0, -1))}
              className="px-2.5 py-1 text-2xs border border-ps-border rounded-lg text-ps-body hover:bg-ps-bg">
              Remove the last
            </button>
          )}
        </div>
      </div>

      <button onClick={compute} disabled={busy}
        className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-40">
        {busy ? "Computing…" : "Compute §89 relief"}
      </button>

      {err && <Callout tone="problem">{err}</Callout>}

      {result && (
        <div className="space-y-3">
          {/* NOT AVAILABLE IS AN ANSWER WITH A REASON, and it must not read as
              "nil relief due": no Form 10E, or a year whose statutory rates the
              registry does not hold. §89 compares years AT THEIR OWN RATES, so
              a substituted year makes the whole relief a plausible fiction. */}
          {result.available === false ? (
            <div className="rounded-lg border border-state-attention-border bg-state-attention-surface p-3">
              <p className="text-2xs font-semibold text-state-attention">Relief is not available</p>
              <p className="text-2xs text-state-attention mt-1">
                {result.blocked_reason || "The server did not say why."}
              </p>
            </div>
          ) : (
            // Rule 21A(2): the first figure less the second is what the arrears add to the year of receipt, and the relief is the
            // excess of that over what they would have added to the years they belong to.
            <div className="grid grid-cols-4 gap-3 max-sm:grid-cols-1">
              {[["Tax of the year of receipt, with the arrears", result.tax_with_arrears_paise],
                ["The same without them", result.tax_without_arrears_paise],
                ["What they add in the earlier years", result.difference_b_paise],
                ["§89 relief", result.relief_paise]].map(([label, v]) => (
                <div key={String(label)} className="rounded-lg border border-ps-border p-2.5">
                  <p className="text-3xs text-ps-hint">{label}</p>
                  <p className="text-sm font-semibold text-ps-ink">{fmt(Number(v ?? 0))}</p>
                </div>
              ))}
            </div>
          )}
          <Notes gaps={result.gaps} />
          {result.notes?.map((n, i) => <p key={i} className="text-2xs text-ps-label">{n}</p>)}
        </div>
      )}
      <InLieuRelief employeeId={employee.id} clientId={clientId} onDirtyChange={setOtherDirty} />
    </div>
  );
}

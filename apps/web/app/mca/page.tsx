"use client";

/**
 * MCA Module — Ministry of Corporate Affairs / ROC Compliance Tracker
 * Companies Act 2013:
 *   Section 92: Annual return (MGT-7) within 60 days of AGM
 *   Section 137: Filing of financial statements (AOC-4) within 30 days of AGM
 *   Section 139: Auditor appointment (ADT-1) within 15 days of AGM
 *   Section 10A: Commencement of business (INC-20A) within 180 days
 *   Section 77: Charge registration (CHG-1) within 30 days
 *   Rule 12A (Appointment and Qualification of Directors Rules), as substituted by G.S.R. 943(E) from 31-03-2026: Form DIR-3 KYC Web
 *     by 30 June after every third consecutive financial year, and within 30 days of a change in contact details. No KYC year is
 *     computed (POST-A-735): the notification does not say from which year the three are counted; see DIR3_KYC_RULE below.
 */

import { useState, useEffect, useMemo } from "react";
import {
  Building2, FileText, CheckCircle, AlertTriangle, Clock,
  Plus, AlertCircle, Users, Calendar,
} from "lucide-react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { api } from "@/lib/api";
import { getFirmId } from "@/lib/data/getFirmId";
import { getClients } from "@/lib/data/clients";
import type { Client } from "@/lib/types";
import { useToast } from "@/components/ui/use-toast";
import { obligationNote } from "@/lib/compliance/obligationNote";
import { DataTable } from "@/components/ui/data-table";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import type { BulkAction, Column, FilterDef } from "@/lib/table/types";
import { currentFinancialYearLabel, daysBetweenLocalISO, toLocalISO } from "@/lib/dateMath";
import { filingTrackerStatus, calendarWordForMcaStatus, type FilingTrackerStatus } from "@/lib/compliance/overdue";
import { formatDate, formatMonthYear, todayIstISO } from "@/lib/dates/format";
import { isCompaniesActCompany } from "@/lib/entityObligations";
import { Callout } from "@/components/ui/callout";
import { formatCroreLakh } from "@/lib/money/format";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { selectAll } from "@/lib/supabase/selectAll";
import FilingDemoWizard, { fetchFilingDemoCapabilities } from "@/components/FilingDemoWizard";
import { useFilingChoices } from "@/lib/mca/useFilingChoices";
import { chosenCompany, preselectedYear } from "@/lib/mca/filingChoices";
import { usePermissions } from "@/lib/auth/AuthContext";
import { PRODUCT_NAME } from "@/lib/brand";

// ─── Types ───────────────────────────────────────────────────────────────────

type FilingStatus = FilingTrackerStatus;      // nothing in the product writes "Not applicable" to this table (the API allows not_started, in_progress, filed, overdue), but the table's own CHECK in migration 038 still names not_applicable, so it is read

interface MCAFiling {
  id: string;
  firm_id?: string;
  client_id: string;
  client_name: string;
  company_cin: string;
  form_type: string;
  period: string;
  due_date: string;
  filed_date: string | null;
  srn: string | null;
  status: FilingStatus;
  notes: string | null;
}

interface Director {
  id: string;
  name: string;
  din: string;
  pan: string;
  designation: string;
  appointment_date: string;
  kyc_due_date: string;
}

interface CompanyClient {
  id: string;
  client_name: string;
  cin: string;
  incorp_date: string;
  auth_capital_paise: number;
  paidup_capital_paise: number;
  regd_office: string;
}

// ─── Constants ───────────────────────────────────────────────────────────────


const FORM_TYPES = [
  { value: "AOC-4",      label: "AOC-4 — Annual Financial Statement (Section 137)" },
  { value: "MGT-7",      label: "MGT-7 — Annual Return Pvt Ltd (Section 92)" },
  { value: "MGT-7A",     label: "MGT-7A — Annual Return OPC/Small Co (Section 92)" },
  { value: "ADT-1",      label: "ADT-1 — Auditor Appointment (Section 139)" },
  { value: "INC-20A",    label: "INC-20A — Commencement of Business (Section 10A)" },
  { value: "DIR-3 KYC",  label: "DIR-3 KYC — Director KYC (Rule 12A)" },
  { value: "CHG-1",      label: "CHG-1 — Charge Creation (Section 77)" },
  { value: "MSME-1",     label: "MSME-1 — Outstanding payments to MSME" },
];

/** The forms this page lists and filters by stay FORM_TYPES (filings of all of them may exist). The forms a NEW filing may be made
 *  on are the ones `POST /api/mca-workspace/filings` takes (POST-A-442): INC-20A, DIR-3 KYC and MSME-1 are not among them, because
 *  which list each belongs on (the Annual or the Event tab) and what rule dates it is not settled, and the server does not guess. */
const FORMS_NOT_CREATED_HERE = new Set(["INC-20A", "DIR-3 KYC", "MSME-1"]);
const ADD_FORM_TYPES = FORM_TYPES.filter(f => !FORMS_NOT_CREATED_HERE.has(f.value));

const TABS = ["Companies", "Filings", "Directors", "Deadlines"];

const STATUS_STYLE: Record<FilingStatus, string> = {
  Filed:    "bg-state-ready-surface text-state-ready",
  Pending:  "bg-state-attention-surface text-state-attention",
  Overdue:  "bg-state-problem-surface text-state-problem",
  "Not applicable": "bg-ps-muted text-ps-label",
};

// Key annual MCA deadlines — Companies Act 2013. This is a generic "upcoming
// deadlines" summary (not tied to any one company's actual AGM date), so it
// assumes the statutory-latest AGM fallback of 30 Sep — the same convention
// services/compliance_engine.py::MCA_AGM_OFFSET_DAYS uses on the backend.
// Recomputed relative to the real current date every time this module loads,
// rather than a year hardcoded once (R3.1 fix — the previous version froze
// both "today" and every deadline's year, so it silently went stale).
function _nextOccurrence(month: number, day: number): Date {
  const todayISO = todayIstISO();
  const year = Number(todayISO.slice(0, 4));
  const thisYear = new Date(year, month - 1, day);
  // Compare calendar dates, not a midnight Date against a live instant — a
  // direct `thisYear >= today` comparison is false on the target day itself
  // (any time after local midnight already exceeds thisYear's own midnight),
  // which would wrongly skip straight to next year on the one day it's due.
  return toLocalISO(thisYear) >= todayISO ? thisYear : new Date(year + 1, month - 1, day);
}
function _daysUntil(d: Date): number {
  return daysBetweenLocalISO(todayIstISO(), toLocalISO(d)) ?? 0;
}
function _fmtShort(d: Date): string {
  // `d` is a local-midnight anchor (new Date(y, m, day)), so it is read through
  // toLocalISO — its LOCAL calendar day — and not as an instant.
  return formatDate(toLocalISO(d));
}
function _agm(): Date {
  return _nextOccurrence(9, 30); // statutory-latest AGM (30 Sep)
}
// The financial year the cards above belong to: an AGM held by 30 September closes the year that ended on 31 March of the
// same calendar year, so it is the year of that 31 March. Derived from the same AGM the cards are dated from, so the heading
// cannot name one year while the cards show another (it used to say "FY 2025-26 / 2026-27" whatever the date).
function _agmFinancialYear(): string {
  return currentFinancialYearLabel(new Date(_agm().getFullYear(), 2, 31));
}
function _fromAgm(days: number): Date {
  const agm = _agm();
  return new Date(agm.getFullYear(), agm.getMonth(), agm.getDate() + days);
}
function _nextMsme1(): { date: Date; label: string; period: string } {
  const h1 = _nextOccurrence(10, 31);  // Apr-Sep half, due 31 Oct
  const h2 = _nextOccurrence(4, 30);   // Oct-Mar half, due 30 Apr
  return h1 < h2
    ? { date: h1, label: "MSME-1 (H1)", period: `Apr–Sep ${h1.getFullYear()}` }
    : { date: h2, label: "MSME-1 (H2)", period: `Oct ${h2.getFullYear() - 1}–Mar ${h2.getFullYear()}` };
}
// A FUNCTION, not a module constant, and that is the whole point.
//
// This was `const KEY_DEADLINES = [...]` evaluated once when the bundle loaded,
// against a `const TODAY = new Date()` captured at the same moment, so "N days
// remaining" and the amber-under-30 colour were frozen at page load — and a
// compliance dashboard is exactly the tab somebody leaves open. Open it on the
// 29th and it still read "1 day remaining" a week later, having gone through a
// statutory due date without changing.
//
// The header comment above _nextOccurrence already records this being fixed
// once, from a version that froze the YEAR as well. This is the same defect one
// level down: the year moved, the day did not.
function keyDeadlines() {
  const agm = _agm();
  const msme1 = _nextMsme1();
  return [
    { label: "ADT-1",      date: _fmtShort(_fromAgm(15)), note: "Section 139 — 15 days from AGM", daysLeft: _daysUntil(_fromAgm(15)) },
    { label: "AOC-4",      date: _fmtShort(_fromAgm(30)), note: "Section 137 — 30 days from AGM", daysLeft: _daysUntil(_fromAgm(30)) },
    { label: "MGT-7/7A",   date: _fmtShort(_fromAgm(60)), note: "Section 92 — 60 days from AGM", daysLeft: _daysUntil(_fromAgm(60)) },
    { label: msme1.label,  date: _fmtShort(msme1.date), note: `Half-yearly — ${msme1.period}`, daysLeft: _daysUntil(msme1.date) },
  ];
}

// MCA filings, companies, and directors are loaded from the firm's real data;
// empty until recorded (no fictional seed records shown to users).

/** `mca_filings.status` is written as not_started | in_progress | filed | overdue, and migration 038's CHECK also names not_applicable; the one
 * rule (lib/compliance/overdue) speaks the compliance calendar's words, so the stored word is mapped first (`calendarWordForMcaStatus`). A row moved to "overdue" by hand with a date still ahead reads Overdue, as it does on
 * the Deadlines screen; the date alone no longer decides (POST-A-280). A row read straight from the table still holds its STORED word in
 * `status`, which is why this takes the row and not a pair of dates. */
function computeStatus(row: { due_date: string; filed_date: string | null; status: string }): FilingStatus {
  return filingTrackerStatus({ due_date: row.due_date, filed_date: row.filed_date, filing_status: calendarWordForMcaStatus(row.status) });
}

/** Days from today until a director's KYC due date (negative once overdue), or null where no date is recorded on the director.
 * A director with no date was "Due in 0d" and counted among the KYC due within 30 days (POST-A-735): an unknown is not a value. */
function daysUntilKyc(kycDueDate: string): number | null {
  return daysBetweenLocalISO(todayIstISO(), kycDueDate);
}

/** DIR-3 KYC as Rule 12A now stands (POST-A-735). G.S.R. 943(E) of 31-12-2025, in force on 31-03-2026, substituted the rule: Form No. DIR-3 KYC
 * Web by 30 June of the year after every third consecutive financial year (12A(1)), and within thirty days of a change in the director's personal
 * mobile number, email address or residential address (12A(2)). It replaced the yearly e-form due on 30 September, which this screen kept stating.
 * The notification has no transition provision and does not say from which financial year the three are counted, so NO KYC date is computed: a
 * director's due date is the one the CA records on the director. Both sentences are shown on the Directors and the Deadlines tabs. */
const DIR3_KYC_RULE = "DIR-3 KYC: since 31 March 2026, Rule 12A of the Companies (Appointment and Qualification of Directors) Rules asks every DIN holder to file Form DIR-3 KYC Web by 30 June after every third consecutive financial year, and within 30 days of a change in their mobile number, email or residential address.";
const DIR3_KYC_NO_DATE = `${PRODUCT_NAME} computes no KYC year, because the amendment that made the rule three-yearly (G.S.R. 943(E)) does not say from which financial year the three are counted. A director's KYC due date is the one recorded on the director in the client's Compliance → MCA workspace.`;

// Capital is rendered by `formatCroreLakh` in lib/money/format — MOVED there
// from this file so the client MCA screen could share it. That screen had its
// own `crore()`, which divided PAISE by the rupee crore and showed every
// company's capital 100× too large.

/**
 * What a filing recorded as filed says about the compliance calendar when its obligation was NOT closed by the same click
 * (POST-A-267): the server's own sentence, read through the one helper behind a fixed lead, or nothing. The page decides
 * nothing about the state, and a closed or already-filed obligation is not worth saying.
 *
 * It is returned as TEXT for the success message to carry, never shown as a toast of its own: the toaster holds ONE
 * toast (`TOAST_LIMIT` in components/ui/use-toast), so a second toast raised in the same handler replaces the first and
 * the sentence is gone before anyone could read it.
 */
const CALENDAR_NOT_MARKED = "The compliance calendar was not marked filed.";

function calendarSentence(note: string | null): string | undefined {
  return note ? `${CALENDAR_NOT_MARKED} ${note}` : undefined;
}

// ─── Add Filing Modal ────────────────────────────────────────────────────────

/** The period list's last option: the CA types a year the calendar does not hold open. */
const ANOTHER_YEAR = "__another__";

function AddFilingModal({ clients, onClose, onAdded }: {
  clients: Client[];
  onClose: () => void;
  onAdded: (f: MCAFiling) => void;
}) {
  const { toast } = useToast();
  // ADD_FORM_TYPES below are all Companies Act 2013 forms (AOC-4, MGT-7/7A, ADT-1,
  // CHG-1), so the picker only offers clients
  // actually incorporated under that Act — an LLP or a proprietorship has no
  // AOC-4/MGT-7 obligation to record here (see lib/entityObligations.ts).
  const companyClients = useMemo(() => clients.filter(c => isCompaniesActCompany(c.entity_type)), [clients]);
  const [clientId, setClientId] = useState("");
  const [cin, setCin] = useState("");
  const [formType, setFormType] = useState("AOC-4");
  // WHICH COMPANY AND WHICH YEAR (POST-A-291). The CIN was typed, so a CIN that is none of the client's companies placed nobody; and the
  // period defaulted to the CURRENT financial year from the browser's clock, while an AOC-4 or MGT-7 filed in season is for the year that has
  // just ended, so the commonest first click filed it under a year the calendar does not hold open. Both now come from the server: the
  // client's active companies (the CIN is the chosen company's own) and the years the calendar holds this form's obligation open in.
  // When the answer cannot be read the CIN is typed: the server judges its shape when the filing is created, and matches it to the client's
  // companies when the filing is marked filed. With several companies the server refuses a filing that names none, in its own words.
  const { state: choices, retry: readChoicesAgain } = useFilingChoices(clientId, formType, (c, f) => api.mca.filingChoices(c, f),
    "Type the CIN and the year; the CIN typed is matched to the client's companies when the filing is marked filed. Try again to choose "
    + "them instead.");
  const [companyId, setCompanyId] = useState("");
  const [year, setYear] = useState("");
  // The CA chose "Another year", or no year was offered: the period is typed, with nothing filled in for them.
  const [periodTyped, setPeriodTyped] = useState(false);
  const [period, setPeriod] = useState("");
  const offeredYears = choices.kind === "read" ? choices.choices.periods ?? [] : [];
  const company = choices.kind === "read" ? chosenCompany(choices.choices, companyId) : null;
  const companiesOffered = choices.kind === "read" ? choices.choices.companies : [];
  // The CIN is typed, as it always was, only where no company's own CIN can stand in: a company chosen whose CIN is not on record, a client
  // with no company on record, or companies that could not be read (or no client chosen yet). Never while the client's companies are being
  // read, and never with several offered and none chosen yet, where the CIN is the chosen company's.
  const cinTyped = choices.kind === "read"
    ? (company ? !company.cin : companiesOffered.length === 0)
    : choices.kind !== "loading";
  useEffect(() => {
    // A new answer is a new client or form (or a second read): a company chosen stays chosen while it is still offered (the companies do not
    // depend on the form), and the year is the new answer's (the only open one, or nothing).
    if (choices.kind !== "read") return;
    const offered = choices.choices.companies;
    setCompanyId((id) => (offered.some((c) => c.id === id) ? id : ""));
    setPeriodTyped(false);
    setYear(preselectedYear(choices.choices));
  }, [choices]);
  // A CIN typed for one client is not another's: a new client starts with an empty box.
  useEffect(() => { setCin(""); }, [clientId]);
  const [dueDate, setDueDate] = useState("");
  const [srn, setSrn] = useState("");
  // The date the CA filed it on MCA21, which the software must not supply (it used to write today's).
  const [filedOn, setFiledOn] = useState("");
  const [status, setStatus] = useState<FilingStatus>("Pending");
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const dates = useDateProblems();
  // The due date is always on the form (the filed-on box only for a Filed filing), so it is judged apart: text that is not a date reads as
  // blank and "Due Date is required" would be said about a box that has a date typed in it (frontend_ux-19).
  const dueDates = useDateProblems();

  async function handleSubmit() {
    if (dueDates.first) { dueDates.refuseWith(setErr); return; }
    if (choices.kind === "read" && choices.choices.company_required && !company) {
      setErr("Choose the company this filing is for. The calendar's obligation closes only when each of this client's companies has filed.");
      return;
    }
    const cinValue = (company?.cin ?? cin).trim().toUpperCase();
    if (!clientId || !cinValue || !dueDate) { setErr("Client, CIN and Due Date are required."); return; }
    const fromList = offeredYears.length > 0 && !periodTyped;
    if (fromList && !year) { setErr("Choose the year this filing is for, or Another year to type it."); return; }
    // A form that stands for an obligation needs a year, or the filing can never close it (the server refuses the same on its own door).
    // Asked here only where the server said so, so the sentence comes before the request.
    if (!fromList && !period.trim() && choices.kind === "read" && choices.choices.has_obligation) {
      setErr(`Period: type the financial year this ${formType} is for, for example FY 2025-26. Without a year it can never close its obligation on the compliance calendar.`);
      return;
    }
    // The date box is on the form only for a filed filing, so an unreadable one matters only then.
    if (status === "Filed" && dates.first) { dates.refuseWith(setErr); return; }
    if (status === "Filed" && (!srn.trim() || !filedOn)) {
      setErr("A filing marked Filed needs its SRN and the date it was filed on MCA21."); return;
    }
    setSaving(true); setErr(null);
    try {
      const selectedClient = companyClients.find(c => c.id === clientId);
      // CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to MCA portal. Created through the API (POST-A-442), as the client tab's are: the route asks
      // `mca:write` and the client, checks the company is the client's, stores the category the client's tabs list by and writes the audit
      // event. A row is CREATED not started (or overdue) and never filed: recording it as filed goes through the status route below, which
      // asks for Manager and above and the CA's confirmation (POST-A-225).
      const res = await api.mca.createFiling({
        client_id: clientId,
        // The company chosen from the client's own (POST-A-291), which is how the calendar's closer places a filing among several.
        company_id: company?.id ?? null,
        // Read by the server only where no company named holds a CIN of its own.
        cin: company?.cin ? null : cinValue,
        form_type: formType,
        period: fromList ? `FY ${year}` : (period.trim() || null),
        financial_year: fromList ? year : null,
        due_date: dueDate,
        status: status === "Overdue" ? "overdue" : "not_started",
        description: notes.trim() || null,
      });
      if (!res.success || !res.data) throw new Error(res.error ?? "The filing was not saved.");
      const filing = { ...(res.data as unknown as MCAFiling) };
      // The list shows the name the row carries; the server writes it, and the client chosen here is the fallback.
      filing.client_name = filing.client_name || selectedClient?.client_name || "";
      filing.status = computeStatus(filing);
      let calendar: string | undefined;
      if (status === "Filed") {
        // CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: this records a filing the CA made on MCA21.
        // The door answers a refusal with an error status (422 for a date it refuses, 403 for a caller who may not approve MCA filings, POST-A-033), which the
        // API client RAISES. Either way the row exists and is pending: it is added as it is and the sentence is said, and the dialog does not stay open over a
        // row that now exists (the next Save would insert it again).
        let declined: string | null = null;
        try {
          const res = await api.mca.setFilingStatus(filing.id, {
            status: "filed", ca_approved: true, srn: srn.trim(), filing_date: filedOn,
          });
          if (res.success) {
            filing.status = "Filed";
            filing.filed_date = filedOn;
            filing.srn = srn.trim();
            calendar = calendarSentence(obligationNote(res.data));
          } else {
            declined = res.error ?? "The server declined it.";
          }
        } catch (e) {
          declined = e instanceof Error ? e.message : "The server declined it.";
        }
        if (declined) {
          // The row exists and is pending: say so, with the server's sentence, rather than showing Filed.
          onAdded(filing);
          toast({ title: "Filing added, but not marked filed", description: declined });
          onClose();
          return;
        }
      }
      onAdded(filing);
      toast({ title: "MCA filing added", description: calendar });
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title="Add MCA Filing" maxWidthClass="max-w-md" onClose={() => { if (!saving) onClose(); }}>
        {err && <Callout tone="problem">{err}</Callout>}
        <div className="space-y-3">
          <div>
            <label className="text-xs font-medium text-ps-body block mb-1">Client</label>
            <div className="w-full">
              <ClientLookup
                clients={companyClients}
                value={clientId}
                onChange={setClientId}
                ariaLabel="Client"
                placeholder="Select client…"
              />
            </div>
          </div>
          {companiesOffered.length > 1 && (
            <div>
              <label htmlFor="mca-add-company" className="text-xs font-medium text-ps-body block mb-1">Company</label>
              <select id="mca-add-company" aria-label="Company" className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand" value={companyId} onChange={e => setCompanyId(e.target.value)}>
                <option value="">Choose the company</option>
                {companiesOffered.map(c => <option key={c.id} value={c.id}>{c.company_name}{c.cin ? ` · ${c.cin}` : ""}</option>)}
              </select>
            </div>
          )}
          {company?.cin && (
            <p className="text-xs text-ps-label" data-testid="mca-add-company-cin">
              CIN <span className="font-mono">{company.cin}</span> · {company.company_name}
            </p>
          )}
          {cinTyped && (
            <div>
              <label className="text-xs font-medium text-ps-body block mb-1">CIN / LLPIN</label>
              <input aria-label="CIN / LLPIN" className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-brand" placeholder="U17200MH2010PTC205678" value={cin} onChange={e => setCin(e.target.value.toUpperCase())} />
              {choices.kind === "read" && companiesOffered.length === 0 && (
                <p className="text-3xs text-ps-label mt-1">No active company of this client is in the Company Master, so type its CIN.</p>
              )}
              {company && !company.cin && (
                <p className="text-3xs text-ps-label mt-1">The Company Master holds no CIN for {company.company_name}, so type it.</p>
              )}
            </div>
          )}
          <div>
            <label className="text-xs font-medium text-ps-body block mb-1">Form Type</label>
            <select aria-label="Form Type" className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand" value={formType} onChange={e => setFormType(e.target.value)}>
              {ADD_FORM_TYPES.map(f => <option key={f.value} value={f.value}>{f.label}</option>)}
            </select>
            <p className="text-3xs text-ps-label mt-1">INC-20A, DIR-3 KYC and MSME-1 are not recorded here.</p>
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className="text-xs font-medium text-ps-body block mb-1">Period</label>
              {offeredYears.length > 0 && !periodTyped ? (
                <select aria-label="Period" className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand" value={year}
                  onChange={e => {
                    if (e.target.value === ANOTHER_YEAR) { setPeriodTyped(true); setYear(""); return; }
                    setYear(e.target.value);
                  }}>
                  <option value="">Choose the year</option>
                  {offeredYears.map(y => (
                    <option key={y.financial_year} value={y.financial_year}>
                      FY {y.financial_year}{y.due_date ? ` · due ${formatDate(y.due_date)}` : ""}
                    </option>
                  ))}
                  <option value={ANOTHER_YEAR}>Another year…</option>
                </select>
              ) : (
                <input aria-label="Period" className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand" value={period} onChange={e => setPeriod(e.target.value)} placeholder="FY 2025-26" />
              )}
            </div>
            <div>
              <label htmlFor="mca-due-date" className="text-xs font-medium text-ps-body block mb-1">Due Date</label>
              <DateInput id="mca-due-date" className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand" value={dueDate} onChange={setDueDate} onStateChange={dueDates.watch("dueDate", "Due date")} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className="text-xs font-medium text-ps-body block mb-1">Status</label>
              <select aria-label="Status" className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand" value={status} onChange={e => {
                const next = e.target.value as FilingStatus;
                setStatus(next);
                // The filed-on box and the sentences about it go when the filing is not Filed, and so does the date: shown again it came back holding a date after today with no sentence.
                setErr(null);
                if (next !== "Filed") setFiledOn("");
              }}>
                <option value="Pending">Pending</option>
                <option value="Filed">Filed</option>
                <option value="Overdue">Overdue</option>
              </select>
            </div>
            <div>
              <label className="text-xs font-medium text-ps-body block mb-1">SRN (if filed)</label>
              <input aria-label="SRN (if filed)" className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-brand" value={srn} onChange={e => setSrn(e.target.value)} placeholder="SRN12345678" disabled={status !== "Filed"} />
            </div>
          </div>
          {status === "Filed" && (
            <div>
              <label htmlFor="mca-filed-on" className="text-xs font-medium text-ps-body block mb-1">Filed on MCA21 on</label>
              <DateInput
                id="mca-filed-on"
                value={filedOn}
                notAfter={todayIstISO()}
                onChange={setFiledOn}
                onStateChange={dates.watch("filedOn", "Filed on MCA21 on", { afterMax: true })}
                className="w-full"
              />
            </div>
          )}
          {choices.kind === "unreadable" && (
            <p className="text-xs text-ps-label">
              {choices.sentence}{" "}
              <button type="button" onClick={readChoicesAgain} className="underline">Try again</button>
            </p>
          )}
          {choices.kind === "read" && offeredYears.length === 0 && choices.choices.periods_note && (
            <p className="text-xs text-ps-label">{choices.choices.periods_note}</p>
          )}
          <div>
            <label className="text-xs font-medium text-ps-body block mb-1">Notes</label>
            <input aria-label="Notes" className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand" value={notes} onChange={e => setNotes(e.target.value)} placeholder="Optional" />
          </div>
        </div>
        {/* Pinned to the foot of the card while it scrolls, so Add Filing is in view on a short window (POST-A-395). */}
        <div className="sticky -bottom-6 -mx-6 px-4 sm:px-6 py-3 bg-white border-t border-ps-border flex gap-2">
          <button onClick={onClose} disabled={saving} className="flex-1 border border-ps-border text-ps-label text-sm py-2 rounded-lg disabled:opacity-50">Cancel</button>
          <Button variant="plain" size="none" onClick={handleSubmit} disabled={saving || choices.kind === "loading"} className="flex-1 bg-gold text-brand-dark text-sm py-2 rounded-lg hover:bg-gold-hover disabled:opacity-50">
            {saving ? "Saving…" : "Add Filing"}
          </Button>
        </div>
        <p className="text-3xs text-state-attention bg-state-attention-surface rounded px-2 py-1.5">
          {/* CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT */}
          All filings must be submitted manually on MCA21 portal (mca.gov.in) after CA review.
        </p>
    </Modal>
  );
}

// ─── Batch Mark Filed Modal (bulk ROC filings) ─────────────────────────────────

interface BatchFiledResult {
  id: string;
  filed_date: string;
  srn: string;
}

function BatchMarkFiledModal({ filings, firmId, tableError, onClose, onFiled }: {
  filings: MCAFiling[];
  firmId: string;
  tableError: boolean;
  onClose: () => void;
  onFiled: (updates: BatchFiledResult[]) => void;
}) {
  const { toast } = useToast();
  // Already-filed rows never appear here — only pending/overdue rows can be
  // batch-marked filed. Snapshotted once on open; rows are removed from this
  // local list as they succeed (see handleSubmit), so a partial failure only
  // re-shows the rows that still need attention.
  const [rows, setRows] = useState<MCAFiling[]>(() => filings.filter(f => f.status !== "Filed" && f.status !== "Not applicable"));
  // Starts EMPTY (PRE-A-015): the date a form was filed on MCA21 is the CA's statement, and a date offered from the clock was the wrong date for
  // whoever pressed Confirm without reading it. A day after today is refused.
  const [filedDate, setFiledDate] = useState("");
  const [srns, setSrns] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [failures, setFailures] = useState<{ label: string; error: string }[]>([]);
  // The one date applies to every row. Confirm is held while the box holds text that is not a date, and the box says why in its own sentence
  // when it loses focus; the sentence is not routed through `failures`, which is the server's list of rows it refused (frontend_ux-19).
  const dates = useDateProblems();

  const allFilled = rows.length > 0 && rows.every(f => (srns[f.id] ?? "").trim().length > 0);

  async function handleSubmit() {
    if (dates.first || !allFilled || !filedDate || saving) return;
    setSaving(true);
    setFailures([]);
    try {
      const results = await Promise.all(rows.map(async (f) => {
        const srn = (srns[f.id] ?? "").trim();
        try {
          if (!tableError && firmId) {
            // CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Through the API (POST-A-225): the route asks for Manager
            // and above and the CA's confirmation, and answers a refusal with an error status, which the API client throws.
            const res = await api.mca.setFilingStatus(f.id, {
              status: "filed", ca_approved: true, srn, filing_date: filedDate,
            });
            if (!res.success) throw new Error(res.error ?? "Failed to update");
            return { ok: true as const, id: f.id, srn, label: `${f.client_name} · ${f.form_type}`, note: obligationNote(res.data) };
          }
          return { ok: true as const, id: f.id, srn, label: `${f.client_name} · ${f.form_type}`, note: null };
        } catch (e) {
          return {
            ok: false as const,
            id: f.id,
            label: `${f.client_name} · ${f.form_type}`,
            error: e instanceof Error ? e.message : "Failed to update",
          };
        }
      }));

      const succeeded = results.filter((r): r is { ok: true; id: string; srn: string; label: string; note: string | null } => r.ok);
      const failed = results.filter((r): r is { ok: false; id: string; label: string; error: string } => !r.ok);

      if (succeeded.length > 0) {
        onFiled(succeeded.map(r => ({ id: r.id, filed_date: filedDate, srn: r.srn })));
      }
      // Each sentence behind the filing it is about: five clients can leave the calendar open for the same reason.
      const calendar = calendarSentence(
        succeeded.filter(r => r.note).map(r => `${r.label}: ${r.note}`).join(" ") || null);

      if (failed.length > 0) {
        // Keep the modal open, showing only the rows that still need
        // attention — mirrors the single-row flow's hard SRN requirement,
        // just applied per-row instead of silently dropping failures.
        const failedIds = new Set(failed.map(f => f.id));
        setRows(prev => prev.filter(f => failedIds.has(f.id)));
        setFailures(failed.map(f => ({ label: f.label, error: f.error })));
        // The modal stays open, so nothing follows this toast to replace it.
        if (calendar) toast({ title: "Recorded as filed", description: calendar });
      } else {
        toast({ title: `Marked ${succeeded.length} filing${succeeded.length === 1 ? "" : "s"} as filed`, description: calendar });
        onClose();
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    // The shared dialog (POST-A-130). Its close (Escape, a click beside it, its ×) is held while the filings are out.
    <Modal title="Mark ROC Filings as Filed" maxWidthClass="max-w-lg" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <button
          onClick={onClose}
          disabled={saving}
          className="px-4 py-2 text-sm font-medium text-ps-body bg-ps-muted rounded-lg hover:bg-ps-bg transition-colors disabled:opacity-50"
        >
          Cancel
        </button>
        {rows.length > 0 && (
          <Button variant="plain" size="none"
            onClick={handleSubmit}
            disabled={!allFilled || !filedDate || !!dates.first || saving}
            className="px-4 py-2 text-sm font-medium text-white bg-state-ready rounded-lg hover:bg-state-ready/90 disabled:opacity-50 transition-colors"
          >
            {saving ? "Saving…" : `Confirm ${rows.length} Filing${rows.length === 1 ? "" : "s"}`}
          </Button>
        )}
      </>}>
        <div className="space-y-4">
          <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3">
            <p className="text-xs font-semibold text-state-attention uppercase tracking-wide">CA Confirmation Required</p>
            <p className="text-xs text-state-attention mt-1">
              This records already-filed ROC forms. {PRODUCT_NAME} does NOT auto-submit to the MCA21 portal.
              Verify each SRN before saving.
            </p>
          </div>

          {rows.length === 0 ? (
            <p className="text-sm text-ps-label">All selected filings are already marked as filed.</p>
          ) : (
            <>
              <div>
                <label htmlFor="mca-batch-filed-date" className="block text-xs font-medium text-ps-body mb-1.5">
                  Date of Filing <span className="text-state-problem">*</span>
                </label>
                <DateInput
                  id="mca-batch-filed-date"
                  value={filedDate}
                  notAfter={todayIstISO()}
                  onChange={setFiledDate}
                  onStateChange={dates.watch("filedDate", "Date of filing", { afterMax: true })}
                  className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand"
                />
                <p className="text-3xs text-ps-hint mt-1">Applied to all filings below.</p>
              </div>

              <div className="space-y-3">
                {rows.map((f) => (
                  <div key={f.id} className="border border-ps-border rounded-lg px-4 py-3 space-y-2">
                    <div className="text-sm text-ps-body">
                      <p className="font-medium">{f.client_name}</p>
                      <p className="text-xs text-ps-hint mt-0.5 font-mono">
                        {f.company_cin} · {f.form_type} · Due {formatDate(f.due_date)}
                      </p>
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-ps-body mb-1">
                        SRN (Service Request Number) <span className="text-state-problem">*</span>
                      </label>
                      <input aria-label={`SRN (Service Request Number) — ${f.company_cin}, ${f.form_type}`}
                        type="text"
                        placeholder="SRN12345678"
                        value={srns[f.id] ?? ""}
                        onChange={(e) => setSrns((p) => ({ ...p, [f.id]: e.target.value }))}
                        className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm font-mono text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand"
                      />
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}

          {failures.length > 0 && (
            <div className="text-xs text-state-problem bg-state-problem-surface rounded-lg px-3 py-2 space-y-1">
              <p className="font-medium">{failures.length} filing{failures.length === 1 ? "" : "s"} failed to update:</p>
              <ul className="list-disc list-inside space-y-0.5">
                {failures.map((f, i) => <li key={i}>{f.label}: {f.error}</li>)}
              </ul>
            </div>
          )}
        </div>
    </Modal>
  );
}

// ─── Main Page ───────────────────────────────────────────────────────────────

/** The annual forms the server's walk-through covers (services/filing_demo/mca.py); another form has no walk-through, so no control is drawn for it. */
const DEMO_MCA_FORMS = ["AOC-4", "MGT-7", "MGT-7A", "ADT-1"];

export default function MCAPage() {
  const { toast } = useToast();
  // Mark Filed (one row or a selection) asks `mca` `approve` (a Manager or a Partner) and was offered to every member,
  // who was refused (POST-A-455).
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayApprove = canDo("mca", "approve");
  const [activeTab, setActiveTab] = useState(0);
  // The filing walk-through (a SIMULATION that transmits and files nothing). Offered only where the SERVER says the flow exists, and only on an
  // annual form not yet filed: a control the server would refuse is a dead control (POST-A-003).
  const [demoFlows, setDemoFlows] = useState<string[]>([]);
  const [demo, setDemo] = useState<{ clientId: string; filingId: string } | null>(null);
  useEffect(() => {
    let cancelled = false;
    fetchFilingDemoCapabilities().then((c) => { if (!cancelled) setDemoFlows(c.enabled ? c.flows : []); });
    return () => { cancelled = true; };
  }, []);
  const [firmId, setFirmId] = useState("");
  const [filings, setFilings] = useState<MCAFiling[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [companies, setCompanies] = useState<CompanyClient[]>([]);
  const [directors, setDirectors] = useState<Director[]>([]);
  const [loading, setLoading] = useState(true);
  const [tableError, setTableError] = useState(false);
  // The real Postgres/RLS error message when a fetch fails, distinct from
  // tableError's narrower "the mca_filings table itself is missing" case —
  // without this, a failed mca_companies/mca_directors query silently
  // emptied the Companies/Directors tabs (and the KYC-due-soon alert count)
  // with no indication anything went wrong.
  const [loadErrorMessage, setLoadErrorMessage] = useState<string | null>(null);
  const [showModal, setShowModal] = useState(false);
  // Add Filing posts to POST /api/mca-workspace/filings, which asks `mca` `write` (POST-A-442): offered to anyone else, the form is filled in
  // and then refused. The empty state's own Add Filing already asks the same pair.
  const mayAddFiling = usePermissions().can("mca", "write");
  const [filedModal, setFiledModal] = useState<{ filing: MCAFiling } | null>(null);
  const [filedForm, setFiledForm] = useState({ srn: "", filed_date: "" });
  // Text that is not a date is said in the date's own sentence and not as "Filing date is required" (frontend_ux-19).
  const filedDates = useDateProblems();
  const [filedLoading, setFiledLoading] = useState(false);
  const [filedError, setFiledError] = useState<string | null>(null);
  const [batchFiledModal, setBatchFiledModal] = useState<MCAFiling[] | null>(null);

  useEffect(() => {
    async function load() {
      try {
        let fid = "";
        try {
          fid = await getFirmId();
        } catch (e) {
          setLoadErrorMessage(e instanceof Error ? e.message : "Couldn't resolve your firm.");
        }
        setFirmId(fid);
        // The clients' names, kept for the filings below: a filing made on a client's own MCA tab before POST-A-442 carries no name.
        let names = new Map<string, string>();
        try {
          const list = await getClients();
          setClients(list);
          names = new Map(list.map(c => [c.id, c.client_name]));
        } catch (e) {
          setClients([]);
          setLoadErrorMessage(prev => prev ?? (e instanceof Error ? e.message : "Couldn't load clients."));
        }
        if (!fid) return;
        const sb = getSupabaseClient();
        const { data, error } = await selectAll(() => sb.from("mca_filings").select("*").eq("firm_id", fid).order("due_date").order("id"));
        if (error) {
          setTableError(true);
          setLoadErrorMessage(prev => prev ?? error.message);
        } else {
          const rows = ((data ?? []) as MCAFiling[]).map(r => ({
            ...r, client_name: r.client_name || (r.client_id ? names.get(r.client_id) : undefined) || "", status: computeStatus(r),
          }));
          setFilings(rows);   // real data only; empty firm shows the empty state
        }
        // Companies + directors from the firm's real data (migration 038). Empty
        // arrays when none exist — never fall back to fictional seed records.
        const { data: coData, error: coErr } = await selectAll(() => sb.from("mca_companies").select("*").eq("firm_id", fid).order("company_name").order("id"));
        if (coErr) {
          setTableError(true);
          setLoadErrorMessage(prev => prev ?? coErr.message);
        }
        setCompanies((coData ?? []).map((c: Record<string, unknown>) => ({
          id: c.id as string,
          client_name: (c.company_name ?? "") as string,
          cin: (c.cin ?? "") as string,
          incorp_date: (c.incorp_date ?? "") as string,
          auth_capital_paise: (c.authorized_capital_paise ?? 0) as number,
          paidup_capital_paise: (c.paid_up_capital_paise ?? 0) as number,
          regd_office: (c.registered_office ?? "") as string,
        })));
        const { data: dirData, error: dirErr } = await selectAll(() => sb.from("mca_directors").select("*").eq("firm_id", fid).order("director_name").order("id"));
        if (dirErr) {
          setTableError(true);
          // KYC-due-soon relies on this list — a silently-empty Directors
          // tab was a compliance-critical false negative, not just display.
          setLoadErrorMessage(prev => prev ?? dirErr.message);
        }
        setDirectors((dirData ?? []).map((d: Record<string, unknown>) => ({
          id: d.id as string,
          name: d.director_name as string,
          din: d.din as string,
          pan: (d.pan ?? "") as string,
          designation: (d.designation ?? "Director") as string,
          appointment_date: (d.date_of_appointment ?? "") as string,
          kyc_due_date: (d.kyc_due_date ?? "") as string,
        })));
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  function openMarkFiledModal(f: MCAFiling) {
    setFiledModal({ filing: f });
    setFiledForm({ srn: "", filed_date: "" });
    setFiledError(null);
  }

  function openBatchModal(selected: MCAFiling[]) {
    setBatchFiledModal(selected);
  }

  async function handleMarkFiled() {
    if (!filedModal) return;
    if (filedDates.first) { filedDates.refuseWith(setFiledError); return; }
    if (!filedForm.srn.trim()) {
      setFiledError("SRN is required");
      return;
    }
    if (!filedForm.filed_date) {
      setFiledError("Filing date is required");
      return;
    }
    const id = filedModal.filing.id;
    setFiledLoading(true);
    setFiledError(null);
    try {
      if (!tableError && firmId) {
        // CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Through the API: see the bulk path (POST-A-225).
        const res = await api.mca.setFilingStatus(id, {
          status: "filed", ca_approved: true, srn: filedForm.srn.trim(), filing_date: filedForm.filed_date,
        });
        if (!res.success) throw new Error(res.error ?? "Failed to update status");
        const calendar = calendarSentence(obligationNote(res.data));
        if (calendar) toast({ title: "Recorded as filed", description: calendar });
      }
      setFilings(prev => prev.map(f => f.id === id
        ? { ...f, status: "Filed" as FilingStatus, filed_date: filedForm.filed_date, srn: filedForm.srn.trim() }
        : f));
      setFiledModal(null);
    } catch (err) {
      setFiledError(err instanceof Error ? err.message : "Failed to update status");
    } finally {
      setFiledLoading(false);
    }
  }

  const totalCompanies = companies.length;
  // "This month" against a module-load today rolled over a month late on a tab
  // left open. Both sides are now the YYYY-MM prefix of a local calendar date,
  // which needs no Date at all.
  const thisMonthPrefix = todayIstISO().slice(0, 7);
  const dueThisMonth = filings.filter(f => String(f.due_date).slice(0, 7) === thisMonthPrefix && f.status !== "Filed" && f.status !== "Not applicable").length;
  const overdueCount = filings.filter(f => f.status === "Overdue").length;
  const kycDueSoon = directors.filter(d => {
    const diff = daysUntilKyc(d.kyc_due_date);
    return diff !== null && diff >= 0 && diff <= 30;
  }).length;

  // ── Companies tab DataTable — money in integer paise (aligned right) ────────
  const companyColumns: Column<CompanyClient>[] = useMemo(() => [
    {
      key: "client_name", header: "Company Name", accessor: (c) => c.client_name,
      searchable: true, sortable: true, sticky: true, hideable: false,
      render: (c) => (
        <div className="flex items-center gap-2">
          <div className="w-7 h-7 rounded-md bg-brand-surface flex items-center justify-center shrink-0"><Building2 className="w-3.5 h-3.5 text-brand" /></div>
          <span className="text-sm font-medium text-ps-ink">{c.client_name}</span>
        </div>
      ),
    },
    {
      key: "cin", header: "CIN", accessor: (c) => c.cin, searchable: true, sortable: true,
      render: (c) => <span className="font-mono text-xs text-ps-label">{c.cin}</span>,
    },
    {
      key: "incorp_date", header: "Incorp. Date", accessor: (c) => c.incorp_date, sortable: true,
      render: (c) => <span className="text-xs text-ps-label">{c.incorp_date ? formatDate(c.incorp_date) : "—"}</span>,
    },
    {
      key: "auth_capital_paise", header: "Auth. Capital", accessor: (c) => c.auth_capital_paise,
      sortable: true, align: "right", exportValue: (c) => c.auth_capital_paise / 100,
      render: (c) => <span className="text-ps-ink">{formatCroreLakh(c.auth_capital_paise)}</span>,
    },
    {
      key: "paidup_capital_paise", header: "Paid-up Capital", accessor: (c) => c.paidup_capital_paise,
      sortable: true, align: "right", exportValue: (c) => c.paidup_capital_paise / 100,
      render: (c) => <span className="text-ps-ink">{formatCroreLakh(c.paidup_capital_paise)}</span>,
    },
    {
      key: "regd_office", header: "Regd. Office", accessor: (c) => c.regd_office,
      render: (c) => <span className="text-xs text-ps-label">{c.regd_office}</span>,
    },
  ], []);

  // ── Filings tab DataTable ──────────────────────────────────────────────────
  const filingColumns: Column<MCAFiling>[] = useMemo(() => [
    {
      key: "client_name", header: "Company Name", accessor: (f) => f.client_name,
      searchable: true, sortable: true, sticky: true, hideable: false,
      render: (f) => <span className="font-medium text-ps-ink">{f.client_name}</span>,
    },
    {
      key: "company_cin", header: "CIN", accessor: (f) => f.company_cin ?? "", searchable: true,
      render: (f) => <span className="font-mono text-xs text-ps-label">{f.company_cin}</span>,
    },
    {
      key: "form_type", header: "Form Type", accessor: (f) => f.form_type, searchable: true, sortable: true,
      render: (f) => (
        <span className="inline-flex items-center gap-1 text-xs font-medium text-ps-body bg-ps-muted px-2 py-0.5 rounded">
          <FileText className="w-3 h-3" />{f.form_type}
        </span>
      ),
    },
    {
      key: "period", header: "Period", accessor: (f) => f.period,
      render: (f) => <span className="text-xs text-ps-label">{f.period}</span>,
    },
    {
      key: "due_date", header: "Due Date", accessor: (f) => f.due_date, sortable: true,
      render: (f) => <span className="text-xs text-ps-label">{formatDate(f.due_date)}</span>,
    },
    {
      key: "filed_date", header: "Filed Date", accessor: (f) => f.filed_date ?? "", sortable: true,
      render: (f) => <span className="text-xs text-ps-label">{f.filed_date ? formatDate(f.filed_date) : "—"}</span>,
    },
    {
      key: "srn", header: "SRN", accessor: (f) => f.srn ?? "",
      render: (f) => <span className="font-mono text-xs text-ps-label">{f.srn || "—"}</span>,
    },
    {
      key: "status", header: "Status", accessor: (f) => f.status, sortable: true,
      render: (f) => (
        <span className={`inline-flex items-center gap-1 text-xs font-medium px-2 py-0.5 rounded-full ${STATUS_STYLE[f.status]}`}>
          {f.status === "Filed" && <CheckCircle className="w-3 h-3" />}
          {f.status === "Overdue" && <AlertTriangle className="w-3 h-3" />}
          {f.status === "Pending" && <Clock className="w-3 h-3" />}
          {f.status}
        </span>
      ),
    },
  ], []);

  const filingFilters: FilterDef<MCAFiling>[] = useMemo(() => [
    {
      key: "form_type", label: "Form Type", type: "select", accessor: (f) => f.form_type,
      options: FORM_TYPES.map((f) => ({ value: f.value, label: f.value })),
    },
  ], []);

  // Bulk "Mark Filed" only opens the batch reference-entry modal — it never
  // writes to Supabase itself (returns false so DataTable keeps the
  // selection visible while the modal is open; the modal does the real work).
  const filingBulkActions: BulkAction<MCAFiling>[] = useMemo(() => (mayApprove ? [
    {
      id: "mark-filed",
      label: "Mark Filed",
      run: (selected: MCAFiling[]) => { openBatchModal(selected); return false; },
    },
  ] : []), [mayApprove]);

  // ── Directors tab DataTable — KYC-overdue emphasis in the status cell ───────
  const directorColumns: Column<Director>[] = useMemo(() => [
    {
      key: "name", header: "Name", accessor: (d) => d.name,
      searchable: true, sortable: true, sticky: true, hideable: false,
      render: (d) => <span className="font-medium text-ps-ink">{d.name}</span>,
    },
    {
      key: "din", header: "DIN", accessor: (d) => d.din, searchable: true, sortable: true,
      render: (d) => <span className="font-mono text-xs text-ps-label">{d.din}</span>,
    },
    {
      key: "pan", header: "PAN", accessor: (d) => d.pan,
      render: (d) => <span className="font-mono text-xs text-ps-label">{d.pan}</span>,
    },
    {
      key: "designation", header: "Designation", accessor: (d) => d.designation,
      render: (d) => <span className="text-xs text-ps-label">{d.designation}</span>,
    },
    {
      key: "appointment_date", header: "Appointment Date", accessor: (d) => d.appointment_date, sortable: true,
      render: (d) => <span className="text-xs text-ps-label">{d.appointment_date ? formatDate(d.appointment_date) : "—"}</span>,
    },
    {
      key: "kyc_due_date", header: "KYC Due Date", accessor: (d) => d.kyc_due_date, sortable: true,
      render: (d) => <span className="text-xs text-ps-label">{d.kyc_due_date ? formatDate(d.kyc_due_date) : "—"}</span>,
    },
    {
      key: "kyc_status", header: "KYC Status", accessor: (d) => {
        // Sort/export by days-to-KYC so overdue (most negative) surfaces first; a director with no date recorded sorts last.
        return daysUntilKyc(d.kyc_due_date) ?? Number.MAX_SAFE_INTEGER;
      }, sortable: true,
      exportValue: (d) => {
        const days = daysUntilKyc(d.kyc_due_date);
        if (days === null) return "No KYC date recorded";
        return days < 0 ? "Overdue" : days <= 30 ? `Due in ${days}d` : "Valid";
      },
      render: (d) => {
        const daysToKyc = daysUntilKyc(d.kyc_due_date);
        if (daysToKyc === null) return <span className="text-xs text-ps-label">Date not recorded</span>;
        const kycStyle = daysToKyc < 0 ? "bg-state-problem-surface text-state-problem" : daysToKyc <= 30 ? "bg-state-attention-surface text-state-attention" : "bg-state-ready-surface text-state-ready";
        const kycLabel = daysToKyc < 0 ? "Overdue" : daysToKyc <= 30 ? `Due in ${daysToKyc}d` : "Valid";
        return <span className={`inline-flex text-xs font-medium px-2 py-0.5 rounded-full ${kycStyle}`}>{kycLabel}</span>;
      },
    },
  ], []);

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-6">
      {demo && (
        <FilingDemoWizard flow="mca" clientId={demo.clientId} refData={{ filing_id: demo.filingId }} onClose={() => setDemo(null)} />
      )}
      <PageHeader
        title="MCA / ROC Module"
        subtitle="Ministry of Corporate Affairs — Companies Act 2013 compliance tracker"
        actions={
          <>
            {activeTab === 1 && mayAddFiling && (
              <button onClick={() => setShowModal(true)} className="flex items-center gap-1.5 bg-gold text-brand-dark text-sm px-3 py-2 rounded-lg hover:bg-gold-hover">
                <Plus className="w-4 h-4" /> Add Filing
              </button>
            )}
          </>
        }
      />

      {tableError && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3 flex items-start gap-2">
          <AlertTriangle className="w-4 h-4 text-state-attention shrink-0 mt-0.5" />
          <p className="text-sm text-state-attention">
            {/* A CA's words, not the table's name (POST-A-644): what could not be read and what that means for the list. */}
            {loadErrorMessage ?? "The MCA filings could not be read just now"}
            {" — the list below may be incomplete. Try again in a moment."}
          </p>
        </div>
      )}

      {/* Summary Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {[
          { icon: <Building2 className="w-4 h-4 text-brand" />,    bg: "bg-brand-surface",   label: "Total Companies",       value: String(totalCompanies), sub: "Company clients" },
          { icon: <Clock className="w-4 h-4 text-state-attention" />,       bg: "bg-state-attention-surface",  label: "Filings Due This Month", value: loading ? "—" : String(dueThisMonth), sub: formatMonthYear(todayIstISO()) },
          { icon: <AlertTriangle className="w-4 h-4 text-state-problem" />, bg: "bg-state-problem-surface",    label: "Overdue Filings",       value: loading ? "—" : String(overdueCount), sub: "Past due date" },
          { icon: <Users className="w-4 h-4 text-state-attention" />,      bg: "bg-state-attention-surface", label: "Directors KYC Due",     value: String(kycDueSoon), sub: "Within 30 days" },
        ].map(c => (
          <div key={c.label} className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
            <div className="flex items-center gap-2 mb-3">
              <div className={`w-8 h-8 rounded-lg ${c.bg} flex items-center justify-center`}>{c.icon}</div>
              <span className="text-xs text-ps-label">{c.label}</span>
            </div>
            <p className="text-lg font-semibold text-ps-ink">{c.value}</p>
            <p className="text-xs text-ps-hint mt-0.5">{c.sub}</p>
          </div>
        ))}
      </div>

      {/* Tabs */}
      <div className="flex gap-1 border-b border-ps-border ps-tabs">
        {TABS.map((tab, i) => (
          <button key={tab} onClick={() => setActiveTab(i)}
            className={`px-3 py-2 text-sm font-medium border-b-2 transition-colors ${activeTab === i ? "border-brand text-brand" : "border-transparent text-ps-label hover:text-ps-body"}`}>
            {tab}
          </button>
        ))}
      </div>

      {/* Tab: Companies — shared DataTable (search, sort, pagination, export, prefs) */}
      {activeTab === 0 && (
        <div className="space-y-2">
          <div>
            <h2 className="text-sm font-semibold text-ps-ink">Company Clients</h2>
            <p className="text-xs text-ps-hint mt-0.5">Companies Act 2013 — incorporated entities</p>
          </div>
          <DataTable
            data={companies}
            columns={companyColumns}
            getRowId={(c) => c.id}
            loading={loading}
            searchPlaceholder="Search by company name or CIN…"
            initialSort={{ key: "client_name", dir: "asc" }}
            exportFilename="mca-companies"
            persistKey="mca.companies"
            emptyTitle="No company clients yet"
            emptyDescription="This firm-wide view has no client picker of its own — add a company from a client's Compliance → MCA workspace tab."
            emptyAction={
              <EmptyStateActions>
                <EmptyStateAction requires={["client", "write"]} label="Go to Clients" href="/clients" />
              </EmptyStateActions>
            }
          />
        </div>
      )}

      {/* Tab: Filings — shared DataTable (search, filter, sort, pagination, export, prefs) */}
      {activeTab === 1 && (
        <div className="space-y-2">
          <div>
            <h2 className="text-sm font-semibold text-ps-ink">ROC Filing Tracker</h2>
            <p className="text-xs text-ps-hint mt-0.5">Companies Act 2013 — ROC/MCA filing obligations</p>
          </div>
          <DataTable
            data={filings}
            columns={filingColumns}
            filters={filingFilters}
            bulkActions={filingBulkActions}
            getRowId={(f) => f.id}
            loading={loading}
            searchPlaceholder="Search by company or form type…"
            initialSort={{ key: "due_date", dir: "asc" }}
            exportFilename="mca-filings"
            persistKey="mca.filings"
            emptyTitle="No ROC filings yet"
            emptyDescription="Track each ROC or MCA obligation of a company client here, with its due date, and mark it filed once you have filed it on the portal."
            emptyAction={
              <EmptyStateActions>
                <EmptyStateAction requires={["mca", "write"]} icon={<Plus size={14} />} label="Add Filing"
                  onClick={() => setShowModal(true)} />
              </EmptyStateActions>
            }
            rowActions={(f) =>
              f.status === "Not applicable" ? (
                <span className="text-xs text-ps-hint">Not applicable</span>
              ) : f.status !== "Filed" ? (
                <span className="inline-flex items-center gap-3">
                  {mayApprove ? (
                    <button onClick={() => openMarkFiledModal(f)} className="text-xs text-link hover:text-link-hover font-medium">Mark Filed</button>
                  ) : permissionsRead ? (
                    <span className="text-xs text-ps-label">Recording the filing needs permission to approve MCA filings, so the button is not shown to you</span>
                  ) : null}
                  {demoFlows.includes("mca") && DEMO_MCA_FORMS.includes(f.form_type) && f.client_id && (
                    <button onClick={() => setDemo({ clientId: f.client_id, filingId: f.id })}
                      className="text-xs px-2 py-0.5 border border-state-attention-border rounded hover:bg-state-attention-hover text-state-attention font-medium">File (demo)</button>
                  )}
                </span>
              ) : (
                <span className="text-xs text-ps-hint">Done</span>
              )
            }
          />
          <p className="text-3xs text-ps-hint">
            {/* CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT */}
            All filings must be submitted manually on MCA21 portal. {PRODUCT_NAME} does not auto-submit.
          </p>
        </div>
      )}

      {/* Tab: Directors — shared DataTable (search, sort, pagination, export, prefs) */}
      {activeTab === 2 && (
        <div className="space-y-2">
          <div>
            <h2 className="text-sm font-semibold text-ps-ink">Director Master</h2>
            <p className="text-xs text-ps-hint mt-0.5">{DIR3_KYC_RULE} {DIR3_KYC_NO_DATE}</p>
          </div>
          <DataTable
            data={directors}
            columns={directorColumns}
            getRowId={(d) => d.id}
            loading={loading}
            searchPlaceholder="Search by name or DIN…"
            initialSort={{ key: "kyc_status", dir: "asc" }}
            exportFilename="mca-directors"
            persistKey="mca.directors"
            emptyTitle="No directors yet"
            emptyDescription="This firm-wide view has no client picker of its own — add a director from a client's Compliance → MCA workspace tab."
            emptyAction={
              <EmptyStateActions>
                <EmptyStateAction requires={["client", "write"]} label="Go to Clients" href="/clients" />
              </EmptyStateActions>
            }
          />
        </div>
      )}

      {/* Tab: Deadlines */}
      {activeTab === 3 && (
        <div className="space-y-4">
          <div className="bg-brand-surface border border-brand-light rounded-lg px-4 py-3 flex gap-2">
            <AlertCircle className="w-4 h-4 text-brand shrink-0 mt-0.5" />
            <div>
              <p className="text-sm font-medium text-ps-ink">MCA Deadlines for FY {_agmFinancialYear()}, with the AGM on {_fmtShort(_agm())}</p>
              <p className="text-xs text-ps-body mt-0.5">AGM is typically held by 30 Sep (6 months after FY end 31 Mar). Deadlines computed from AGM date.</p>
            </div>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {keyDeadlines().map(d => (
              <div key={d.label} className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
                <div className="flex items-center gap-2 mb-2">
                  <div className="w-8 h-8 rounded-lg bg-brand-surface flex items-center justify-center"><Calendar className="w-4 h-4 text-brand" /></div>
                  <span className="text-sm font-semibold text-ps-ink">{d.label}</span>
                </div>
                <p className="text-base font-bold text-brand">{d.date}</p>
                <p className="text-xs text-ps-hint mt-1">{d.note}</p>
                <p className={`text-xs font-medium mt-2 ${d.daysLeft < 30 ? "text-state-attention" : "text-ps-label"}`}>
                  {d.daysLeft > 0 ? `${d.daysLeft} days remaining` : "Past due"}
                </p>
              </div>
            ))}
          </div>
          <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
            <p className="text-sm font-semibold text-ps-ink">DIR-3 KYC has no date here</p>
            <p className="text-xs text-ps-body mt-1">{DIR3_KYC_RULE}</p>
            <p className="text-xs text-ps-body mt-1">{DIR3_KYC_NO_DATE} Each director&apos;s recorded date is on the Directors tab.</p>
          </div>
        </div>
      )}

      {showModal && (
        <AddFilingModal clients={clients} onClose={() => setShowModal(false)} onAdded={f => setFilings(prev => [...prev, f])} />
      )}

      {/* ================================================================== */}
      {/* MODAL: Mark ROC Filing as Filed                                     */}
      {/* CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT                            */}
      {/* ================================================================== */}
      {filedModal && (
        <Modal title="Mark ROC Filing as Filed" maxWidthClass="max-w-md" onClose={() => { if (!filedLoading) setFiledModal(null); }}
          footer={<>
            <button
              onClick={() => setFiledModal(null)}
              disabled={filedLoading}
              className="px-4 py-2 text-sm font-medium text-ps-body bg-ps-muted rounded-lg hover:bg-ps-bg transition-colors disabled:opacity-50"
            >
              Cancel
            </button>
            <Button variant="plain" size="none"
              onClick={handleMarkFiled}
              disabled={filedLoading}
              className="px-4 py-2 text-sm font-medium text-white bg-state-ready rounded-lg hover:bg-state-ready/90 disabled:opacity-50 transition-colors"
            >
              {filedLoading ? "Saving…" : "Confirm Filing"}
            </Button>
          </>}>
            <div className="space-y-4">
              <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3">
                <p className="text-xs font-semibold text-state-attention uppercase tracking-wide">CA Confirmation Required</p>
                <p className="text-xs text-state-attention mt-1">
                  This records an already-filed ROC form. {PRODUCT_NAME} does NOT auto-submit to the MCA21 portal.
                  Verify the SRN before saving.
                </p>
              </div>

              <div className="text-sm text-ps-body bg-ps-bg rounded-lg px-4 py-3">
                <p className="font-medium">{filedModal.filing.client_name}</p>
                <p className="text-xs text-ps-hint mt-0.5 font-mono">
                  {filedModal.filing.company_cin} · {filedModal.filing.form_type}
                </p>
              </div>

              <div>
                <label className="block text-xs font-medium text-ps-body mb-1.5">
                  SRN (Service Request Number) <span className="text-state-problem">*</span>
                </label>
                <input aria-label="SRN (Service Request Number)"
                  type="text"
                  placeholder="SRN12345678"
                  value={filedForm.srn}
                  onChange={(e) => setFiledForm((p) => ({ ...p, srn: e.target.value }))}
                  className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm font-mono text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand"
                />
              </div>

              <div>
                <label htmlFor="mca-filed-modal-date" className="block text-xs font-medium text-ps-body mb-1.5">
                  Date of Filing <span className="text-state-problem">*</span>
                </label>
                <DateInput
                  id="mca-filed-modal-date"
                  value={filedForm.filed_date}
                  notAfter={todayIstISO()}
                  onChange={(v) => setFiledForm((p) => ({ ...p, filed_date: v }))}
                  onStateChange={filedDates.watch("filedDate", "Date of filing", { afterMax: true })}
                  className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand"
                />
              </div>

              {filedError && <Callout tone="problem">{filedError}</Callout>}
            </div>
        </Modal>
      )}

      {/* ================================================================== */}
      {/* MODAL: Batch Mark ROC Filings as Filed                              */}
      {/* CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT                            */}
      {/* ================================================================== */}
      {batchFiledModal && (
        <BatchMarkFiledModal
          filings={batchFiledModal}
          firmId={firmId}
          tableError={tableError}
          onClose={() => setBatchFiledModal(null)}
          onFiled={(updates) => {
            setFilings(prev => prev.map(f => {
              const u = updates.find(x => x.id === f.id);
              return u ? { ...f, status: "Filed" as FilingStatus, filed_date: u.filed_date, srn: u.srn } : f;
            }));
          }}
        />
      )}
    </div>
  );
}

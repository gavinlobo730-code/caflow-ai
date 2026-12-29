"use client";

/**
 * Loan & Fixed Deposit Tracker
 *
 * The EMI calculator asks the server (GET /api/accounting/emi, domain/loans/emi.py), which works the reducing-balance
 * formula in exact decimal arithmetic; this screen holds no copy of it.
 * All monetary values stored as integer paise — never floating point.
 *
 * TDS on FD interest per IT Act Section 194A. This screen states NO limit: it
 * depends on the financial year, on who pays the interest and on who receives
 * it, and domain/tds/section_rates.py is the one place that holds it (the
 * figures this header carried were the pre-Finance-Act-2025 ones).
 * TDS rate: 10% (20% if PAN not furnished).
 */

import { paiseFromRupeeInput, bpsFromPercentInput } from "@/lib/money/rupeeInput";
import { useState, useEffect, useCallback } from "react";
import {
  Plus,
  AlertTriangle,
  Calculator,
  IndianRupee,
  TrendingDown,
  Landmark,
  Bell,
  Upload,
} from "lucide-react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { getFirmId } from "@/lib/data/getFirmId";
import { formatPaise } from "@/lib/services/formatting";
import { api } from "@/lib/api";
import { usePermissions } from "@/lib/auth/AuthContext";
import { daysBetweenLocalISO } from "@/lib/dateMath";
import { maturityBasis, receiptAmount, termsToSend } from "@/lib/loans/fdMaturity";
import { DepositTerms } from "@/components/accounting/DepositTerms";
import { LoanScheduleDialog } from "@/components/accounting/LoanSchedule";
import { LoansImport } from "@/components/accounting/LoansImport";
import { LoansAtTheYearEnd } from "@/components/accounting/LoansAtTheYearEnd";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { selectAll } from "@/lib/supabase/selectAll";
import { arrayOrEmpty } from "@/lib/api/shape";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

// ─── Types ────────────────────────────────────────────────────────────────────

type LoanType =
  | "term_loan"
  | "overdraft"
  | "cc"
  | "home_loan"
  | "vehicle_loan"
  | "personal_loan"
  | "other";

type LoanStatus = "active" | "closed" | "overdue";
type FDStatus = "active" | "matured" | "broken";

interface Client {
  id: string;
  name: string;
}

interface Loan {
  id: string;
  firm_id: string;
  client_id: string;
  loan_type: LoanType;
  lender_name: string;
  account_number: string | null;
  principal_paise: number;
  outstanding_paise: number;
  /** What the loan's schedule says is owed today; null where it has none, or none due around today. */
  owed_by_schedule_paise?: number | null;
  interest_rate_percent: number;
  emi_paise: number | null;
  disbursement_date: string;
  maturity_date: string | null;
  status: LoanStatus;
  notes: string | null;
  created_at: string;
  clients?: { name: string };
}

interface FixedDeposit {
  id: string;
  firm_id: string;
  client_id: string;
  bank_name: string;
  fd_number: string | null;
  principal_paise: number;
  interest_rate_percent: number;
  start_date: string;
  maturity_date: string;
  // null = neither the receipt's amount nor the terms were given (migration 882).
  maturity_amount_paise: number | null;
  // false = typed from the deposit receipt; true or absent = worked out from the terms recorded (migrations 521, 882).
  maturity_amount_is_estimate?: boolean;
  is_auto_renewed: boolean;
  tds_applicable: boolean;
  status: FDStatus;
  notes: string | null;
  created_at: string;
  clients?: { name: string };
}

// ─── Constants ────────────────────────────────────────────────────────────────

const LOAN_TYPE_LABELS: Record<LoanType, string> = {
  term_loan: "Term Loan",
  overdraft: "Overdraft",
  cc: "Cash Credit",
  home_loan: "Home Loan",
  vehicle_loan: "Vehicle Loan",
  personal_loan: "Personal Loan",
  other: "Other",
};


// ─── Helpers ──────────────────────────────────────────────────────────────────

/**
 * An interest rate as typed → the percent number the API field carries, or
 * null. The API takes `interest_rate_percent`, so this converts back from the
 * exact basis points rather than staying in them.
 *
 * parseFloat read "10,5" as 10 and "7.5abc" as 7.5, and an interest rate is
 * money by the time it reaches an EMI schedule or an FD maturity figure.
 */
function ratePercentFromInput(raw: string): number | null {
  const bps = bpsFromPercentInput(raw.replace(/[\s%]/g, ""));
  return bps === null ? null : bps / 100;
}

/** A whole number of months as typed, or null. parseInt("12abc") is 12. */
function monthsFromInput(raw: string): number | null {
  const t = raw.trim();
  if (!/^\d{1,4}$/.test(t)) return null;
  return Number(t);
}

function daysToDate(isoDate: string): number {
  // Delegates the day-diff arithmetic to the shared helper (Phase 3
  // consolidation) — mathematically identical result, since a fixed
  // UTC offset (no Indian DST) cancels the same way whether both sides
  // are parsed as UTC midnight (the old inline version) or local midnight.
  return daysBetweenLocalISO(todayIstISO(), isoDate) ?? 0;
}

const inputCls =
  "w-full border border-ps-border rounded-lg px-3 py-2 text-sm text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand bg-white";

// ─── Page ─────────────────────────────────────────────────────────────────────

/** Loans and fixed deposits. With no client this is the firm's list across every client the caller reaches, at
 *  /accounting/loans; given one, it is that client's Loans & FD tab in the client's Accounting (POST-A-678, the owner's
 *  decision of 7-12-2026, IST), showing that client's rows only, with no client picker and no client column. */
export default function LoansAndDeposits({ clientId }: { clientId?: string } = {}) {
  const [tab, setTab] = useState<"loans" | "fd">("loans");
  const [clients, setClients] = useState<Client[]>([]);
  const [loans, setLoans] = useState<Loan[]>([]);
  const [fds, setFDs] = useState<FixedDeposit[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Add Loan modal
  const [showAddLoan, setShowAddLoan] = useState(false);
  const [importing, setImporting] = useState(false);
  const [loanForm, setLoanForm] = useState({
    client_id: clientId ?? "",
    loan_type: "term_loan" as LoanType,
    lender_name: "",
    account_number: "",
    principal: "",
    outstanding: "",
    interest_rate: "",
    emi: "",
    disbursement_date: todayIstISO(),
    maturity_date: "",
    notes: "",
  });
  const [loanError, setLoanError] = useState<string | null>(null);
  const [loanSaving, setLoanSaving] = useState(false);
  // The disbursement date is required and the maturity date optional, and text that is not a date reads as blank: the first said
  // "required" about a box with a date typed in it and the second saved a loan with no maturity, with nothing said (frontend_ux-19).
  const loanDates = useDateProblems();

  // Add FD modal
  const [showAddFD, setShowAddFD] = useState(false);
  const [fdForm, setFDForm] = useState({
    client_id: clientId ?? "",
    bank_name: "",
    fd_number: "",
    principal: "",
    interest_rate: "",
    start_date: todayIstISO(),
    maturity_date: "",
    maturity_receipt: "",
    interest_terms: "",
    compounding_months: "",
    days_left_terms: "",
    is_auto_renewed: false,
    tds_applicable: true,
    notes: "",
  });
  const [fdError, setFDError] = useState<string | null>(null);
  const [fdSaving, setFDSaving] = useState(false);
  // Both dates are required, and the maturity estimate and the "must be after the start" check read them: unreadable text is refused in the
  // date's own sentence and not as "required" about a box that holds one (frontend_ux-19).
  const fdDates = useDateProblems();
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = fdSaving || loanSaving;

  const [scheduleOf, setScheduleOf] = useState<Loan | null>(null);

  // EMI Calculator
  const [calcPrincipal, setCalcPrincipal] = useState("");
  const [calcRate, setCalcRate] = useState("");
  const [calcTenure, setCalcTenure] = useState("");
  const [calcResult, setCalcResult] = useState<number | null>(null);
  const [calcBusy, setCalcBusy] = useState(false);
  const [calcError, setCalcError] = useState<string | null>(null);
  // The calculator asks GET /api/accounting/emi, which is rbac("accounting", "read").
  const { can, resolved: permissionsResolved } = usePermissions();
  const mayCalculate = can("accounting", "read");

  // Load data
  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const firmId = await getFirmId();
      const sb = getSupabaseClient();
      // The loans and deposits come from the server (POST-B-014), newest first, each with its client's name, for the clients the
      // caller reaches; the client list for the pickers is still read here.
      // Inside a client the picker is not drawn, so its list is not read.
      const [clientsRes, loansRes, fdsRes] = await Promise.all([
        clientId
          ? Promise.resolve({ data: [] as Client[], error: null })
          : selectAll(() => sb.from("clients").select("id, name:client_name").eq("firm_id", firmId).eq("is_internal", false).order("client_name").order("id")),
        api.loansAndDeposits.loans(),
        api.loansAndDeposits.deposits(),
      ]);
      // A refused read is a real failure, not "zero loans/FDs": proceeding would understate a firm's tracked liabilities and assets.
      if (clientsRes.error) throw clientsRes.error;
      if (!loansRes.success) throw new Error(loansRes.error ?? "The loans could not be read.");
      if (!fdsRes.success) throw new Error(fdsRes.error ?? "The fixed deposits could not be read.");
      setClients((clientsRes.data ?? []) as Client[]);
      // The server answers for every client the caller reaches; inside a client, that client's rows are the ones shown.
      const mine = <T extends { client_id: string }>(rows: T[]) => (clientId ? rows.filter((r) => r.client_id === clientId) : rows);
      setLoans(mine(arrayOrEmpty<Loan>(loansRes.data?.loans)));
      setFDs(mine(arrayOrEmpty<FixedDeposit>(fdsRes.data?.deposits)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load data");
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // ─── Add Loan ──────────────────────────────────────────────────────────────

  async function handleAddLoan() {
    setLoanError(null);
    if (!loanForm.client_id) { setLoanError("Select a client"); return; }
    if (!loanForm.lender_name.trim()) { setLoanError("Lender name is required"); return; }
    if (loanForm.emi && paiseFromRupeeInput(loanForm.emi) === null) {
      setLoanError("EMI must be an amount in rupees, e.g. 25000 or 25000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    // isNaN(Math.round(parseFloat(x) * 100)) was the old test, and it is FALSE
    // for "12,50,000" — parseFloat answers 12, so a 12.5 lakh loan was recorded
    // as ₹12 and every EMI schedule built from it was fiction.
    const principal = paiseFromRupeeInput(loanForm.principal);
    const outstanding = paiseFromRupeeInput(loanForm.outstanding);
    const rate = ratePercentFromInput(loanForm.interest_rate);
    if (principal === null || outstanding === null) {
      setLoanError("Principal and outstanding must be amounts in rupees, e.g. 1250000 "
                   + "or 1250000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    if (principal <= 0) { setLoanError("Enter a valid principal amount"); return; }
    if (outstanding < 0) { setLoanError("Enter a valid outstanding amount"); return; }
    if (rate === null || rate <= 0) { setLoanError("Enter a valid interest rate"); return; }
    if (loanDates.first) { loanDates.refuseWith(setLoanError); return; }
    if (!loanForm.disbursement_date) { setLoanError("Disbursement date is required"); return; }

    setLoanSaving(true);
    try {
      // Already validated above alongside the principal, so this cannot be a
      // silent coercion; a blank EMI is a legitimate null.
      const emiPaise = loanForm.emi ? paiseFromRupeeInput(loanForm.emi) : null;
      // The server records it (POST-B-014), asking the client, the permission and these same checks again.
      const res = await api.loansAndDeposits.recordLoan({
        client_id: loanForm.client_id,
        loan_type: loanForm.loan_type,
        lender_name: loanForm.lender_name.trim(),
        account_number: loanForm.account_number.trim() || null,
        principal_paise: principal,
        outstanding_paise: outstanding,
        interest_rate_percent: rate,
        emi_paise: emiPaise,
        disbursement_date: loanForm.disbursement_date,
        maturity_date: loanForm.maturity_date || null,
        notes: loanForm.notes.trim() || null,
      });
      if (!res.success) throw new Error(res.error ?? "The loan was not recorded.");
      setShowAddLoan(false);
      resetLoanForm();
      await loadData();
    } catch (err) {
      setLoanError(err instanceof Error ? err.message : "Failed to save");
    } finally {
      setLoanSaving(false);
    }
  }

  function resetLoanForm() {
    setLoanForm({
      client_id: clientId ?? "",
      loan_type: "term_loan",
      lender_name: "",
      account_number: "",
      principal: "",
      outstanding: "",
      interest_rate: "",
      emi: "",
      disbursement_date: todayIstISO(),
      maturity_date: "",
      notes: "",
    });
    setLoanError(null);
  }

  // ─── Add FD ────────────────────────────────────────────────────────────────

  async function handleAddFD() {
    setFDError(null);
    if (!fdForm.client_id) { setFDError("Select a client"); return; }
    if (!fdForm.bank_name.trim()) { setFDError("Bank name is required"); return; }
    const principal = paiseFromRupeeInput(fdForm.principal);
    const rate = ratePercentFromInput(fdForm.interest_rate);
    if (principal === null) {
      setFDError("Principal must be an amount in rupees, e.g. 500000 or 500000.50 "
                 + "(commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    if (principal <= 0) { setFDError("Enter a valid principal amount"); return; }
    if (rate === null || rate <= 0) { setFDError("Enter a valid interest rate"); return; }
    if (fdDates.first) { fdDates.refuseWith(setFDError); return; }
    if (!fdForm.start_date) { setFDError("Start date is required"); return; }
    if (!fdForm.maturity_date) { setFDError("Maturity date is required"); return; }
    if (fdForm.maturity_date <= fdForm.start_date) { setFDError("Maturity date must be after start date"); return; }

    // The receipt's amount as typed; without one, the terms, and the server works the amount out from them (POST-A-266).
    const receipt = receiptAmount(fdForm.maturity_receipt, principal);
    if (!receipt.ok) { setFDError(receipt.error); return; }

    setFDSaving(true);
    try {
      // The server records it (POST-B-014), asking the client, the permission and these same checks again.
      const res = await api.loansAndDeposits.recordDeposit({
        client_id: fdForm.client_id,
        bank_name: fdForm.bank_name.trim(),
        fd_number: fdForm.fd_number.trim() || null,
        principal_paise: principal,
        interest_rate_percent: rate,
        start_date: fdForm.start_date,
        maturity_date: fdForm.maturity_date,
        maturity_amount_paise: receipt.paise,
        ...termsToSend(fdForm),
        is_auto_renewed: fdForm.is_auto_renewed,
        // TDS on FD interest per IT Act Section 194A (the limit is the TDS engine's, not this screen's)
        tds_applicable: fdForm.tds_applicable,
        notes: fdForm.notes.trim() || null,
      });
      if (!res.success) throw new Error(res.error ?? "The fixed deposit was not recorded.");
      setShowAddFD(false);
      resetFDForm();
      await loadData();
    } catch (err) {
      setFDError(err instanceof Error ? err.message : "Failed to save");
    } finally {
      setFDSaving(false);
    }
  }

  function resetFDForm() {
    setFDForm({
      client_id: clientId ?? "",
      bank_name: "",
      fd_number: "",
      principal: "",
      interest_rate: "",
      start_date: todayIstISO(),
      maturity_date: "",
      maturity_receipt: "",
      interest_terms: "",
      compounding_months: "",
      days_left_terms: "",
      is_auto_renewed: false,
      tds_applicable: true,
      notes: "",
    });
    setFDError(null);
  }

  // ─── EMI Calculator ────────────────────────────────────────────────────────

  async function runEMICalc() {
    // The instalment is the server's (POST-A-266): the browser reads what was typed and shows the answer. An unreadable
    // figure computes nothing rather than an EMI on a coerced one, and says which box to correct.
    setCalcResult(null);
    const p = paiseFromRupeeInput(calcPrincipal);
    const bps = bpsFromPercentInput(calcRate.replace(/[\s%]/g, ""));
    const n = monthsFromInput(calcTenure);
    if (p === null || p <= 0) { setCalcError("Enter the principal in rupees, e.g. 1000000."); return; }
    if (bps === null || bps <= 0) { setCalcError("Enter the annual interest rate, e.g. 10.5."); return; }
    if (n === null || n <= 0 || n > 1200) { setCalcError("Enter the tenure in whole months, from 1 to 1200."); return; }
    setCalcError(null);
    setCalcBusy(true);
    try {
      const res = await api.accounting.emi(p, bps, n);
      if (!res.success || typeof res.data?.emi_paise !== "number") throw new Error(res.error || "The instalment did not come back.");
      setCalcResult(res.data.emi_paise);
    } catch (e) {
      setCalcError(e instanceof Error ? e.message : "The instalment could not be worked out.");
    } finally {
      setCalcBusy(false);
    }
  }

  // ─── Loan summary stats ────────────────────────────────────────────────────

  const totalLoans = loans.length;
  const totalOutstandingPaise = loans
    .filter((l) => l.status !== "closed")
    .reduce((s, l) => s + l.outstanding_paise, 0);
  const totalEMIPaise = loans
    .filter((l) => l.status === "active" && l.emi_paise)
    .reduce((s, l) => s + (l.emi_paise ?? 0), 0);
  const overdueCount = loans.filter((l) => l.status === "overdue").length;

  // ─── FD summary stats ─────────────────────────────────────────────────────

  const totalFDs = fds.length;
  const totalFDPrincipalPaise = fds
    .filter((f) => f.status === "active")
    .reduce((s, f) => s + f.principal_paise, 0);
  const activeFDs = fds.filter((f) => f.status === "active");
  const totalFDMaturityPaise = activeFDs.reduce((s, f) => s + (f.maturity_amount_paise ?? 0), 0);
  const fdsWithoutAmount = activeFDs.filter((f) => maturityBasis(f) === "unknown").length;
  const fdMaturityBasis = fdsWithoutAmount > 0
    ? `leaves out ${fdsWithoutAmount} with no amount recorded`
    : activeFDs.some((f) => maturityBasis(f) === "terms") ? "some worked out from their terms" : "per the deposit receipts";
  const maturingThisMonthCount = fds.filter((f) => {
    if (f.status !== "active") return false;
    const days = daysToDate(f.maturity_date);
    return days >= 0 && days <= 30;
  }).length;

  const maturingSoonFDs = fds.filter((f) => {
    if (f.status !== "active") return false;
    const days = daysToDate(f.maturity_date);
    return days >= 0 && days <= 30;
  });

  // ─── Render ───────────────────────────────────────────────────────────────

  const addButton = can("accounting", "write") ? (
    <div className="flex flex-wrap items-center gap-2">
    <Button variant="outline" onClick={() => setImporting(true)}><Upload className="mr-1.5 h-4 w-4" /> Import</Button>
    <button
      onClick={() => tab === "loans" ? setShowAddLoan(true) : setShowAddFD(true)}
      className="flex items-center gap-1.5 px-3 py-2 bg-gold text-brand-dark text-sm font-medium rounded-lg hover:bg-gold-hover transition-colors"
    >
      <Plus className="w-4 h-4" />
      {tab === "loans" ? "Add Loan" : "Add FD"}
    </button>
    </div>
  ) : null;

  const loanList = useList(loans, {
    lender: (l) => `${l.lender_name} ${l.account_number ?? ""}`,
    client: (l) => l.clients?.name,
    type: (l) => LOAN_TYPE_LABELS[l.loan_type],
    principal: (l) => l.principal_paise,
    outstanding: (l) => l.outstanding_paise,
    rate: (l) => Number(l.interest_rate_percent),
    emi: (l) => l.emi_paise,
    maturity: (l) => l.maturity_date,
    status: (l) => l.status,
  });
  const fdList = useList(fds, {
    bank: (f) => f.bank_name,
    client: (f) => f.clients?.name,
    number: (f) => f.fd_number,
    principal: (f) => f.principal_paise,
    rate: (f) => Number(f.interest_rate_percent),
    start: (f) => f.start_date,
    maturity: (f) => f.maturity_date,
    amount: (f) => f.maturity_amount_paise,
  });
  return (
    <div className={clientId ? "space-y-6" : "p-4 sm:p-6 max-w-ps-data mx-auto space-y-6"}>
      {/* Header: the firm's page, or a heading inside the client's Accounting. */}
      {clientId ? (
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-ps-ink">Loans &amp; Fixed Deposits</h2>
            <p className="text-xs text-ps-hint mt-0.5">This client&apos;s borrowings and FD investments</p>
          </div>
          {addButton}
        </div>
      ) : (
        <PageHeader
          back={{ href: "/accounting", label: "Accounting" }}
          title="Loans & Fixed Deposits"
          subtitle="Track client borrowings and FD investments"
          actions={addButton}
        />
      )}

      {error && <Callout tone="problem">{error}</Callout>}
      {importing && <LoansImport kind={tab} clientId={clientId} clients={clients} onClose={() => setImporting(false)} onImported={() => void loadData()} />}

      {/* Tabs */}
      <div className="flex gap-1 bg-ps-muted rounded-xl p-1 w-fit">
        <button
          onClick={() => setTab("loans")}
          className={`px-4 py-1.5 rounded-lg text-sm font-medium transition-colors ${tab === "loans" ? "bg-white text-ps-ink shadow-sm" : "text-ps-label hover:text-ps-body"}`}
        >
          Loans
        </button>
        <button
          onClick={() => setTab("fd")}
          className={`px-4 py-1.5 rounded-lg text-sm font-medium transition-colors ${tab === "fd" ? "bg-white text-ps-ink shadow-sm" : "text-ps-label hover:text-ps-body"}`}
        >
          Fixed Deposits
        </button>
      </div>

      {/* ================================================================== */}
      {/* LOANS TAB                                                            */}
      {/* ================================================================== */}
      {tab === "loans" && (
        <>
          {/* Summary cards */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <SummaryCard
              icon={<TrendingDown className="w-4 h-4 text-brand" />}
              iconBg="bg-brand-surface"
              label="Total Loans"
              value={loading ? "…" : String(totalLoans)}
              sub="accounts tracked"
            />
            <SummaryCard
              icon={<IndianRupee className="w-4 h-4 text-brand" />}
              iconBg="bg-brand-surface"
              label="Total Outstanding"
              value={loading ? "…" : formatPaise(totalOutstandingPaise)}
              sub="across active loans"
            />
            <SummaryCard
              icon={<Calculator className="w-4 h-4 text-brand" />}
              iconBg="bg-brand-surface"
              label="Total EMI/Month"
              value={loading ? "…" : formatPaise(totalEMIPaise)}
              sub="combined monthly EMI"
            />
            <SummaryCard
              icon={<AlertTriangle className="w-4 h-4 text-state-attention" />}
              iconBg="bg-state-attention-surface"
              label="Overdue"
              value={loading ? "…" : String(overdueCount)}
              sub="loans marked overdue"
            />
          </div>

          {/* Loans table */}
          <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
            <div className="px-5 py-4 border-b border-ps-border">
              <h2 className="text-sm font-semibold text-ps-ink">Loan Register</h2>
            </div>
            {loading ? (
              <TableSkeleton cols={10} bare />
            ) : loans.length === 0 ? (
              <EmptyState
                className="py-12"
                icon={<TrendingDown size={40} />}
                title="No loans recorded yet"
                description="Record a client's borrowing: the lender, the balance, the rate and the EMI."
                action={<EmptyStateActions><EmptyStateAction label="Add Loan" icon={<Plus size={14} />} requires={["accounting", "write"]} onClick={() => setShowAddLoan(true)} /></EmptyStateActions>}
              />
            ) : (
              <>
                <ListSearch list={loanList} label="Search the loans" />
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="bg-ps-bg text-3xs text-ps-label uppercase tracking-wide">
                        <SortTh list={loanList} by="lender" className="text-left px-5 py-2.5">Lender</SortTh>
                        {!clientId && <SortTh list={loanList} by="client" className="text-left px-4 py-2.5">Client</SortTh>}
                        <SortTh list={loanList} by="type" className="text-left px-4 py-2.5">Type</SortTh>
                        <SortTh list={loanList} by="principal" className="text-right px-4 py-2.5">Principal</SortTh>
                        <SortTh list={loanList} by="outstanding" className="text-right px-4 py-2.5">Outstanding</SortTh>
                        <SortTh list={loanList} by="rate" className="text-right px-4 py-2.5">Rate%</SortTh>
                        <SortTh list={loanList} by="emi" className="text-right px-4 py-2.5">EMI</SortTh>
                        <SortTh list={loanList} by="maturity" className="text-left px-4 py-2.5">Maturity</SortTh>
                        <SortTh list={loanList} by="status" className="text-left px-4 py-2.5">Status</SortTh>
                        <th className="text-left px-4 py-2.5">Repayments</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-ps-border">
                      {loanList.rows.map((loan) => (
                        <tr key={loan.id} className="hover:bg-ps-bg/50">
                          <td className="px-5 py-3">
                            <p className="font-medium text-ps-ink">{loan.lender_name}</p>
                            {loan.account_number && (
                              <p className="text-3xs font-mono text-ps-hint">{loan.account_number}</p>
                            )}
                          </td>
                          {!clientId && (
                            <td className="px-4 py-3 text-xs text-ps-label">
                              {loan.clients?.name ?? "—"}
                            </td>
                          )}
                          <td className="px-4 py-3">
                            <span className="text-xs px-2 py-0.5 rounded-full bg-ps-muted text-ps-label">
                              {LOAN_TYPE_LABELS[loan.loan_type]}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-right text-xs tabular-nums text-ps-body">
                            {formatPaise(loan.principal_paise)}
                          </td>
                          <td className="px-4 py-3 text-right text-xs tabular-nums font-medium text-ps-ink">
                            {formatPaise(loan.outstanding_paise)}
                            {typeof loan.owed_by_schedule_paise === "number" && loan.owed_by_schedule_paise !== loan.outstanding_paise && (
                              <span className="block text-3xs font-normal text-ps-label">{formatPaise(loan.owed_by_schedule_paise)} by its schedule</span>
                            )}
                          </td>
                          <td className="px-4 py-3 text-right text-xs text-ps-label">
                            {loan.interest_rate_percent}%
                          </td>
                          <td className="px-4 py-3 text-right text-xs tabular-nums text-ps-body">
                            {loan.emi_paise ? formatPaise(loan.emi_paise) : "—"}
                          </td>
                          <td className="px-4 py-3 text-xs text-ps-label">
                            {loan.maturity_date ? formatDate(loan.maturity_date) : "—"}
                          </td>
                          <td className="px-4 py-3">
                            <LoanStatusBadge status={loan.status} />
                          </td>
                          <td className="px-4 py-3">
                            <Button size="sm" variant="outline" aria-label={`Repayment schedule of ${loan.lender_name}`} onClick={() => setScheduleOf(loan)}>Schedule</Button>
                          </td>
                        </tr>
                      ))}

                      <NoMatchRow list={loanList} span={10} />
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>

          {clientId && loans.length > 0 && <LoansAtTheYearEnd clientId={clientId} />}

          {/* EMI Calculator */}
          <div className="bg-white rounded-xl border border-ps-border p-5 shadow-sm">
            <div className="flex items-center gap-2 mb-4">
              <Calculator className="w-5 h-5 text-brand" />
              <h2 className="text-sm font-semibold text-ps-ink">EMI Calculator</h2>
            </div>
            <p className="text-xs text-ps-hint mb-4">
              Formula: EMI = P × r × (1+r)^n / ((1+r)^n − 1) where r = monthly rate (annual rate ÷ 12 ÷ 100)
            </p>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div>
                <label className="block text-xs font-medium text-ps-body mb-1.5">Principal (₹)</label>
                <input aria-label="Principal (₹)"
                  type="number"
                  min="0"
                  step="1000"
                  placeholder="e.g. 1000000"
                  value={calcPrincipal}
                  onChange={(e) => setCalcPrincipal(e.target.value)}
                  className={inputCls}
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-ps-body mb-1.5">Interest Rate (% p.a.)</label>
                <input aria-label="Interest Rate (% p.a.)"
                  type="number"
                  min="0"
                  step="0.01"
                  placeholder="e.g. 10.5"
                  value={calcRate}
                  onChange={(e) => setCalcRate(e.target.value)}
                  className={inputCls}
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-ps-body mb-1.5">Tenure (months)</label>
                <input aria-label="Tenure (months)"
                  type="number"
                  min="1"
                  step="1"
                  placeholder="e.g. 60"
                  value={calcTenure}
                  onChange={(e) => setCalcTenure(e.target.value)}
                  className={inputCls}
                />
              </div>
            </div>
            <div className="mt-4 flex items-center gap-4">
              {permissionsResolved && !mayCalculate ? (
                <p className="text-xs text-ps-label">Your role cannot use the calculator: it needs the accounting read permission.</p>
              ) : (
                <button
                  onClick={() => { void runEMICalc(); }}
                  disabled={!permissionsResolved || calcBusy}
                  className="px-4 py-2 bg-gold text-brand-dark text-sm font-medium rounded-lg hover:bg-gold-hover transition-colors disabled:opacity-50"
                >
                  {calcBusy ? "Calculating…" : "Calculate EMI"}
                </button>
              )}
              {calcResult !== null && (
                <div className="bg-brand-surface rounded-lg px-4 py-2">
                  <span className="text-xs text-ps-label font-medium">Monthly EMI: </span>
                  <span className="text-base font-bold text-brand">{formatPaise(calcResult)}</span>
                </div>
              )}
            </div>
            {calcError && <p role="alert" className="mt-2 text-xs text-state-problem">{calcError}</p>}
            <p className="mt-2 text-3xs text-ps-hint">
              A guide, worked out by the server and not saved. A lender rounds its instalment its own way and may charge
              a broken first period; the instalment in the loan agreement is the one to record on the loan.
            </p>
          </div>
        </>
      )}

      {/* ================================================================== */}
      {/* FD TAB                                                               */}
      {/* ================================================================== */}
      {tab === "fd" && (
        <>
          {/* Maturing soon banner */}
          {maturingSoonFDs.length > 0 && (
            <div className="bg-state-attention-surface border border-state-attention-border rounded-xl px-5 py-4 flex gap-3">
              <Bell className="w-4 h-4 text-state-attention shrink-0 mt-0.5" />
              <div>
                <p className="text-sm font-semibold text-state-attention">
                  {maturingSoonFDs.length} FD{maturingSoonFDs.length > 1 ? "s" : ""} maturing within 30 days
                </p>
                <p className="text-xs text-state-attention mt-0.5">
                  {maturingSoonFDs
                    .map(
                      (f) =>
                        `${f.bank_name}${f.fd_number ? ` (${f.fd_number})` : ""} — matures ${formatDate(f.maturity_date)} (${daysToDate(f.maturity_date)} days)`
                    )
                    .join(" · ")}
                </p>
              </div>
            </div>
          )}

          {/* Summary cards */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <SummaryCard
              icon={<Landmark className="w-4 h-4 text-brand" />}
              iconBg="bg-brand-surface"
              label="Total FDs"
              value={loading ? "…" : String(totalFDs)}
              sub="deposits tracked"
            />
            <SummaryCard
              icon={<IndianRupee className="w-4 h-4 text-brand" />}
              iconBg="bg-brand-surface"
              label="Total Principal"
              value={loading ? "…" : formatPaise(totalFDPrincipalPaise)}
              sub="active FDs"
            />
            <SummaryCard
              icon={<TrendingDown className="w-4 h-4 text-brand" />}
              iconBg="bg-brand-surface"
              label="Total Maturity Value"
              value={loading ? "…" : formatPaise(totalFDMaturityPaise)}
              sub={fdMaturityBasis}
            />
            <SummaryCard
              icon={<Bell className="w-4 h-4 text-state-attention" />}
              iconBg="bg-state-attention-surface"
              label="Maturing This Month"
              value={loading ? "…" : String(maturingThisMonthCount)}
              sub="within 30 days"
            />
          </div>

          {/* FD table */}
          <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
            <div className="px-5 py-4 border-b border-ps-border">
              <h2 className="text-sm font-semibold text-ps-ink">FD Register</h2>
              <p className="text-xs text-ps-hint mt-0.5">
                {/* TDS on FD interest per IT Act Section 194A (the limit is the TDS engine's, not this screen's) */}
                TDS on FD interest falls under IT Act Section 194A once it crosses the limit for the year, which depends on who pays and who is paid.
              </p>
            </div>
            {loading ? (
              <TableSkeleton cols={11} bare />
            ) : fds.length === 0 ? (
              <EmptyState
                className="py-12"
                icon={<Landmark size={40} />}
                title="No fixed deposits recorded yet"
                description="Record a client's deposit: the bank, the rate and the day it matures."
                action={<EmptyStateActions><EmptyStateAction label="Add FD" icon={<Plus size={14} />} requires={["accounting", "write"]} onClick={() => setShowAddFD(true)} /></EmptyStateActions>}
              />
            ) : (
              <>
                <ListSearch list={fdList} label="Search the deposits" />
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="bg-ps-bg text-3xs text-ps-label uppercase tracking-wide">
                        <SortTh list={fdList} by="bank" className="text-left px-5 py-2.5">Bank</SortTh>
                        {!clientId && <SortTh list={fdList} by="client" className="text-left px-4 py-2.5">Client</SortTh>}
                        <SortTh list={fdList} by="number" className="text-left px-4 py-2.5">FD No.</SortTh>
                        <SortTh list={fdList} by="principal" className="text-right px-4 py-2.5">Principal</SortTh>
                        <SortTh list={fdList} by="rate" className="text-right px-4 py-2.5">Rate%</SortTh>
                        <SortTh list={fdList} by="start" className="text-left px-4 py-2.5">Start</SortTh>
                        <SortTh list={fdList} by="maturity" className="text-left px-4 py-2.5">Maturity</SortTh>
                        <SortTh list={fdList} by="amount" className="text-right px-4 py-2.5">Maturity Amt</SortTh>
                        <th className="text-right px-4 py-2.5">Days Left</th>
                        <th className="text-left px-4 py-2.5">TDS</th>
                        <th className="text-left px-4 py-2.5">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-ps-border">
                      {fdList.rows.map((fd) => {
                        const days = daysToDate(fd.maturity_date);
                        const isMaturingSoon = fd.status === "active" && days >= 0 && days <= 30;
                        return (
                          <tr key={fd.id} className={`hover:bg-ps-bg/50 ${isMaturingSoon ? "bg-state-attention-surface/30" : ""}`}>
                            <td className="px-5 py-3 font-medium text-ps-ink">{fd.bank_name}</td>
                            {!clientId && <td className="px-4 py-3 text-xs text-ps-label">{fd.clients?.name ?? "—"}</td>}
                            <td className="px-4 py-3 text-xs font-mono text-ps-label">{fd.fd_number ?? "—"}</td>
                            <td className="px-4 py-3 text-right text-xs tabular-nums text-ps-body">
                              {formatPaise(fd.principal_paise)}
                            </td>
                            <td className="px-4 py-3 text-right text-xs text-ps-label">
                              {fd.interest_rate_percent}%
                            </td>
                            <td className="px-4 py-3 text-xs text-ps-label">{formatDate(fd.start_date)}</td>
                            <td className="px-4 py-3 text-xs text-ps-label">{formatDate(fd.maturity_date)}</td>
                            <td className="px-4 py-3 text-right text-xs tabular-nums font-medium text-ps-ink">
                              {fd.maturity_amount_paise === null ? <span className="text-ps-hint font-normal">Not recorded</span> : formatPaise(fd.maturity_amount_paise)}
                              {maturityBasis(fd) === "terms" && (
                                <span className="block text-ps-hint font-normal" title="Worked out from the terms recorded for this deposit. The amount on the receipt governs.">
                                  from its terms
                                </span>
                              )}
                            </td>
                            <td className="px-4 py-3 text-right text-xs tabular-nums">
                              {fd.status !== "active" ? (
                                <span className="text-ps-hint">—</span>
                              ) : days < 0 ? (
                                <span className="text-state-problem">Matured</span>
                              ) : (
                                <span className={isMaturingSoon ? "text-state-attention font-medium" : "text-ps-label"}>
                                  {days}d
                                </span>
                              )}
                            </td>
                            <td className="px-4 py-3 text-xs">
                              {fd.tds_applicable ? (
                                <span className="px-2 py-0.5 rounded-full bg-ps-muted text-ps-body font-medium">s.194A</span>
                              ) : (
                                <span className="text-ps-hint">No</span>
                              )}
                            </td>
                            <td className="px-4 py-3">
                              <FDStatusBadge status={fd.status} />
                            </td>
                          </tr>
                        );
                      })}

                      <NoMatchRow list={fdList} span={12} />
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        </>
      )}

      {/* ================================================================== */}
      {/* MODAL: Add Loan                                                       */}
      {/* ================================================================== */}
      {scheduleOf && (
        <LoanScheduleDialog loan={scheduleOf} mayWrite={can("accounting", "write")} onClose={() => setScheduleOf(null)} onChanged={() => { void loadData(); }} />
      )}
      {showAddLoan && (
        <Modal title="Add Loan" maxWidthClass="max-w-lg" onClose={() => { if (!actionInFlight) { setShowAddLoan(false); resetLoanForm(); } }}
          footer={<>
            <button disabled={actionInFlight} onClick={() => { setShowAddLoan(false); resetLoanForm(); }} className="px-4 py-2 text-sm font-medium text-ps-body bg-ps-muted rounded-lg hover:bg-white/[0.08]">Cancel</button>
            <Button variant="plain" size="none" onClick={handleAddLoan} disabled={actionInFlight} className="px-4 py-2 text-sm font-medium text-brand-dark bg-gold rounded-lg hover:bg-gold-hover disabled:opacity-50">
              {loanSaving ? "Saving…" : "Add Loan"}
            </Button>
          </>}>
            <div className="space-y-4">
              {!clientId && (
                <Field label="Client" required>
                  <div className="w-full">
                    <ClientLookup
                      clients={clients}
                      value={loanForm.client_id}
                      onChange={(id) => setLoanForm({ ...loanForm, client_id: id })}
                      ariaLabel="Client"
                      placeholder="Select client…"
                    />
                  </div>
                </Field>
              )}
              <Field label="Loan Type" required>
                <select value={loanForm.loan_type} onChange={(e) => setLoanForm({ ...loanForm, loan_type: e.target.value as LoanType })} className={inputCls}>
                  {Object.entries(LOAN_TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </Field>
              <Field label="Lender Name" required>
                <input type="text" placeholder="e.g. HDFC Bank" value={loanForm.lender_name} onChange={(e) => setLoanForm({ ...loanForm, lender_name: e.target.value })} className={inputCls} />
              </Field>
              <Field label="Account Number" optional>
                <input type="text" placeholder="Loan account number" value={loanForm.account_number} onChange={(e) => setLoanForm({ ...loanForm, account_number: e.target.value })} className={inputCls} />
              </Field>
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <Field label="Principal Amount (₹)" required>
                  <input type="number" min="0" step="0.01" placeholder="0.00" value={loanForm.principal} onChange={(e) => setLoanForm({ ...loanForm, principal: e.target.value })} className={inputCls} />
                </Field>
                <Field label="Outstanding Amount (₹)" required>
                  <input type="number" min="0" step="0.01" placeholder="0.00" value={loanForm.outstanding} onChange={(e) => setLoanForm({ ...loanForm, outstanding: e.target.value })} className={inputCls} />
                </Field>
              </div>
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <Field label="Interest Rate (% p.a.)" required>
                  <input type="number" min="0" step="0.01" placeholder="e.g. 10.5" value={loanForm.interest_rate} onChange={(e) => setLoanForm({ ...loanForm, interest_rate: e.target.value })} className={inputCls} />
                </Field>
                <Field label="EMI Amount (₹)" optional>
                  <input type="number" min="0" step="0.01" placeholder="0.00" value={loanForm.emi} onChange={(e) => setLoanForm({ ...loanForm, emi: e.target.value })} className={inputCls} />
                </Field>
              </div>
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <Field label="Disbursement Date" required>
                  <DateInput aria-label="Disbursement date" value={loanForm.disbursement_date} onChange={(v) => setLoanForm({ ...loanForm, disbursement_date: v })} onStateChange={loanDates.watch("disbursed", "Disbursement date")} className={inputCls} />
                </Field>
                <Field label="Maturity Date" optional>
                  <DateInput aria-label="Loan maturity date" anchor={loanForm.disbursement_date || null} notBefore={loanForm.disbursement_date || null} value={loanForm.maturity_date} onChange={(v) => setLoanForm({ ...loanForm, maturity_date: v })} onStateChange={loanDates.watch("loan-maturity", "Maturity date")} className={inputCls} />
                </Field>
              </div>
              <Field label="Notes" optional>
                <textarea rows={2} placeholder="Any additional notes…" value={loanForm.notes} onChange={(e) => setLoanForm({ ...loanForm, notes: e.target.value })} className={inputCls} />
              </Field>
              {loanError && <Callout tone="problem">{loanError}</Callout>}
            </div>
        </Modal>
      )}

      {/* ================================================================== */}
      {/* MODAL: Add FD                                                         */}
      {/* ================================================================== */}
      {showAddFD && (
        <Modal title="Add Fixed Deposit" maxWidthClass="max-w-lg" onClose={() => { if (!actionInFlight) { setShowAddFD(false); resetFDForm(); } }}
          footer={<>
            <button disabled={actionInFlight} onClick={() => { setShowAddFD(false); resetFDForm(); }} className="px-4 py-2 text-sm font-medium text-ps-body bg-ps-muted rounded-lg hover:bg-white/[0.08]">Cancel</button>
            <Button variant="plain" size="none" onClick={handleAddFD} disabled={actionInFlight} className="px-4 py-2 text-sm font-medium text-brand-dark bg-gold rounded-lg hover:bg-gold-hover disabled:opacity-50">
              {fdSaving ? "Saving…" : "Add FD"}
            </Button>
          </>}>
            <div className="space-y-4">
              {!clientId && (
                <Field label="Client" required>
                  <div className="w-full">
                    <ClientLookup
                      clients={clients}
                      value={fdForm.client_id}
                      onChange={(id) => setFDForm({ ...fdForm, client_id: id })}
                      ariaLabel="Client"
                      placeholder="Select client…"
                    />
                  </div>
                </Field>
              )}
              <Field label="Bank Name" required>
                <input type="text" placeholder="e.g. State Bank of India" value={fdForm.bank_name} onChange={(e) => setFDForm({ ...fdForm, bank_name: e.target.value })} className={inputCls} />
              </Field>
              <Field label="FD Number" optional>
                <input type="text" placeholder="FD receipt/account number" value={fdForm.fd_number} onChange={(e) => setFDForm({ ...fdForm, fd_number: e.target.value })} className={inputCls} />
              </Field>
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <Field label="Principal (₹)" required>
                  <input type="number" min="0" step="0.01" placeholder="0.00" value={fdForm.principal} onChange={(e) => setFDForm({ ...fdForm, principal: e.target.value })} className={inputCls} />
                </Field>
                <Field label="Interest Rate (% p.a.)" required>
                  <input type="number" min="0" step="0.01" placeholder="e.g. 7.0" value={fdForm.interest_rate} onChange={(e) => setFDForm({ ...fdForm, interest_rate: e.target.value })} className={inputCls} />
                </Field>
              </div>
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <Field label="Start Date" required>
                  <DateInput aria-label="Fixed deposit start date" value={fdForm.start_date} onChange={(v) => setFDForm({ ...fdForm, start_date: v })} onStateChange={fdDates.watch("fd-start", "Start date")} className={inputCls} />
                </Field>
                <Field label="Maturity Date" required>
                  <DateInput aria-label="Fixed deposit maturity date" anchor={fdForm.start_date || null} notBefore={fdForm.start_date || null} value={fdForm.maturity_date} onChange={(v) => setFDForm({ ...fdForm, maturity_date: v })} onStateChange={fdDates.watch("fd-maturity", "Maturity date")} className={inputCls} />
                </Field>
              </div>

              <Field label="Maturity amount per the deposit receipt (₹)" optional>
                <input
                  type="text"
                  inputMode="decimal"
                  placeholder="e.g. 107186.50"
                  value={fdForm.maturity_receipt}
                  onChange={(e) => setFDForm({ ...fdForm, maturity_receipt: e.target.value })}
                  className={inputCls}
                />
              </Field>

              {fdForm.maturity_receipt.trim() === "" && (
                <DepositTerms form={fdForm} onChange={(part) => setFDForm((f) => ({ ...f, ...part }))} principalPaise={paiseFromRupeeInput(fdForm.principal)}
                  rateBps={bpsFromPercentInput(fdForm.interest_rate.replace(/[\s%]/g, ""))} startDate={fdForm.start_date} maturityDate={fdForm.maturity_date} />
              )}

              <div className="flex gap-4">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={fdForm.is_auto_renewed}
                    onChange={(e) => setFDForm({ ...fdForm, is_auto_renewed: e.target.checked })}
                    className="rounded"
                  />
                  <span className="text-xs font-medium text-ps-body">Auto Renewal</span>
                </label>
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={fdForm.tds_applicable}
                    onChange={(e) => setFDForm({ ...fdForm, tds_applicable: e.target.checked })}
                    className="rounded"
                  />
                  <span className="text-xs font-medium text-ps-body">TDS Applicable (s.194A)</span>
                </label>
              </div>
              {fdForm.tds_applicable && (
                <p className="text-3xs text-state-attention bg-state-attention-surface px-3 py-2 rounded-lg">
                  {/* TDS on FD interest per IT Act Section 194A (the limit is the TDS engine's, not this screen's) */}
                  IT Act Section 194A — TDS is deducted on FD interest once it crosses the limit for the year, which depends on who pays and who is paid. TDS rate: 10% (20% if PAN not furnished).
                </p>
              )}
              <Field label="Notes" optional>
                <textarea rows={2} placeholder="Any additional notes…" value={fdForm.notes} onChange={(e) => setFDForm({ ...fdForm, notes: e.target.value })} className={inputCls} />
              </Field>
              {fdError && <Callout tone="problem">{fdError}</Callout>}
            </div>
        </Modal>
      )}
    </div>
  );
}

// ─── Sub-components ────────────────────────────────────────────────────────────

function SummaryCard({
  icon,
  iconBg,
  label,
  value,
  sub,
}: {
  icon: React.ReactNode;
  iconBg: string;
  label: string;
  value: string;
  sub: string;
}) {
  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
      <div className="flex items-center gap-2 mb-3">
        <div className={`w-8 h-8 rounded-lg ${iconBg} flex items-center justify-center`}>{icon}</div>
        <span className="text-xs text-ps-label">{label}</span>
      </div>
      <p className="text-lg font-semibold text-ps-ink">{value}</p>
      <p className="text-xs text-ps-hint mt-0.5">{sub}</p>
    </div>
  );
}

function LoanStatusBadge({ status }: { status: LoanStatus }) {
  const styles: Record<LoanStatus, string> = {
    active: "bg-state-ready-surface text-state-ready",
    overdue: "bg-state-problem-surface text-state-problem",
    closed: "bg-ps-muted text-ps-label",
  };
  return (
    <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${styles[status]}`}>
      {status.charAt(0).toUpperCase() + status.slice(1)}
    </span>
  );
}

function FDStatusBadge({ status }: { status: FDStatus }) {
  const styles: Record<FDStatus, string> = {
    active: "bg-state-ready-surface text-state-ready",
    matured: "bg-state-done-surface text-state-done",
    broken: "bg-state-problem-surface text-state-problem",
  };
  return (
    <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${styles[status]}`}>
      {status.charAt(0).toUpperCase() + status.slice(1)}
    </span>
  );
}

// A label that WRAPS its control names it. This used to draw the label BESIDE the control (no htmlFor, no id), so none of the fourteen controls
// in the two forms had a name. It is called `Field` because that is the name the form-control ratchet (scripts/formControlNames.ts) recognises
// for a same-file helper whose body puts {children} inside a <label>.
function Field({
  label,
  required,
  optional,
  children,
}: {
  label: string;
  required?: boolean;
  optional?: boolean;
  children: React.ReactNode;
}) {
  return (
    <label className="block">
      <span className="block text-xs font-medium text-ps-body mb-1.5">
        {label}
        {required && <span className="text-state-problem ml-0.5">*</span>}
        {optional && <span className="text-ps-hint font-normal ml-1">(optional)</span>}
      </span>
      {children}
    </label>
  );
}

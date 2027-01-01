"use client";

import dynamic from "next/dynamic";
import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useFirstRead } from "@/lib/loading/firstRead";
import { useSearchParams } from "next/navigation";
import { Users, CalendarDays, Receipt, Plus, Play, FileText, TrendingUp, IndianRupee, Download, Upload, CreditCard, Settings, Scale, History, Mail } from "lucide-react";
import { cn } from "@/lib/utils";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import Link from "next/link";
import { openedForHref } from "@/lib/payroll/openedFor";
import { openedAt } from "@/lib/accounting/sourceDocument";
import CsvImportModal from "@/components/LazyCsvImportModal";
import { HowThisScreenWorks } from "@/components/help/HelpProvider";
import { PortalInvites } from "@/components/payroll/PortalInvites";
import type { ImportRow } from "@/components/CsvImportModal";
import { EMPLOYEE_IMPORT_COLUMNS } from "@/lib/imports/mappers";
import { employeeImportResult } from "@/lib/payroll/employeeImportResult";
import { downloadCsv } from "@/components/ui/data-table";
import { toCsv } from "@/lib/table/process";
import { api } from "@/lib/api";
import type { ApiResp } from "@/lib/api";
import { financialYearOfMonth } from "@/lib/dates/periods";
import { runsInFinancialYear } from "@/lib/payroll/runsInYear";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
 import EmployeeDrawer from "@/components/payroll/EmployeeDrawer";
import RecordedSettlementDialog from "@/components/payroll/RecordedSettlement";
import { useAuth, usePermissions } from "@/lib/auth/AuthContext";
import { StaffLinksPanel } from "@/components/payroll/StaffLinksPanel";
import { useStaffLinks } from "@/lib/payroll/useStaffLinks";
import { MetricCardSkeleton, StatementSkeleton, TransactionListSkeleton, TableSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { formatMonthYear } from "@/lib/dates/format";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { SummaryRow, PayrollTile } from "@/components/payroll/figures";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { statusWords } from "@/lib/text/statusWords";
import type { PayrollRun } from "@/components/payroll/payrollShared";
import type { Employee } from "@/components/payroll/shared";
import { StatusBadge, apiFetch, fmt } from "@/components/payroll/payrollShared";
import { SalaryStructuresTab } from "@/components/payroll/SalaryStructuresTab";
import { LazyAddEmployeeModal } from "@/components/payroll/LazyAddEmployeeModal";

// Each is loaded only when it is opened (POST-A-133): it was part of the page's first load, whichever of them a person came for.
const StatutoryHandoff = dynamic(() => import("@/components/payroll/StatutoryHandoff"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the files"><SkeletonText lines={4} /></LoadingRegion>,
});
const OtherEmployerSalaryPanel = dynamic(() => import("@/components/payroll/OtherEmployerSalary").then((m) => m.OtherEmployerSalaryPanel), {
  ssr: false, loading: () => <LoadingRegion label="Opening other employers"><SkeletonText lines={4} /></LoadingRegion>,
});
// Each is loaded only when it is opened (POST-A-133): it was part of the page's first load, whichever of them a person came for.
const BonusRegisterTab = dynamic(() => import("@/components/payroll/BonusRegister").then((m) => m.BonusRegisterTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the bonus register"><SkeletonText lines={4} /></LoadingRegion>,
});
const OpeningPositionsTab = dynamic(() => import("@/components/payroll/OpeningPositions").then((m) => m.OpeningPositionsTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the opening positions"><SkeletonText lines={4} /></LoadingRegion>,
});
/** Every tab but Inputs, which the screen opens on, loads when it is opened (POST-A-133): one whose code is on its way says so. */
const RunsTab = dynamic(() => import("@/components/payroll/RunsTab").then((m) => m.RunsTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the register"><SkeletonText lines={4} /></LoadingRegion>,
});
const ClientLeaveTab = dynamic(() => import("@/components/payroll/ClientLeaveTab").then((m) => m.ClientLeaveTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the leave record"><SkeletonText lines={4} /></LoadingRegion>,
});
const ClientClaimsTab = dynamic(() => import("@/components/payroll/ClientClaimsTab").then((m) => m.ClientClaimsTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the expense claims"><SkeletonText lines={4} /></LoadingRegion>,
});
const ReleaseTab = dynamic(() => import("@/components/payroll/ReleaseTab").then((m) => m.ReleaseTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the release"><SkeletonText lines={4} /></LoadingRegion>,
});
const OutputsTab = dynamic(() => import("@/components/payroll/OutputsTab").then((m) => m.OutputsTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the outputs"><SkeletonText lines={4} /></LoadingRegion>,
});
const StatutoryIdentityTab = dynamic(() => import("@/components/payroll/StatutoryIdentityTab").then((m) => m.StatutoryIdentityTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the statutory numbers"><SkeletonText lines={4} /></LoadingRegion>,
});

/** THE CLIENT MONTH, IN FOUR VERBS (docs/architecture/10-payroll.md).
 *
 *  The tabs used to name NOUNS — Employees, Salary Structures, Payroll Runs,
 *  Statutory, Reports — which describe the tables behind them rather than the
 *  job in front of them. A CA on the 3rd is not looking for "Payroll Runs";
 *  they are closing inputs, approving a register, releasing it, and handing the
 *  outputs over. Four verbs, in the order the month is actually done.
 *
 *  `setup` is deliberately NOT a verb and sits after them: the client's
 *  statutory registrations are a fact about the client, not a step in a month.
 */
type Tab = "inputs" | "leave" | "claims" | "register" | "release" | "outputs" | "file" | "bonus" | "opening" | "setup";

// ─── Dashboard Tab ────────────────────────────────────────────────────────────

function DashboardTab({ clientId }: { clientId: string }) {
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [loading, setLoading] = useState(true);
  // M17: a failed Supabase read must not fall through to ₹0 stat cards /
  // "No payroll runs yet" — that is indistinguishable from a client that
  // genuinely has no payroll. Track the failure and surface a retry instead.
  const [loadFailed, setLoadFailed] = useState(false);
  // WHY it failed, in the server's own words (a refusal for a person blocked from payroll, for instance).
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    setLoadError(null);
    // Asked of the server (POST-A-010): the client's runs (newest month first) and its active employees (by name), read in
    // pages of its own and after the Payroll permission and the client assignment. They were direct reads to spare a
    // cold-start hit; the rest of this workspace calls the API on the same page, and the control belongs in one place.
    try {
      const [r, e] = await Promise.all([
        api.payroll.listRuns(clientId) as Promise<ApiResp<PayrollRun[]>>,
        api.payroll.listEmployees(clientId) as Promise<ApiResp<Employee[]>>,
      ]);
      if (!r?.success || !Array.isArray(r.data) || !e?.success || !Array.isArray(e.data)) {
        setLoadFailed(true);
        setLoadError((!r?.success ? r?.error : null) ?? (!e?.success ? e?.error : null) ?? null);
        return;
      }
      setRuns(arrayOrEmpty<PayrollRun>(r.data));
      setEmployees(arrayOrEmpty<Employee>(e.data));
    } catch (err) {
      setLoadFailed(true);
      setLoadError(err instanceof Error && err.message ? err.message : null);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  if (loading) return (
    <LoadingRegion label="Loading payroll" className="p-4 sm:p-6 space-y-3">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {[...Array(4)].map((_, i) => <MetricCardSkeleton key={i} />)}
      </div>
      <StatementSkeleton sections={1} rowsPerSection={3} />
      <TransactionListSkeleton rows={6} />
    </LoadingRegion>
  );

  if (loadFailed) return (
    <div className="p-5">
      <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
        <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load the payroll dashboard — {loadError ?? "the request failed or timed out."}</p>
        <button onClick={() => load()} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
      </div>
    </div>
  );

  const latest = runs[0], thisYear = financialYearOfMonth(null);   // the card counts this financial year's runs (POST-A-686)

  return (
    <div className="p-5 space-y-5">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <PayrollTile icon={<Users size={14} className="text-brand" />} label="Active Employees" value={employees.length} />
        <PayrollTile icon={<IndianRupee size={14} className="text-brand" />} label="Last Month Gross" value={latest ? fmt(latest.total_gross_paise) : "—"} />
        <PayrollTile icon={<CreditCard size={14} className="text-brand" />} label="Last Month Net" value={latest ? fmt(latest.total_net_paise) : "—"} />
        <PayrollTile icon={<FileText size={14} className="text-brand" />} label={`Runs in FY ${thisYear}`} value={runsInFinancialYear(runs, thisYear)} />
      </div>

      {latest && (
        <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <p className="text-2xs font-semibold uppercase tracking-widest text-ps-hint mb-3">Latest Run — {formatMonthYear(latest.month)}</p>
          <div className="grid grid-cols-3 gap-4 max-sm:grid-cols-1">
            <SummaryRow label="Gross Payroll" value={fmt(latest.total_gross_paise)} />
            <SummaryRow label="PF (both sides)" value={fmt(latest.total_pf_paise)} />
            <SummaryRow label="TDS (24Q)" value={fmt(latest.total_tds_paise)} />
          </div>
          <div className="mt-3 flex items-center gap-2">
            <StatusBadge status={latest.status} />
            <span className="text-2xs text-ps-hint">{latest.headcount} employees</span>
          </div>
        </div>
      )}

      <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
        <p className="text-2xs font-semibold uppercase tracking-widest text-ps-hint mb-3">Payroll History</p>
        {runs.length === 0 ? (
          <EmptyState
            icon={<Play size={28} />}
            className="py-8"
            title="No payroll runs yet"
            description="A month is paid by creating a run on the Register tab, which computes pay for the employees entered under Inputs."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["payroll", "write"]} icon={<Play size={14} />} label="Go to Register"
                  href={`/clients/${clientId}/payroll?tab=register`} />
              </EmptyStateActions>
            }
          />
        ) : (
          <div className="space-y-2">
            {runs.slice(0, 6).map(r => (
              <div key={r.id} className="flex items-center justify-between py-2 border-b border-ps-border last:border-0">
                <div>
                  <p className="text-sm font-medium text-ps-ink">{formatMonthYear(r.month)}</p>
                  <p className="text-2xs text-ps-hint">{r.headcount} employees</p>
                </div>
                <div className="text-right">
                  <p className="text-sm font-semibold text-ps-ink">{fmt(r.total_gross_paise)}</p>
                  <StatusBadge status={r.status} />
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ─── Employees Tab ────────────────────────────────────────────────────────────

const EMPLOYEE_EXPORT_COLUMNS: { key: string; header: string; accessor: (row: Employee) => unknown }[] = [
  { key: "name", header: "Name", accessor: (e) => e.name },
  { key: "pan", header: "PAN", accessor: (e) => e.pan ?? "" },
  { key: "designation", header: "Designation", accessor: (e) => e.designation ?? "" },
  { key: "department", header: "Department", accessor: (e) => e.department ?? "" },
  { key: "basic", header: "Basic Salary (₹)", accessor: (e) => (e.basic_paise / 100).toFixed(2) },
  { key: "hra_percent", header: "HRA %", accessor: (e) => e.hra_percent },
  { key: "pf_applicable", header: "PF Applicable", accessor: (e) => (e.pf_applicable ? "Yes" : "No") },
  { key: "esi_applicable", header: "ESI Applicable", accessor: (e) => (e.esi_applicable ? "Yes" : "No") },
  { key: "pt_state", header: "PT State", accessor: (e) => e.pt_state ?? "" },
  { key: "pt_applicable", header: "PT Applicable", accessor: (e) => (e.pt_applicable ? "Yes" : "No") },
  { key: "status", header: "Status", accessor: (e) => e.status },
];

// firmId is gone from the signature with the POST that used it: the server
// takes the firm off the caller's token, and passing it from the browser was
// always a value the backend ignored.
function EmployeesTab({ clientId }: { clientId: string }) {
  const [employees, setEmployees] = useState<Employee[]>([]);
  // The skeleton for the first read of this client only (POST-A-400): the employee drawer records a change (a settlement,
  // a status) and asks for this read again (`onChanged={load}`), and a read that replaced the tab unmounted the drawer.
  const { loading, reader: firstRead } = useFirstRead(clientId);
  // POST-A-540. On the practice's OWN payroll, a Partner is shown each employee beside their team sign-in (the two are linked,
  // never merged). `client.is_internal` is the shell's answer for the client that is open; the server refuses the reads to
  // anybody who is not a Partner whatever this tab does.
  const { client: openClient } = useClientNav();
  const { userRole } = useAuth();
  const { links: staffLinks, reload: reloadStaffLinks } = useStaffLinks(openClient?.is_internal === true && userRole === "Partner");
  /** The name on the team sign-in an employee is linked to, where the list of sign-ins was read and holds them. */
  const teamSignIn = (staffUserId?: string | null): string | null =>
    (staffUserId && staffLinks.state === "ready" ? staffLinks.members.find((m) => m.id === staffUserId)?.full_name : null) ?? null;
  const [showAdd, setShowAdd] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [showInvites, setShowInvites] = useState(false);
  // AddEmployeeModal shows the client as a fixed label when `lockedClientId`
  // is set and reads the NAME out of this list. One entry is all it needs, and
  // building it here leaves the modal's own contract unchanged rather than
  // teaching it a second way to be told who the client is. This tab is only
  // ever mounted inside one client's workspace, so there is no second row to
  // offer and no picker to render.
  const clientsForModal = useMemo(
    () => [{ id: clientId, client_name: "This client" }],
    [clientId]);
  // M17: distinguish a failed roster fetch from a client with no employees.
  const [loadFailed, setLoadFailed] = useState(false);
  // PAY-11. The roster used to render seven read-only cells and no row action,
  // so an employee could be created and paid and nothing else — six finished
  // backend capabilities, including the leaver's settlement, had no way in.
  const [openEmployee, setOpenEmployee] = useState<Employee | null>(null);
  const [editing, setEditing] = useState<Employee | null>(null);
  const { can } = usePermissions();

  const load = useCallback(async () => {
    const read = firstRead.begin();
    setLoadFailed(false);
    try {
      const res = await apiFetch<Employee[]>(`/api/payroll/employees?client_id=${clientId}`);
      if (!firstRead.isLatest(read)) return;   // a later read has been asked for: its answer is the one to show
      if (!res || (res as { success?: boolean }).success === false) { firstRead.failed(read); setLoadFailed(true); return; }
      setEmployees(res.data || []);
      firstRead.landed(read);
    } catch {
      if (!firstRead.isLatest(read)) return;
      firstRead.failed(read);
      setLoadFailed(true);
    } finally {
      firstRead.settled(read);
    }
  }, [clientId, firstRead]);

  useEffect(() => { load(); }, [load]);

  /** The whole file, in ONE request, decided by the server.
   *
   *  This used to validate in the browser (`buildEmployees`) and POST
   *  /employees once per row. It accepted PART of a file — thirty-one of fifty
   *  employees landed and there was no list of the nineteen — and re-importing
   *  the corrected file made a second copy of the thirty-one, because nothing
   *  identified an employee across two imports.
   *
   *  Now: whole-file validation, whole-file refusal, and idempotent on
   *  `employee_code` (migration 333), so "fix the spreadsheet and upload it
   *  again" is actually the answer to a refusal.
   */
  async function handleImport(rows: ImportRow[]): Promise<{ imported: number; errors: string[]; skipped?: number; skippedDetail?: string[]; notes?: string[] }> {
    try {
      const res = await api.payroll.importEmployees(clientId, rows);
      await load();
      return employeeImportResult(res?.data);
    } catch (err) {
      // NOTHING was written — the endpoint refuses the file as a whole. The
      // message carries the offending rows; lib/api's errorMessage keeps them.
      return { imported: 0, errors: [err instanceof Error ? err.message : "Import failed"] };
    }
  }

  // `addEmployee` lived here and is gone with the form it saved (PAY-13). It
  // POSTed to /api/payroll/employees over `apiFetch` with `firm_id` in the
  // BODY -- which the server takes off the token anyway -- and its payload
  // could carry no PAN, UAN, ESIC number, joining date or bank detail, because
  // the form above it had no boxes for them. AddEmployeeModal saves through
  // `api.payroll.createEmployee` with the full set.

  const list = useList(employees, {
    name: (e) => e.name,
    designation: (e) => e.designation,
    department: (e) => e.department,
    basic: (e) => e.basic_paise,
    pf: (e) => (e.pf_applicable ? 1 : 0),
    esi: (e) => (e.esi_applicable ? 1 : 0),
    status: (e) => e.status,
  });
  if (loading) return <div className="p-4 sm:p-6"><TableSkeleton cols={7} rows={5} /></div>;

  if (loadFailed) return (
    <div className="p-4 sm:p-6">
      <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
        <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load employees — the request failed or timed out.</p>
        <button onClick={() => load()} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
      </div>
    </div>
  );

  return (
    <div className="p-5 space-y-4">
      <div className="flex items-center justify-between max-md:flex-wrap max-md:gap-2">
        <p className="text-sm font-semibold text-ps-ink">{employees.length} active employees</p>
        <div className="flex gap-2 max-md:flex-wrap">
          <button onClick={() => setShowImport(true)} className="flex items-center gap-1.5 px-3 py-1.5 border border-ps-border text-ps-label text-xs font-medium rounded-lg hover:bg-ps-muted transition-colors">
            <Upload size={13} /> Import
          </button>
          <button onClick={() => downloadCsv("employees.csv", toCsv(employees, EMPLOYEE_EXPORT_COLUMNS))} disabled={employees.length === 0} className="flex items-center gap-1.5 px-3 py-1.5 border border-ps-border text-ps-label text-xs font-medium rounded-lg hover:bg-ps-muted transition-colors disabled:opacity-50">
            <Download size={13} /> Export
          </button>
          {can("payroll", "write") && (
            <button onClick={() => setShowInvites(true)} disabled={employees.length === 0} className="flex items-center gap-1.5 px-3 py-1.5 border border-ps-border text-ps-label text-xs font-medium rounded-lg hover:bg-ps-muted transition-colors disabled:opacity-40">
              <Mail size={13} /> Invite to portal
            </button>
          )}
          <button onClick={() => setShowAdd(!showAdd)} className="flex items-center gap-1.5 px-3 py-1.5 bg-gold text-brand-dark text-xs font-medium rounded-lg hover:bg-gold-hover transition-colors">
            <Plus size={13} /> Add Employee
          </button>
        </div>
      </div>

      {showInvites && <PortalInvites clientId={clientId} onClose={() => setShowInvites(false)} />}
      {showImport && (
        <CsvImportModal
          title="Import Employees"
          columns={EMPLOYEE_IMPORT_COLUMNS}
          templateFilename="employees-template.csv"
          onImport={handleImport}
          onClose={() => setShowImport(false)}
        />
      )}

      {/* PAY-13. THIS WAS A SECOND EMPLOYEE FORM and the two disagreed about
          what an employee is. It held employee code, date of birth and Aadhaar
          and NOT pan, uan, esi_number, joining_date, gender, da_percent or any
          bank detail — so an employee added here could not be filed for at all
          (`domain/payroll/ecr.py` REFUSES a member with no twelve-digit UAN),
          withheld at s.206AA's 20% floor for want of a PAN, and had their pay
          annualised as a full year's for want of a joining date.

          `AddEmployeeModal` is now the only employee form in the product and
          carries the union, so the Aadhaar last-4 rule and the employee code
          reach BOTH surfaces. `lockedClientId` shows this client as a fixed
          label rather than hiding the field: a form that does not say which
          client it is adding to is how an employee lands on the wrong one. */}
      {showAdd && (
        <LazyAddEmployeeModal
          clients={clientsForModal}
          lockedClientId={clientId}
          onClose={() => setShowAdd(false)}
          onSaved={() => { setShowAdd(false); load(); reloadStaffLinks(); }}
        />
      )}
      {/* The same form on somebody already on the payroll (POST-A-996): the drawer's Profile holds the pay and the identifiers and not the
          State they work in, which a finding on a run sends the person here to record. */}
      {editing && (
        <LazyAddEmployeeModal
          clients={clientsForModal}
          lockedClientId={clientId}
          employee={editing}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); load(); }}
        />
      )}

      <StaffLinksPanel links={staffLinks} side="payroll" onChanged={() => { void load(); reloadStaffLinks(); }} />

      <div className="bg-white rounded-xl border border-ps-border overflow-x-auto shadow-sm">
        <ListSearch list={list} label="Search the employees" of={clientId} file={false} />
        <table className="w-full text-sm ps-cards">
          <thead>
            <tr className="border-b border-ps-border bg-ps-bg">
              {([["name", "Name"], ["designation", "Designation"], ["department", "Department"], ["basic", "Basic"], ["pf", "PF"], ["esi", "ESI"], ["status", "Status"]] as const).map(([k, h]) => (
                <SortTh key={k} list={list} by={k} className="px-4 py-2.5 text-left text-3xs font-semibold uppercase tracking-wider text-ps-label">{h}</SortTh>
              ))}
              <th />
            </tr>
          </thead>
          <tbody className="divide-y divide-ps-border">
            {employees.length === 0 ? (
              <tr><td colSpan={8}>
                <EmptyState
                  icon={<Users size={28} />}
                  className="py-10"
                  title="No employees yet"
                  description="Add the people this client pays. Their PAN, UAN and joining date are what TDS, the PF return and a part-year salary are worked from later."
                  action={
                    <EmptyStateActions>
                      <EmptyStateAction requires={["payroll", "write"]} icon={<Plus size={14} />} label="Add Employee"
                        onClick={() => setShowAdd(true)} />
                      <EmptyStateAction requires={["payroll", "write"]} variant="secondary" icon={<Upload size={14} />} label="Import from CSV"
                        onClick={() => setShowImport(true)} />
                    </EmptyStateActions>
                  }
                />
              </td></tr>
            ) : list.rows.map(e => (
              <tr key={e.id} className="hover:bg-ps-bg transition-colors">
                <td data-card="title" className="px-4 py-3 font-medium text-ps-ink">
                  {e.name}
                  {teamSignIn(e.staff_user_id) && (
                    <span data-team-sign-in className="block text-2xs font-normal text-ps-hint">Team sign-in: {teamSignIn(e.staff_user_id)}</span>
                  )}
                </td>
                <td data-label="Designation" className="px-4 py-3 text-ps-label">{e.designation || "—"}</td>
                <td data-label="Department" className="px-4 py-3 text-ps-label">{e.department || "—"}</td>
                <td data-label="Basic" className="px-4 py-3 font-mono text-ps-ink">{fmt(e.basic_paise)}</td>
                <td data-label="PF" className="px-4 py-3">{e.pf_applicable ? <span className="text-3xs px-1.5 py-0.5 bg-state-ready-surface text-state-ready rounded">Yes</span> : <span className="text-3xs text-ps-hint">No</span>}</td>
                <td data-label="ESI" className="px-4 py-3">{e.esi_applicable ? <span className="text-3xs px-1.5 py-0.5 bg-state-ready-surface text-state-ready rounded">Yes</span> : <span className="text-3xs text-ps-hint">No</span>}</td>
                <td data-label="Status" className="px-4 py-3"><span className={cn("text-3xs px-1.5 py-0.5 rounded font-medium", e.status === "active" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem")}>{statusWords(e.status)}</span></td>
                <td data-card="actions" className="px-4 py-3 text-right whitespace-nowrap">
                  {can("payroll", "write") && (
                    <button onClick={() => setEditing(e)} aria-label={`Edit ${e.name}`}
                      className="mr-1.5 text-2xs px-2 py-1 border border-ps-border rounded-lg text-ps-body hover:bg-ps-muted">
                      Edit
                    </button>
                  )}
                  <button onClick={() => setOpenEmployee(e)}
                    className="text-2xs px-2 py-1 border border-ps-border rounded-lg text-ps-body hover:bg-ps-muted">
                    Open
                  </button>
                </td>
              </tr>
            ))}

            <NoMatchRow list={list} span={8} />
          </tbody>
        </table>
      </div>

      {openEmployee && (
        <EmployeeDrawer
          // The row as the latest read has it (POST-A-400): the drawer stays drawn through the reload it asks for, so the
          // heading (name, status) follows a profile save or a settlement instead of keeping the row it was opened on.
          employee={employees.find((e) => e.id === openEmployee.id) ?? openEmployee}
          clientId={clientId}
          // Recording a settlement posts an immutable journal and closes the
          // employee, so it needs payroll:finalize — the same tier that
          // finalises a run. The button is ABSENT rather than disabled for
          // anyone else; a disabled control invites the question.
          canFinalize={can("payroll", "finalize")}
          onClose={() => setOpenEmployee(null)}
          onChanged={load}
        />
      )}
    </div>
  );
}

// ─── Payroll switch (migration 332) ──────────────────────────────────────────

/** Whether this firm runs payroll for this client, and — for whoever may
 *  change that — the one control that does.
 *
 *  THIS IS WHERE THE SWITCH HAS TO LIVE. The only other one is on the firm
 *  rail's One-time Earnings tab, whose client picker lists clients that
 *  already have an EMPLOYEE — and POST /employees refuses until payroll is
 *  switched on. So a client with no employees could never be switched on from
 *  any screen: a deadlock, not an inconvenience. This page opens for every
 *  client, which is why the backend's "not switched on" refusal and the firm
 *  hub both point here.
 *
 *  THE STATE IS THE SERVER'S, from GET /client-states, and a client that
 *  endpoint does not list is OFF — the same rule assert_payroll_enabled
 *  applies ("no row means not enabled"). A read that FAILED is a third state
 *  and says so: reporting it as "off" would send a CA looking for a Partner
 *  to switch on something that may already be on.
 *
 *  WHO SEES THE BUTTON is `can("payroll", "enable")` — the caller's resolved
 *  permission, per person since migration 403, and exactly what rbac() will
 *  decide on the PUT (Partner-only by role). A role check would offer the
 *  button to a Partner whose access has been narrowed and hide it from anyone
 *  granted it. Everyone else is told who can. A refusal is still reported as
 *  itself, never as "payroll is off". */
function PayrollEnablementLine({ clientId }: { clientId: string }) {
  const { can, resolved } = usePermissions();
  const mayEnable = can("payroll", "enable");
  /** null while unknown — not yet read, or the read failed. */
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [readError, setReadError] = useState<string | null>(null);
  const [enableSaving, setEnableSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  // A client switch in the workspace changes clientId without remounting, so
  // an answer that arrives for the previous client must not land on this one.
  const asked = useRef(clientId);

  const load = useCallback(async () => {
    if (!clientId) return;
    asked.current = clientId;
    setEnabled(null);
    setReadError(null);
    setMsg(null);
    try {
      const res = await api.payroll.payrollClientStates(undefined, clientId) as {
        success?: boolean; error?: string | null; data?: unknown;
      };
      if (asked.current !== clientId) return;
      if (res?.success === false) throw new Error(res.error || "the server refused the read");
      const payload = objectOrNull<{ clients?: unknown }>(res?.data);
      // A payload with no client LIST is a failed read, not an empty one: an
      // empty list would make every client "off", which is the false answer
      // this line exists to stop giving.
      if (!payload || !Array.isArray(payload.clients)) {
        throw new Error("the answer carried no client list");
      }
      const row = arrayOrEmpty<{ client_id?: string; payroll_enabled?: boolean }>(payload.clients)
        .find((c) => c?.client_id === clientId);
      setEnabled(Boolean(row?.payroll_enabled));
    } catch (e) {
      if (asked.current !== clientId) return;
      // Trailing full stop dropped: the sentence around it supplies its own.
      setReadError(e instanceof Error && e.message
        ? e.message.replace(/[.\s]+$/, "") : "the request failed or timed out");
    }
  }, [clientId]);

  useEffect(() => { void load(); }, [load]);

  async function switchOn() {
    setEnableSaving(true);
    setMsg(null);
    try {
      const res = await api.payroll.setPayrollEnabled({ client_id: clientId, enabled: true }) as {
        success?: boolean; error?: string | null; detail?: string;
      };
      if (res?.success === false) {
        // A refusal that came without words is reported as what happened. It used to say "Only a Partner can switch payroll on", a reason
        // nobody had read off the answer, and untrue since the switch is a permission a Partner can tick for somebody else.
        setMsg(res.error || res.detail || "Payroll could not be switched on for this client.");
        return;
      }
      setEnabled(true);
      setMsg("Payroll switched on for this client.");
    } catch (e) {
      // lib/api throws with the server's own sentence, so a 403 from rbac()
      // reads as the permission refusal it is — not as "payroll is off",
      // which would send the CA in a circle.
      setMsg(e instanceof Error ? e.message : "Could not switch payroll on for this client.");
    } finally {
      // In a finally so a thrown request cannot leave the button disabled —
      // scripts/loading-flags.test.ts checks exactly this.
      setEnableSaving(false);
    }
  }

  if (!clientId) return null;

  return (
    <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
      {readError !== null ? (
        <>
          <span className="text-state-problem">
            Couldn&apos;t check whether payroll is switched on for this client: {readError}.
          </span>
          <button onClick={() => void load()}
            className="px-2 py-0.5 border border-ps-border rounded-lg text-ps-body hover:bg-ps-bg">
            Retry
          </button>
        </>
      ) : enabled === null ? (
        <LoadingRegion label="Checking whether payroll is switched on"><SkeletonText lines={3} /></LoadingRegion>
      ) : enabled ? (
        <span className="text-ps-body">Payroll is <strong>on</strong> for this client.</span>
      ) : (
        <>
          <span className="text-ps-body">
            Payroll is <strong>off</strong> for this client — nothing payroll can be
            created for them until it is switched on. Anything already recorded stays readable.
            {resolved && !mayEnable && " Switching it on needs the permission to switch payroll on, which a Partner holds and can give."}
          </span>
          {mayEnable && (
            <Button variant="plain" size="none" onClick={() => switchOn()} disabled={enableSaving}
              className="px-2.5 py-1 rounded-lg bg-gold text-brand-dark font-medium disabled:opacity-50">
              {enableSaving ? "Switching on…" : "Switch on"}
            </Button>
          )}
        </>
      )}
      {msg && <span role="status" className="text-ps-body">{msg}</span>}
    </div>
  );
}

// ─── Main Page ────────────────────────────────────────────────────────────────

export default function PayrollPage() {
  const { clientId, client: openClient } = useClientNav();
  const [tab, setTab] = useState<Tab>("inputs");
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const [openDocTab, setOpenDocTab] = useState<string | null>(null);

  const TABS: { id: Tab; label: string; icon: React.ElementType }[] = [
    { id: "inputs",   label: "Inputs",   icon: Users },
    // LEAVE — balances, requests and what each person brought in (POST-B-154). It reaches pay through the attendance sheet, never by itself.
    { id: "leave",    label: "Leave",    icon: CalendarDays },
    // CLAIMS — what staff spent and claim back, and flexible benefits (POST-B-149). An approved claim is a line of its month's run.
    { id: "claims",   label: "Claims",   icon: Receipt },
    { id: "register", label: "Register", icon: Play },
    { id: "release",  label: "Release",  icon: TrendingUp },
    { id: "outputs",  label: "Outputs",  icon: Download },
    // FILE — the handoff. Separate from Outputs on purpose: Outputs is a shelf
    // ("give me the file"), this is the screen a CA works from with the portal
    // open in the next tab ("what do I type in this box"). Track F, phase F3.
    { id: "file",     label: "File",     icon: Upload },
    // BONUS — annual, not monthly, which is why it is its own tab and not a
    // panel under Outputs: §19 makes it due eight months after the year's
    // close, on a date nothing else in payroll shares.
    { id: "bonus",    label: "Bonus",    icon: Scale },
    // OPENING — what a client that came over part-way through the year had already paid and withheld (POST-A-082).
    { id: "opening",  label: "Opening",  icon: History },
    { id: "setup",    label: "Setup",    icon: Settings },
  ];

  // ACC-22 — a ledger row's drill-through arrives as ?tab=<id>&doc=<uuid>. Both
  // payroll sources (the accrual and the disbursement) stamp the RUN, so the
  // Register tab is where they land. Declared AFTER TABS so the validation
  // reads the screen's own list rather than a second copy of it; read in an
  // effect because this page is part of a static export.
  // Reactive, not mount-only: a same-route drill-through (e.g. from the
  // ledger) changes only the query string and does not remount this page, so
  // reading window.location.search once on mount misses it — the tab stays
  // wherever it was and the address bar disagrees with the screen.
  // useSearchParams() re-renders this effect on every URL change, mount or
  // not, and TABS is still not a dependency: rebuilt every render with the
  // same content, it would otherwise re-run this and undo the reader's own
  // tab click.
  // apex-sales-purchases-09: keyed on the searchParams OBJECT this used to
  // re-run on every unrelated query-string write elsewhere on the page and
  // snap the tab back to whatever ?tab= still said. Keyed on the tab/doc
  // VALUES instead, so it only re-fires when one of those actually changes.
  const tabDeepLinkParams = useSearchParams();
  const tabParam = tabDeepLinkParams.get("tab");
  const docParam = tabDeepLinkParams.get("doc");
  useEffect(() => {
    const { tab: t, doc } = openedAt(tabDeepLinkParams.toString());
    if (t && TABS.some((x) => x.id === t)) setTab(t as Tab);
    setOpenDoc(doc);
    // The tab the document arrived WITH: a run's id rings a row on Register and a settlement's opens on Inputs, so one tab's id
    // must not be read as the other's when the reader moves between tabs.
    setOpenDocTab(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tabParam, docParam]);

  return (
    <div className="flex flex-col h-full bg-ps-bg">
      {/* Header */}
      <div className="bg-white border-b border-ps-border px-5 py-4 shrink-0">
        <PageHeader
          icon={<Users size={16} className="text-brand" />}
          title="Payroll"
          className="mb-3"
        >
          <HowThisScreenWorks />
        </PageHeader>
        <PayrollEnablementLine clientId={clientId} />
        {/* POST-A-534. The firm's own practice is in no list of the firm's clients, so the firm-level payroll screens, whose
            pickers are those lists, could not be opened for it. Each takes `?client=` and offers the practice only when opened
            for it (lib/payroll/openedFor); these links are the way in, and they are shown on the practice's own page alone. */}
        {openClient?.is_internal === true && (
          <p data-own-payroll-screens className="mb-3 text-xs text-ps-label">
            For the firm&apos;s own payroll:{" "}
            <Link className="text-brand hover:underline" href={openedForHref("/payroll/attendance/", clientId)}>Attendance</Link>{" · "}
            <Link className="text-brand hover:underline" href={openedForHref("/payroll/statutory/", clientId)}>Statutory position</Link>{" · "}
            <Link className="text-brand hover:underline" href={openedForHref("/payroll/declarations/", clientId)}>Investment declarations</Link>{" · "}
            <Link className="text-brand hover:underline" href={openedForHref("/payroll/reports/", clientId)}>Reports</Link>
          </p>
        )}
        <div className="ps-tabs flex items-center gap-0.5">
          {TABS.map(t => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={cn(
                "flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg transition-colors",
                tab === t.id ? "bg-brand text-white" : "text-ps-label hover:text-ps-ink hover:bg-ps-muted"
              )}
            >
              <t.icon size={12} />
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-y-auto">
        {/* INPUTS — who is paid this month, and on what terms. The overview
            leads, because a month starts by looking at what changed. */}
        {tab === "inputs" && (
          <div className="space-y-6">
            <DashboardTab clientId={clientId} />
            <EmployeesTab clientId={clientId} />
            <SalaryStructuresTab clientId={clientId} />
          </div>
        )}
        {/* POST-A-096: a ledger row's settlement arrives as ?tab=inputs&doc=<settlement id> and opens the settlement AS RECORDED. The
            leaver's drawer computes a new one, so it is not where the document is. Closing takes the doc off the address too, so a
            reload does not open it again. */}
        {tab === "inputs" && openDoc && openDocTab === "inputs" && (
          <RecordedSettlementDialog clientId={clientId} settlementId={openDoc}
            onClose={() => {
              setOpenDoc(null);
              const q = new URLSearchParams(window.location.search);
              q.delete("doc");
              const qs = q.toString();
              window.history.replaceState(null, "", qs ? `${window.location.pathname}?${qs}` : window.location.pathname);
            }} />
        )}
        {/* REGISTER — compute the month and read it employee by employee. */}
        {tab === "leave"    && <ClientLeaveTab clientId={clientId} />}
        {tab === "claims"   && <ClientClaimsTab clientId={clientId} />}

        {tab === "register" && <RunsTab clientId={clientId} openDoc={openDoc} />}
        {/* RELEASE — lock, pay, and (rarely) reverse. One lifecycle, one place. */}
        {tab === "release"  && <ReleaseTab clientId={clientId} />}
        {/* OUTPUTS — this client-month's shelf, every file server-built. */}
        {tab === "outputs"  && <OutputsTab clientId={clientId} />}
        {/* FILE — every statutory settlement this month raises, in the order
            its portal asks for it. It transmits nothing and asks for no
            credential; see components/payroll/StatutoryHandoff.tsx. */}
        {tab === "file"     && <StatutoryHandoff clientId={clientId} />}
        {/* BONUS — the Payment of Bonus Act 1965 register for an accounting
            year. §10's minimum is a debt whether or not there is a surplus. */}
        {tab === "bonus"    && <BonusRegisterTab clientId={clientId} />}
        {tab === "opening"  && <OpeningPositionsTab clientId={clientId} />}
        {tab === "opening"  && <OtherEmployerSalaryPanel clientId={clientId} />}
        {tab === "setup"    && <StatutoryIdentityTab clientId={clientId} />}
      </div>
    </div>
  );
}

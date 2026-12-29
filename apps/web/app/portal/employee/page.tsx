"use client";

/**
 * Employee Self-Service Portal — PracticeSync AI
 * Allows employees of CA firm clients to view their own payroll info.
 * The employee, their payslips, their leave and their tax declaration are all asked of the server, which resolves the
 * employee from the session (POST-A-010): the page names nobody, so there is nothing in a request to change.
 */

import { useState, useEffect, useCallback } from "react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { api } from "@/lib/api";
import type { EmployeePayslipEmail, EmployeePortalLeaveBalances, EmployeePortalPayslips } from "@/lib/api";
import { objectOrNull, objectWithLists } from "@/lib/api/shape";
import { User, FileText, Calendar, Download, Loader2, Receipt, TrendingUp, FileCheck2, UserLock, Wallet } from "lucide-react";
import { DataRightsTab } from "@/components/portal/DataRightsTab";
import { PayslipEmailChoice } from "@/components/portal/PayslipEmailChoice";
import { ClaimsTab } from "@/components/portal/ClaimsTab";
import { LeaveTab } from "@/components/portal/LeaveTab";
import { TaxDeclarationTab } from "@/components/portal/TaxDeclarationTab";
import { TdsProjectionTab } from "@/components/portal/TdsProjectionTab";
import { TaxCertificatesTab } from "@/components/portal/TaxCertificatesTab";
import { PortalShell } from "@/components/portal/PortalShell";
import { formatMonthYear } from "@/lib/dates/format";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { SectionPlaceholder } from "@/components/ui/page-frame";

// ─── Types ────────────────────────────────────────────────────────────────────

interface EmployeeRecord {
  id: string;
  name: string;
  designation: string | null;
  department: string | null;
  pan: string | null;
  bank_account_no: string | null;
  bank_name: string | null;
  bank_ifsc: string | null;
}

interface SalarySlip {
  id: string;
  month: number;
  year: number;
  // All monetary values in integer paise — CGST Act / Income Tax Act
  gross_salary_paise: number | null;
  net_salary_paise: number | null;
  created_at: string;
}

// Mirrors leave_balances as it actually is (migration 027): ONE row per
// employee per year, holding the days REMAINING for each of three fixed leave
// types. There is no leave_type/total_days/used_days shape — this page used to
// ask for those three columns and PostgREST rejected the whole select, so the
// leave tab could never load even for firm staff.
//
// Nothing records days taken, so "Total" and "Used" cannot be shown without
// inventing them. The table below shows the balance, which is the number the
// employee is actually asking for.
//
// Each balance is NULLABLE (migration 428): the CA records the three
// separately, and one they have not recorded is not a balance of zero. It is
// rendered "Not recorded" — a red 0 would tell the employee they have no leave
// left, which nobody decided.
interface LeaveBalance {
  id: string;
  year: number;
  casual_leave_balance: number | null;
  sick_leave_balance: number | null;
  earned_leave_balance: number | null;
}

type LeaveBalanceKey = "casual_leave_balance" | "sick_leave_balance" | "earned_leave_balance";

const LEAVE_TYPES: ReadonlyArray<{ label: string; key: LeaveBalanceKey }> = [
  { label: "Casual", key: "casual_leave_balance" },
  { label: "Sick", key: "sick_leave_balance" },
  { label: "Earned", key: "earned_leave_balance" },
];

type TabId = "payslips" | "leave" | "claims" | "declaration" | "tds" | "certificates" | "data" | "profile";

// ─── Helpers ──────────────────────────────────────────────────────────────────

/** Format integer paise to ₹ en-IN display */
function formatPaise(paise: number | null): string {
  if (paise === null || paise === undefined) return "₹0";
  // Integer paise arithmetic — never use floating point for rupee calcs
  const rupees = Math.floor(paise / 100);
  const p = paise % 100;
  const formatted = new Intl.NumberFormat("en-IN").format(rupees);
  return p > 0 ? `₹${formatted}.${String(p).padStart(2, "0")}` : `₹${formatted}`;
}

// ─── Toast ────────────────────────────────────────────────────────────────────

function Toast({ message, onClose }: { message: string; onClose: () => void }) {
  useEffect(() => {
    const t = setTimeout(onClose, 3500);
    return () => clearTimeout(t);
  }, [onClose]);
  return (
    <div className="fixed bottom-4 right-4 z-50 bg-ps-ink text-white text-sm px-4 py-2.5 rounded-lg shadow-lg flex items-center gap-3">
      <span>{message}</span>
      <button onClick={onClose} className="text-ps-hint hover:text-white">×</button>
    </div>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function EmployeePortalPage() {
  const [employee, setEmployee] = useState<EmployeeRecord | null>(null);
  const [payslipEmail, setPayslipEmail] = useState<EmployeePayslipEmail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<TabId>("payslips");
  const [payslips, setPayslips] = useState<SalarySlip[]>([]);
  const [payslipsLoading, setPayslipsLoading] = useState(false);
  // True when the LAST payslip fetch failed (error/timeout) rather than the
  // employee genuinely having no payslips. Without this, a failed salary-record
  // load renders as "No payslips found" — indistinguishable, to the employee,
  // from having none issued (audit M17). Mirrors TrialBalance.loadFailed in
  // clients/[id]/accounting/page.tsx.
  const [payslipsError, setPayslipsError] = useState(false);
  const [leaveBalances, setLeaveBalances] = useState<LeaveBalance[]>([]);
  const [leaveLoading, setLeaveLoading] = useState(false);
  const [leaveError, setLeaveError] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [downloadingSlipId, setDownloadingSlipId] = useState<string | null>(null);

  const downloadPayslip = useCallback(async (slip: SalarySlip) => {
    setDownloadingSlipId(slip.id);
    try {
      const period = `${slip.year}-${String(slip.month).padStart(2, "0")}`;
      // The EMPLOYEE's door, not api.payroll.downloadPayslip: that one is the
      // staff route, gated on a `users` row this principal does not have, and
      // answered 403 to every employee for every slip (payroll-01).
      await api.portalSelf.employeePayslipPdf(slip.id, `payslip-${period}.pdf`);
    } catch (e) {
      console.error("downloadPayslip:", e);
      setToast("Failed to download payslip. Please try again.");
    } finally {
      setDownloadingSlipId(null);
    }
  }, []);

  // Detect employee by auth_user_id
  useEffect(() => {
    async function loadEmployee() {
      setLoading(true);
      setError(null);
      try {
        // Signed out (or the stored session is gone) is said in words before anything is asked, instead of showing the
        // server's "Missing or invalid Authorization header". The session is the auth client's; no table is read here.
        const { data: { session } } = await getSupabaseClient().auth.getSession();
        if (!session) {
          setError("Not logged in. Please sign in to access your portal.");
          return;
        }
        // Asked of the server, which resolves the employee from the session. "Not an employee, or access withdrawn" is one
        // answer (`enabled: false`), the same sentence as when the database returned no row; any other failure is a failure.
        const access = await api.portalSelf.employeeAccess();
        if (!access?.success) throw new Error(access?.error ?? "Failed to load employee record");
        if (!access.data?.enabled) {
          setError("No employee record found for your account. Please contact your employer.");
          return;
        }
        const res = await api.portalSelf.employeeMe();
        const data = res?.success ? res.data?.employee : null;
        if (!data) throw new Error(res?.error ?? "Failed to load employee record");
        setEmployee(data);
        setPayslipEmail(objectOrNull<EmployeePayslipEmail>(res.data?.payslip_email));
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to load employee record");
      } finally {
        setLoading(false);
      }
    }
    loadEmployee();
  }, []);

  const loadPayslips = useCallback(async () => {
    if (!employee) return;
    setPayslipsLoading(true);
    setPayslipsError(false);
    try {
      // The employee's own payslips in released runs, newest first, from the server (POST-A-010). The period is the run's
      // month as stored; it is text, and it is empty in this database, so both the "YYYY-MM" and bare-month encodings are
      // handled rather than guessed at.
      const res = await api.portalSelf.employeePayslips();
      const body = res?.success ? objectWithLists<EmployeePortalPayslips>(res.data, "payslips") : null;
      if (!body) throw new Error(res?.error ?? "The payslip list came back in a shape this screen cannot read.");
      setPayslips(body.payslips.map((r) => {
        const raw = r.month ?? "";
        const [ys, ms] = raw.includes("-") ? raw.split("-") : ["", raw];
        return {
          id: r.id,
          month: Number(ms) || 1,
          year: Number(ys) || 0,
          gross_salary_paise: r.gross_paise,
          net_salary_paise: r.net_paise,
          created_at: r.created_at,
        };
      }));
    } catch (e) {
      // A failed fetch must NOT fall through to the empty "No payslips found"
      // state — flag it so the UI shows a retryable error instead (audit M17).
      console.error("loadPayslips:", e);
      setPayslips([]);
      setPayslipsError(true);
    } finally {
      setPayslipsLoading(false);
    }
  }, [employee]);

  const loadLeaveBalances = useCallback(async () => {
    if (!employee) return;
    setLeaveLoading(true);
    setLeaveError(false);
    try {
      // The entitlement recorded for the current calendar year (IST), from the server: the year is the server's to choose,
      // as the staff side keeps leave under a calendar year, so the browser's clock decides nothing here (POST-A-010).
      const res = await api.portalSelf.employeeLeaveBalances();
      const body = res?.success ? objectWithLists<EmployeePortalLeaveBalances>(res.data, "balances") : null;
      if (!body) throw new Error(res?.error ?? "The leave balances came back in a shape this screen cannot read.");
      setLeaveBalances(body.balances);
    } catch (e) {
      // A failed fetch must NOT fall through to the empty "No leave records"
      // state — flag it so the UI shows a retryable error instead, mirroring
      // loadPayslips' fix above.
      console.error("loadLeaveBalances:", e);
      setLeaveBalances([]);
      setLeaveError(true);
    } finally {
      setLeaveLoading(false);
    }
  }, [employee]);

  useEffect(() => {
    if (!employee) return;
    if (activeTab === "payslips") loadPayslips();
    if (activeTab === "leave") loadLeaveBalances();
  }, [activeTab, employee, loadPayslips, loadLeaveBalances]);

  if (loading) {
    return (
      <PortalShell title="Employee Portal">
        <SectionPlaceholder label="Loading your portal" shape="cards" rows={3} />
      </PortalShell>
    );
  }

  if (error) {
    return (
      <PortalShell title="Employee Portal">
        <div className="mx-auto max-w-md space-y-3 rounded-xl border border-ps-border bg-white p-8 text-center shadow-sm">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-state-problem-surface">
            <User className="h-6 w-6 text-state-problem" />
          </div>
          <p className="text-sm font-semibold text-ps-ink">Access Unavailable</p>
          <p className="text-xs text-ps-label">{error}</p>
        </div>
      </PortalShell>
    );
  }

  if (!employee) return null;

  const TABS: { id: TabId; label: string; icon: React.ReactNode }[] = [
    { id: "payslips", label: "Payslips", icon: <FileText size={15} /> },
    { id: "leave", label: "Leave", icon: <Calendar size={15} /> },
    { id: "claims", label: "Claims", icon: <Wallet size={15} /> },
    { id: "declaration", label: "Tax Declaration", icon: <Receipt size={15} /> },
    { id: "tds", label: "Tax Deducted", icon: <TrendingUp size={15} /> },
    { id: "certificates", label: "TDS Certificates", icon: <FileCheck2 size={15} /> },
    { id: "data", label: "Your data", icon: <UserLock size={15} /> },
    { id: "profile", label: "Profile", icon: <User size={15} /> },
  ];

  return (
    // 2.2 — the same `PortalShell` the client dashboard wears. This page had
    // its own header, its own product wordmark in `text-brand-dark` and NO SIGN
    // OUT at all, so an employee reading their payslip on a shared phone had
    // no way to end the session. One chrome, one sign-out.
    <PortalShell
      title="Employee Portal"
      subtitle={employee.designation
        ? `${employee.designation}${employee.department ? ` · ${employee.department}` : ""}`
        : undefined}
      identity={employee.name}
      // The seven parts, as the side menu (POST-A-679); they were a row of tabs above the page.
      menu={{
        label: "Parts of your portal",
        heading: employee.name,
        subheading: employee.designation ?? null,
        items: TABS.map((tab) => ({ key: tab.id, label: tab.label, icon: tab.icon })),
        active: activeTab,
        onSelect: (key) => setActiveTab(key as TabId),
      }}
    >
      {toast && <Toast message={toast} onClose={() => setToast(null)} />}

      <div>
        {/* Payslips Tab */}
        {activeTab === "payslips" && (
          <div className="space-y-3">
            {payslipsLoading ? (
              <LoadingRegion label="Loading payslips" noticeClassName="justify-center text-center"><SkeletonText lines={3} /></LoadingRegion>
            ) : payslipsError ? (
              <div className="bg-white rounded-xl border border-ps-border px-5 py-12 text-center space-y-3 shadow-sm">
                <p className="text-sm text-state-problem font-medium">Couldn&apos;t load your payslips — the request failed or timed out.</p>
                <button
                  onClick={() => loadPayslips()}
                  className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body"
                >
                  Retry
                </button>
              </div>
            ) : payslips.length === 0 ? (
              <div className="bg-white rounded-xl border border-ps-border px-5 py-12 text-center shadow-sm">
                <FileText className="w-8 h-8 text-ps-border mx-auto mb-2" />
                <p className="text-sm text-ps-hint">No payslips found</p>
              </div>
            ) : (
              <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
                <table className="w-full text-sm ps-cards">
                  <thead>
                    <tr className="border-b border-ps-border text-xs text-ps-label bg-ps-bg">
                      <th className="px-5 py-3 text-left font-semibold">Period</th>
                      <th className="px-4 py-3 text-right font-semibold">Gross</th>
                      <th className="px-4 py-3 text-right font-semibold">Net Pay</th>
                      <th className="px-5 py-3 text-left font-semibold">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {payslips.map(slip => (
                      <tr key={slip.id} className="hover:bg-ps-bg">
                        <td data-card="title" className="px-5 py-3 font-medium text-ps-ink">
                          {formatMonthYear(`${slip.year}-${String(slip.month ?? 1).padStart(2, "0")}`)}
                        </td>
                        <td data-label="Gross" className="px-4 py-3 text-right text-ps-label font-mono text-xs">
                          {formatPaise(slip.gross_salary_paise)}
                        </td>
                        <td data-label="Net Pay" className="px-4 py-3 text-right text-state-ready font-semibold font-mono text-xs">
                          {formatPaise(slip.net_salary_paise)}
                        </td>
                        <td data-card="actions" className="px-5 py-3">
                          <button
                            onClick={() => downloadPayslip(slip)}
                            disabled={downloadingSlipId === slip.id}
                            className="flex items-center gap-1 text-xs text-brand-dark hover:underline disabled:opacity-50 disabled:cursor-not-allowed disabled:no-underline"
                          >
                            {downloadingSlipId === slip.id ? (
                              <><Loader2 size={12} className="animate-spin" /> Downloading…</>
                            ) : (
                              <><Download size={12} /> Download</>
                            )}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {activeTab === "claims" && <ClaimsTab />}

        {/* Leave Balance Tab */}
        {activeTab === "leave" && <LeaveTab typed={(
          <div className="space-y-3">
            {leaveLoading ? (
              <LoadingRegion label="Loading leave balances" noticeClassName="justify-center text-center"><SkeletonText lines={3} /></LoadingRegion>
            ) : leaveError ? (
              <div className="bg-white rounded-xl border border-ps-border px-5 py-12 text-center space-y-3 shadow-sm">
                <p className="text-sm text-state-problem font-medium">Couldn&apos;t load your leave balances — the request failed or timed out.</p>
                <button
                  onClick={() => loadLeaveBalances()}
                  className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body"
                >
                  Retry
                </button>
              </div>
            ) : leaveBalances.length === 0 ? (
              <div className="bg-white rounded-xl border border-ps-border px-5 py-12 text-center shadow-sm">
                <Calendar className="w-8 h-8 text-ps-border mx-auto mb-2" />
                <p className="text-sm text-ps-hint">No leave records found for current year</p>
              </div>
            ) : (
              <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-ps-border text-xs text-ps-label bg-ps-bg">
                      <th className="px-5 py-3 text-left font-semibold">Leave Type</th>
                      <th className="px-4 py-3 text-right font-semibold">Days Remaining</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {/* One row per leave type, unpacked from the single
                        leave_balances row for the year. Days taken are not
                        recorded anywhere, so there is no Used column to fill. */}
                    {leaveBalances.flatMap(lb =>
                      LEAVE_TYPES.map(({ label, key }) => {
                        const stored = lb[key];
                        const days = stored == null ? null : Number(stored);
                        return (
                          <tr key={`${lb.id}-${key}`} className="hover:bg-ps-bg">
                            <td className="px-5 py-3 font-medium text-ps-ink">{label}</td>
                            {days == null ? (
                              <td className="px-4 py-3 text-right text-ps-hint"
                                  title="Your employer has not recorded this allocation for the year">
                                Not recorded
                              </td>
                            ) : (
                              <td className={`px-4 py-3 text-right font-semibold ${days > 0 ? "text-state-ready" : "text-state-problem"}`}>
                                {days}
                              </td>
                            )}
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )} />}

        {/* Tax declaration — the employee's own Form 12BB (Rule 26C). */}
        {activeTab === "declaration" && (
          <TaxDeclarationTab onToast={setToast} />
        )}

        {/* The employee's own §192 working. NO employee id is passed: the
            endpoint resolves the caller from their own Supabase identity, so
            this tab cannot be pointed at a colleague. */}
        {activeTab === "tds" && <TdsProjectionTab onToast={setToast} />}
        {/* POST-B-147: the certificates TRACES issued, as the employer shared them; nothing about who is asking is sent. */}
        {activeTab === "certificates" && <TaxCertificatesTab onToast={setToast} />}

        {/* What the firm publishes about a person's data (POST-B-261), and a request about the person's own (POST-A-760). */}
        {activeTab === "data" && (
          <DataRightsTab load={api.portalSelf.employeeDataRights} send={api.portalSelf.sendEmployeeDataRequest} />
        )}

        {/* Profile Tab */}
        {activeTab === "profile" && (
          <>
          <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
            <div className="px-5 py-4 border-b border-ps-border">
              <h2 className="text-sm font-semibold text-ps-ink">Employee Profile</h2>
              <p className="text-xs text-ps-hint mt-0.5">Read-only — contact HR to update your details</p>
            </div>
            <div className="px-5 py-4 space-y-4">
              {[
                { label: "Full Name", value: employee.name },
                { label: "Designation", value: employee.designation ?? "—" },
                { label: "Department", value: employee.department ?? "—" },
                { label: "PAN", value: employee.pan ?? "—" },
                { label: "Bank Name", value: employee.bank_name ?? "—" },
                { label: "Account Number", value: employee.bank_account_no
                  ? `****${employee.bank_account_no.slice(-4)}`
                  : "—"
                },
                { label: "IFSC Code", value: employee.bank_ifsc ?? "—" },
              ].map(field => (
                <div key={field.label} className="flex items-center justify-between py-1 border-b border-ps-border last:border-0">
                  <span className="text-xs text-ps-label">{field.label}</span>
                  <span className="text-sm font-medium text-ps-ink">{field.value}</span>
                </div>
              ))}
            </div>
          </div>
          {payslipEmail && <PayslipEmailChoice choice={payslipEmail} onChange={setPayslipEmail} />}
          </>
        )}
      </div>
    </PortalShell>
  );
}

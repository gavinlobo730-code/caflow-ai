"use client";

/**
 * Statutory Deductions — PF / ESIC / Gratuity
 *
 * THIS PAGE COMPUTES NOTHING, AND THAT IS THE POINT.
 *
 * It used to carry its own calcPF, calcESIC and calcGratuity in TypeScript,
 * with its own copies of the ₹15,000 and ₹21,000 ceilings, against CLAUDE.md's
 * rule that computation lives in apps/api. All three had drifted from the
 * backend, each in a different direction:
 *
 *   - PF was computed on BASIC ALONE. EPF Act §6 says basic wages plus dearness
 *     allowance. Every employee with a DA component had their PF understated.
 *   - the employer's 12% was split as a flat 3.67% / 8.33%. EPS is capped at
 *     8.33% of the ceiling (₹1,250), so above the ceiling that split is simply
 *     not what happens — and eps_eligible was not considered at all, so a member
 *     excluded by GSR 609(E) was shown a pension contribution they do not get.
 *   - ESIC ignored Rule 50's contribution periods.
 *   - gratuity read `emp.date_of_joining`, WHICH IS NOT A COLUMN — it is
 *     joining_date. The page selected "*", so PostgREST returned rows without
 *     that key instead of erroring, and gratuity displayed as ZERO FOR EVERY
 *     EMPLOYEE, silently, for as long as this page has existed.
 *
 * Everything now comes from GET /api/payroll/statutory-summary, which has the
 * tests. All monetary values are integer paise on the wire.
 */

import { useState, useEffect, useCallback } from "react";
import { Download, AlertCircle } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { getFirmId } from "@/lib/data/getFirmId";
import { api, type StatutoryRow, type StatutorySummary } from "@/lib/api";
import { GapList } from "@/components/ui/callout";
import { Input, Select } from "@/components/ui/field";
import { downloadCsv, toCsvRows } from "@/lib/export/csv";
import { PageHeader } from "@/components/ui/page-header";
import { formatPaise } from "@/lib/money/format";
import { istToday } from "@/lib/dateMath";
import { CLIENT_LIST_UNREAD } from "@/lib/clients/clientListUnread";
import { SectionPlaceholder } from "@/components/ui/page-frame";
import { openedForChoice } from "@/lib/payroll/openedFor";
import { useOpenedFor } from "@/lib/payroll/useOpenedFor";

type Client = { id: string; client_name: string };

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];


export default function StatutoryPage() {
  const now = istToday();
  const [clients, setClients] = useState<Client[]>([]);
  // A client list that could not be read is not a firm with no clients (POST-A-515 (d)): the picker says so.
  const [clientsFailed, setClientsFailed] = useState(false);
  const [selectedClientId, setSelectedClientId] = useState("");
  // OPENED FOR ONE CLIENT (POST-A-534): `?client=` from a client's own Payroll page. The firm's own practice is in no list of
  // clients, so it is offered here only when the screen was opened for it, by a Partner; see lib/payroll/openedFor.
  const { openedFor, practiceId } = useOpenedFor();
  const opened = openedForChoice(clients, openedFor, practiceId);
  const openedChoice = opened.choose;
  // Once: the first time the address's client can be chosen. After that the picker is the CA's.
  const [arrived, setArrived] = useState(false);
  useEffect(() => {
    if (arrived || !openedChoice) return;
    setSelectedClientId(openedChoice);
    setArrived(true);
  }, [arrived, openedChoice]);
  const [selMonth, setSelMonth] = useState(now.getMonth() + 1);
  const [selYear, setSelYear] = useState(now.getFullYear());
  const [summary, setSummary] = useState<StatutorySummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [showChallan, setShowChallan] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const sb = getSupabaseClient();
        const fid = await getFirmId();
        if (!fid) return;
        // Paged: the client picker on a statutory screen must not silently
        // stop at 1000, and the name ordering is applied to the rows that come
        // back because selectAll orders by its own key inside the query.
        const { data, error } = await selectAll(() => sb.from("clients")
          .select("id, client_name").eq("firm_id", fid).eq("is_internal", false).order("id"));
        // The pager hands a failure back as `error` and does not throw: a read that stopped partway is not the firm's clients.
        if (error) throw error;
        setClients([...(data ?? [])].sort((a, b) =>
          String(a.client_name).localeCompare(String(b.client_name))));
      } catch (e) {
        console.error("load clients:", e);
        setClientsFailed(true);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const load = useCallback(async () => {
    if (!selectedClientId) { setSummary(null); return; }
    setLoading(true);
    setLoadFailed(false);
    try {
      const month = `${selYear}-${String(selMonth).padStart(2, "0")}`;
      const res = await api.payroll.statutoryPosition(selectedClientId, month);
      setSummary(res?.data ?? null);
    } catch (e) {
      console.error("load statutory summary:", e);
      setLoadFailed(true);
      setSummary(null);
    } finally {
      setLoading(false);
    }
  }, [selectedClientId, selMonth, selYear]);

  useEffect(() => { void load(); }, [load]);

  const rows: StatutoryRow[] = summary?.rows ?? [];
  const t = summary?.totals ?? {};
  const totalEmpPF = t.pf_employee_paise ?? 0;
  const totalEmprPF = t.pf_employer_paise ?? 0;
  const totalEmpESIC = t.esi_employee_paise ?? 0;
  const totalEmprESIC = t.esi_employer_paise ?? 0;
  const totalGratuity = t.gratuity_paise ?? 0;

  function handleExport() {
    const header = "Employee,Basic,DA,Gross,Emp PF,Empr EPF,Empr EPS,EDLI,Admin,Emp ESIC,Empr ESIC,Gratuity wage a month,Gratuity,Service Yrs";
    // The employee name used to be wrapped in quotes without doubling the ones
    // inside it — a name carrying an apostrophe-as-quote ended its field early.
    const dataRows = rows.map((r) => [
      r.name ?? "",
      (r.basic_paise / 100).toFixed(2),
      (r.da_paise / 100).toFixed(2),
      (r.gross_paise / 100).toFixed(2),
      (r.pf_employee_paise / 100).toFixed(2),
      (r.pf_employer_epf_paise / 100).toFixed(2),
      (r.pf_employer_eps_paise / 100).toFixed(2),
      (r.edli_paise / 100).toFixed(2),
      (r.pf_admin_paise / 100).toFixed(2),
      (r.esi_employee_paise / 100).toFixed(2),
      (r.esi_employer_paise / 100).toFixed(2),
      r.gratuity_wages_paise === undefined ? "" : (r.gratuity_wages_paise / 100).toFixed(2),
      r.gratuity_payable_paise === null ? "" : (r.gratuity_payable_paise / 100).toFixed(2),
      r.gratuity_years,
    ]);
    // The `#` preamble is not CSV — it is a note to the CA reading the file —
    // so it is joined in rather than escaped. This one gets a BOM, unlike the
    // EPFO and ESIC files on the sibling screens: it is OURS, opened in Excel
    // by the CA, and an employee name outside ASCII mangles without it. A
    // government upload must still never receive one.
    const content = [
      `# Statutory Summary — ${MONTHS[selMonth - 1]} ${selYear}`,
      `# PF and ESIC: Code on Social Security, 2020`,
      `# Gratuity: Code on Social Security, 2020 section 53`,
      `# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT`,
      header,
      toCsvRows(dataRows),
    ].join("\n");
    downloadCsv(`Statutory_${selYear}_${String(selMonth).padStart(2, "0")}.csv`, content);
  }

  return (
    <div className="min-h-screen bg-ps-bg p-8">
      <div className="max-w-ps-data mx-auto">
        <PageHeader
          back={{ href: "/payroll", label: "Payroll" }}
          title="Statutory Deductions"
          subtitle="PF &middot; ESIC &middot; Gratuity &middot; Code on Social Security, 2020"
          className="mb-6"
        />

        <Card className="mb-4">
          <CardContent className="pt-5">
            <div className="flex flex-wrap gap-4 items-end justify-between">
              <div className="flex flex-wrap gap-4 items-end">
                <div>
                  <label className="block text-xs font-medium text-ps-body mb-1">Client</label>
                  <ClientLookup clients={opened.clients} value={selectedClientId}
                    onChange={setSelectedClientId} ariaLabel="Client"
                    placeholder="Select client…" />
                  {clientsFailed && <p role="alert" className="mt-1 max-w-[260px] text-2xs text-state-problem">{CLIENT_LIST_UNREAD}</p>}
                </div>
                <div>
                  <label className="block text-xs font-medium text-ps-body mb-1">Month</label>
                  <Select aria-label="Month" className="w-auto" value={selMonth}
                    onChange={(e) => setSelMonth(Number(e.target.value))}>
                    {MONTHS.map((m, i) => <option key={i + 1} value={i + 1}>{m}</option>)}
                  </Select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-ps-body mb-1">Year</label>
                  <Input aria-label="Year" type="number" className="w-24"
                    value={selYear} onChange={(e) => setSelYear(Number(e.target.value))}
                    min={2020} max={2099} />
                </div>
              </div>
              <div className="flex gap-2 max-md:flex-wrap">
                <Button variant="outline" onClick={() => setShowChallan((v) => !v)}>
                  {showChallan ? "Hide" : "Generate"} Challan Summary
                </Button>
                <Button onClick={handleExport} disabled={!rows.length}
                        className="flex items-center gap-1.5">
                  <Download size={14} />Export CSV
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>

        <div className="flex items-start gap-2 p-3 bg-state-attention-surface border border-state-attention-border rounded-lg mb-4">
          <AlertCircle size={15} className="text-state-attention mt-0.5 shrink-0" />
          <p className="text-xs text-state-attention">
            {/* CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT */}
            <strong>CA Review Required.</strong> Review the PF and ESIC figures before they are
            used on a portal; nothing is submitted from here. Gratuity here is what would be
            payable if the employee left at the end of the selected month — a provision,
            not an instruction to pay.
          </p>
        </div>

        {/* Anything the backend could not compute, named. A missing joining
            date used to look identical to no entitlement. */}
        <GapList gaps={summary?.gaps ?? []} tone="attention" className="mb-4" />

        {loading && (
          <Card><CardContent className="py-12 text-center text-ps-label"><SectionPlaceholder label="Loading the statutory summary" shape="table" rows={4} /></CardContent></Card>
        )}

        {!loading && loadFailed && (
          <Card><CardContent className="py-12 text-center">
            <p className="text-sm text-state-problem font-medium mb-2">
              Couldn&apos;t load statutory data — the request failed or timed out.
            </p>
            <button onClick={() => void load()}
              className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">
              Retry
            </button>
          </CardContent></Card>
        )}

        {!loading && !loadFailed && showChallan && rows.length > 0 && (
          <Card className="mb-4 border-brand-light bg-brand-surface">
            <CardHeader>
              <CardTitle className="text-base text-ps-ink">
                Challan Summary — {MONTHS[selMonth - 1]} {selYear}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                <div className="bg-white rounded-lg p-4 border border-ps-border">
                  <p className="text-xs font-semibold uppercase text-ps-label mb-3">PF Challan</p>
                  <div className="ps-table-scroll">
                    <table className="w-full text-sm"><tbody>
                      <tr><td className="py-1 text-ps-label">Employee PF</td><td className="text-right font-mono">{formatPaise(totalEmpPF)}</td></tr>
                      <tr><td className="py-1 text-ps-label">Employer EPF</td><td className="text-right font-mono">{formatPaise(t.pf_employer_epf_paise ?? 0)}</td></tr>
                      <tr><td className="py-1 text-ps-label">Employer EPS</td><td className="text-right font-mono">{formatPaise(t.pf_employer_eps_paise ?? 0)}</td></tr>
                      <tr><td className="py-1 text-ps-label">EDLI</td><td className="text-right font-mono">{formatPaise(t.edli_paise ?? 0)}</td></tr>
                      <tr><td className="py-1 text-ps-label">Admin charges</td><td className="text-right font-mono">{formatPaise(t.pf_admin_paise ?? 0)}</td></tr>
                      <tr className="border-t font-bold"><td className="py-2">Total PF Payable</td>
                        <td className="text-right font-mono text-ps-ink">
                          {formatPaise(totalEmpPF + totalEmprPF + (t.edli_paise ?? 0) + (t.pf_admin_paise ?? 0))}
                        </td></tr>
                    </tbody></table>
                  </div>
                  <p className="text-xs text-ps-hint mt-2">
                    EDLI and admin charges are employer costs outside its PF contribution. The admin
                    minimum of ₹500 is per establishment, so it is applied to this total
                    and never to one payslip.
                  </p>
                </div>
                <div className="bg-white rounded-lg p-4 border border-ps-border">
                  <p className="text-xs font-semibold uppercase text-ps-label mb-3">ESIC Challan</p>
                  <div className="ps-table-scroll">
                    <table className="w-full text-sm"><tbody>
                      <tr><td className="py-1 text-ps-label">Employee ESIC (0.75%)</td><td className="text-right font-mono">{formatPaise(totalEmpESIC)}</td></tr>
                      <tr><td className="py-1 text-ps-label">Employer ESIC (3.25%)</td><td className="text-right font-mono">{formatPaise(totalEmprESIC)}</td></tr>
                      <tr className="border-t font-bold"><td className="py-2">Total ESIC Payable</td>
                        <td className="text-right font-mono text-ps-ink">{formatPaise(totalEmpESIC + totalEmprESIC)}</td></tr>
                    </tbody></table>
                  </div>
                  <p className="text-xs text-ps-hint mt-2">
                    ESI covers wages up to ₹21,000 a month, and ₹25,000 for an employee
                    recorded as a person with a disability. Someone whose wages cross the
                    limit part way through a contribution period stays in the scheme until
                    that period ends (the Labour Ministry&apos;s FAQs of 25 October 2026, question 124; rule 50 of the ESI Rules of 1950 for a month before May 2026).
                  </p>
                </div>
                <div className="bg-white rounded-lg p-4 border border-ps-border">
                  <p className="text-xs font-semibold uppercase text-ps-label mb-3">Gratuity Liability (Code on Social Security, 2020, section 53)</p>
                  <div className="ps-table-scroll">
                    <table className="w-full text-sm"><tbody>
                      <tr><td className="py-1 text-ps-label">Eligible employees</td>
                        <td className="text-right font-mono">{rows.filter((r) => r.gratuity_eligible).length}</td></tr>
                      <tr className="border-t font-bold"><td className="py-2">Total gratuity liability</td>
                        <td className="text-right font-mono text-ps-ink">{formatPaise(totalGratuity)}</td></tr>
                    </tbody></table>
                  </div>
                  <p className="text-xs text-ps-hint mt-2">
                    What would be due if everyone left at the end of the month: fifteen days&apos;
                    wages per completed year, a day being the monthly wage divided by 26, after
                    five years&apos; service (one year where a fixed term has expired). Ceiling ₹20
                    lakh. The wage is the pay in force. From 21 November 2025 it is the Code&apos;s:
                    of the monthly pay recorded here, everything except house rent and travel concession,
                    and the part of those above one-half of all pay too. Before that it was basic + DA.
                  </p>
                </div>
              </div>
            </CardContent>
          </Card>
        )}

        {!loading && !loadFailed && selectedClientId && rows.length === 0 && (
          <Card><CardContent className="py-12 text-center text-ps-hint">
            No active employees for this client.
          </CardContent></Card>
        )}

        {!loading && !loadFailed && rows.length > 0 && (
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Employee-wise Statutory Deductions</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b text-xs font-medium text-ps-label uppercase tracking-wide bg-ps-bg">
                      <th className="text-left py-3 px-4">Employee</th>
                      <th className="text-right py-3 px-3">Basic + DA</th>
                      <th className="text-right py-3 px-3">Gross</th>
                      <th className="text-right py-3 px-3">Emp PF</th>
                      <th className="text-right py-3 px-3">Empr PF</th>
                      <th className="text-right py-3 px-3">Emp ESIC</th>
                      <th className="text-right py-3 px-3">Empr ESIC</th>
                      <th className="text-right py-3 px-3">Gratuity</th>
                      <th className="text-center py-3 px-3">Service Yrs</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.employee_id} className="border-b hover:bg-ps-bg">
                        <td className="py-3 px-4">
                          <div className="font-medium text-ps-ink">{r.name}</div>
                          <div className="flex gap-1 mt-0.5">
                            {r.pf_applicable && (
                              <span className="text-3xs px-1.5 py-0.5 rounded bg-ps-muted text-ps-body">PF</span>
                            )}
                            {r.esi_applicable && r.esi_employee_paise > 0 && (
                              <span className="text-3xs px-1.5 py-0.5 rounded bg-ps-muted text-ps-body">ESIC</span>
                            )}
                            {r.pf_applicable && r.pf_on_actual_wages && (
                              <span className="text-3xs px-1.5 py-0.5 rounded bg-ps-muted text-ps-label"
                                    title="The employer elected to contribute PF on actual wages above the ceiling. EPS wages and EDLI wages stay at the ceiling. The employer must hold the joint option in writing.">
                                PF on actual wages
                              </span>
                            )}
                            {!!r.pf_voluntary_paise && (
                              <span className="text-3xs px-1.5 py-0.5 rounded bg-ps-muted text-ps-label"
                                    title="The employee's own extra provident fund, which the employer does not match. It is in the employee's PF figure on this row.">
                                {formatPaise(r.pf_voluntary_paise)} voluntary
                              </span>
                            )}
                            {r.pf_applicable && r.eps_eligible === false && (
                              <span className="text-3xs px-1.5 py-0.5 rounded bg-ps-muted text-ps-label"
                                    title="Not a member of the Employees' Pension Scheme — the whole employer share goes to EPF">
                                No EPS
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="py-3 px-3 text-right font-mono text-xs">{formatPaise(r.basic_paise + r.da_paise)}</td>
                        <td className="py-3 px-3 text-right font-mono text-xs">{formatPaise(r.gross_paise)}</td>
                        <td className="py-3 px-3 text-right font-mono text-xs text-money-out">
                          {r.pf_employee_paise > 0 ? formatPaise(r.pf_employee_paise) : <span className="text-ps-hint">—</span>}
                        </td>
                        <td className="py-3 px-3 text-right font-mono text-xs text-ps-body">
                          {r.pf_employer_paise > 0 ? formatPaise(r.pf_employer_paise) : <span className="text-ps-hint">—</span>}
                        </td>
                        <td className="py-3 px-3 text-right font-mono text-xs text-money-out">
                          {r.esi_employee_paise > 0 ? formatPaise(r.esi_employee_paise) : <span className="text-ps-hint">—</span>}
                        </td>
                        <td className="py-3 px-3 text-right font-mono text-xs text-ps-body">
                          {r.esi_employer_paise > 0 ? formatPaise(r.esi_employer_paise) : <span className="text-ps-hint">—</span>}
                        </td>
                        <td className="py-3 px-3 text-right font-mono text-xs text-ps-body">
                          {r.gratuity_payable_paise === null
                            ? <span className="text-ps-label" title="Whether the gratuity law reaches this employer is not recorded, and the figure turns on it.">not recorded</span>
                            : r.gratuity_payable_paise > 0
                            ? <>
                                {formatPaise(r.gratuity_payable_paise)}
                                {r.gratuity_wages_paise !== undefined && r.gratuity_wages_paise !== r.basic_paise + r.da_paise && (
                                  <span className="block text-3xs text-ps-hint">on {formatPaise(r.gratuity_wages_paise)} a month</span>
                                )}
                              </>
                            : <span className="text-ps-hint" title={r.gratuity_reasons[0] ?? ""}>—</span>}
                        </td>
                        <td className="py-3 px-3 text-center text-xs">
                          {r.joining_date
                            ? <span className={r.gratuity_eligible ? "text-state-ready font-medium" : "text-ps-label"}>
                                {r.gratuity_years}y
                              </span>
                            : <span className="text-ps-hint" title="No joining date on record">—</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  {rows.length > 1 && (
                    <tfoot>
                      <tr className="border-t-2 font-bold bg-ps-bg">
                        <td className="py-3 px-4 text-ps-body">Total</td>
                        <td className="py-3 px-3 text-right font-mono text-xs">
                          {formatPaise(rows.reduce((s, r) => s + r.basic_paise + r.da_paise, 0))}</td>
                        <td className="py-3 px-3 text-right font-mono text-xs">
                          {formatPaise(rows.reduce((s, r) => s + r.gross_paise, 0))}</td>
                        <td className="py-3 px-3 text-right font-mono text-xs text-money-out">{formatPaise(totalEmpPF)}</td>
                        <td className="py-3 px-3 text-right font-mono text-xs text-ps-body">{formatPaise(totalEmprPF)}</td>
                        <td className="py-3 px-3 text-right font-mono text-xs text-money-out">{formatPaise(totalEmpESIC)}</td>
                        <td className="py-3 px-3 text-right font-mono text-xs text-ps-body">{formatPaise(totalEmprESIC)}</td>
                        <td className="py-3 px-3 text-right font-mono text-xs text-ps-body">{formatPaise(totalGratuity)}</td>
                        <td></td>
                      </tr>
                    </tfoot>
                  )}
                </table>
              </div>
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}

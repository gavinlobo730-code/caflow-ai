"use client";

/**
 * The salary register of a client's month (POST-A-133). Drawn here and in Reports, loaded when opened.
 */
import { useState } from "react";
import { api } from "@/lib/api";
import { OtherDeductions } from "@/components/payroll/OtherDeductions";
import { LoadingRegion } from "@/components/ui/skeleton";
import { formatMonthYear } from "@/lib/dates/format";
import { objectWithLists } from "@/lib/api/shape";
import { istToday } from "@/lib/dateMath";
import type { SalaryRegister } from "@/components/payroll/payrollShared";
import { apiFetch, fmt } from "@/components/payroll/payrollShared";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import { Input } from "@/components/ui/field";

// ─── Reports Tab ──────────────────────────────────────────────────────────────

export function ReportsTab({ clientId, initialMonth }: { clientId: string; initialMonth?: string }) {
  // apex-payroll-yearend-09: threaded from the Outputs shelf's own selected
  // run (see OutputsTab) rather than always defaulting to the calendar's
  // current month — an initial value only; the month control below is this
  // tab's own after the first render.
  const now = istToday();
  const defaultMonth = initialMonth
    || `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const [month, setMonth] = useState(defaultMonth);
  const [data, setData] = useState<SalaryRegister | null>(null);
  const [loading, setLoading] = useState(false);
  // M17: a failed salary-register fetch must not render blank — that reads as
  // "no salary data" when the request actually failed.
  const [loadFailed, setLoadFailed] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setLoadFailed(false);
    try {
      const res = await apiFetch<SalaryRegister>(`/api/payroll/reports/salary-register?client_id=${clientId}&month=${month}`);
      if (!res || (res as { success?: boolean }).success === false) { setLoadFailed(true); setData(null); return; }
      setData(objectWithLists<SalaryRegister>(res.data, "slips"));
    } catch {
      setLoadFailed(true); setData(null);
    } finally {
      setLoading(false);
    }
  }

  // The file is built by the SERVER, from the full slip row. This screen shows
  // eight columns; the register a CA hands over has twenty-eight — attendance,
  // employer contributions, EDLI, the admin charge and one-time earnings among
  // them. Exporting what is on screen would produce a document that does not
  // reconcile to the bank advice.
  async function downloadRegister(): Promise<void> {
    setDownloading(true); setDownloadError(null);
    try {
      await api.payroll.downloadSalaryRegister(clientId, month);
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : "Could not build the register");
    } finally {
      setDownloading(false);
    }
  }

  const list = useList(data?.slips ?? [], {
    employee: (s) => s.payroll_employees?.name,
    pan: (s) => s.payroll_employees?.pan,
    gross: (s) => s.gross_paise,
    net: (s) => s.net_paise,
  });
  return (
    <div className="p-5 space-y-4">
      <div className="flex items-center gap-3 max-sm:flex-wrap">
        <Input aria-label="Payroll month" type="month" value={month} onChange={e => setMonth(e.target.value)}
          className="py-1.5 w-auto" />
        <button onClick={load} disabled={loading} className="px-4 py-1.5 bg-gold text-brand-dark text-xs rounded-lg hover:bg-gold-hover disabled:opacity-50">
          {loading ? "Loading…" : "Load Salary Register"}
        </button>
        <button onClick={downloadRegister} disabled={downloading}
          className="px-4 py-1.5 border border-ps-border text-xs rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-50">
          {downloading ? "Building…" : "Download CSV"}
        </button>
      </div>
      {downloadError && <p className="text-2xs text-state-problem">{downloadError}</p>}
      {/* A read the Load button starts (POST-A-449): the button keeps its own label, and the place the register will be drawn
          says what is being read, and that the server may be waking up, while the read is out. */}
      {loading && (
        <LoadingRegion label="Loading the salary register" className="text-xs text-ps-hint">
          <p>Loading the salary register for {formatMonthYear(month)}…</p>
        </LoadingRegion>
      )}
      {(data?.slips?.length ?? 0) > 0 && (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="px-4 py-3 border-b border-ps-border flex items-center justify-between">
            <p className="text-xs font-semibold text-ps-ink">Salary Register — {formatMonthYear(month)}</p>
            <span className="text-2xs text-ps-hint">{data!.slips.length} employees</span>
          </div>
          <ListSearch list={list} label="Search the register" of={clientId} file={false} />
          <table className="w-full text-2xs">
            <thead>
              <tr className="bg-ps-bg border-b border-ps-border">
                <SortTh list={list} by="employee" className="px-3 py-2 text-left text-3xs font-semibold text-ps-label">Employee</SortTh>
                <SortTh list={list} by="pan" className="px-3 py-2 text-left text-3xs font-semibold text-ps-label">PAN</SortTh>
                <SortTh list={list} by="gross" className="px-3 py-2 text-left text-3xs font-semibold text-ps-label">Gross</SortTh>
                {["PF", "ESI", "PT", "TDS", "Other"].map(h => (
                  <th key={h} className="px-3 py-2 text-left text-3xs font-semibold text-ps-label">{h}</th>
                ))}
                <SortTh list={list} by="net" className="px-3 py-2 text-left text-3xs font-semibold text-ps-label">Net</SortTh>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((s) => (
                <tr key={s.id}>
                  <td className="px-3 py-2 text-ps-ink font-medium">{s.payroll_employees?.name}</td>
                  <td className="px-3 py-2 font-mono text-ps-hint">{s.payroll_employees?.pan || "—"}</td>
                  <td className="px-3 py-2 font-mono">{fmt(s.gross_paise)}</td>
                  <td className="px-3 py-2 font-mono text-money-out">
                    {fmt(s.pf_employee_paise)}
                    {s.pf_on_actual_wages && (
                      <span title="PF on actual wages (elected) — not limited to the wage ceiling"
                        className="ml-1 text-3xs text-ps-hint">actual</span>
                    )}
                    {!!s.pf_voluntary_paise && (
                      <span className="block font-sans text-3xs text-ps-label">{fmt(s.pf_voluntary_paise)} of it voluntary</span>
                    )}
                  </td>
                  <td className="px-3 py-2 font-mono text-money-out">{fmt(s.esi_employee_paise)}</td>
                  <td className="px-3 py-2 font-mono text-money-out">{fmt(s.pt_paise)}</td>
                  <td className="px-3 py-2 font-mono text-money-out">{fmt(s.tds_paise)}</td><OtherDeductions of={s} className="px-3 py-2 font-mono text-money-out" />
                  <td className="px-3 py-2 font-mono font-semibold text-money-in">{fmt(s.net_paise)}</td>
                </tr>
              ))}

              <NoMatchRow list={list} span={9} />
            </tbody>
          </table>
        </div>
      )}
      {loadFailed && !loading && (
        <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
          <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load the salary register — the request failed or timed out.</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      )}
      {data && !data.slips?.length && <p className="text-center text-sm text-ps-hint py-8">No salary data for {formatMonthYear(month)}</p>}
    </div>
  );
}

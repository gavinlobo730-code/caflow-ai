"use client";

/**
 * The statutory figures of a client's month, PF, ESI, professional tax and TDS (POST-A-133). Drawn here and in Reports, loaded when opened.
 */
import { useState } from "react";
import { formatMonthYear } from "@/lib/dates/format";
import { objectOrNull } from "@/lib/api/shape";
import { istToday } from "@/lib/dateMath";
import type { StatutoryData } from "@/components/payroll/payrollShared";
import { apiFetch, fmt } from "@/components/payroll/payrollShared";

// ─── Statutory Tab ────────────────────────────────────────────────────────────

export function StatutoryTab({ clientId, initialMonth }: { clientId: string; initialMonth?: string }) {
  // apex-payroll-yearend-09: this used to compute its OWN `new Date()`
  // default, unrelated to whichever month the Outputs shelf actually has
  // selected (e.g. "August 2026 - draft") — so opening this tab from the
  // shelf silently asked about the CURRENT calendar month instead of the one
  // the CA had just been looking at. `initialMonth` seeds the FIRST render
  // only, the same "initial value" the prop name says — a CA changing the
  // month here afterwards is an ordinary edit to this tab's own control.
  const now = istToday();
  const defaultMonth = initialMonth
    || `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const [month, setMonth] = useState(defaultMonth);
  const [data, setData] = useState<StatutoryData | null>(null);
  const [loading, setLoading] = useState(false);
  // M17: a failed statutory-summary fetch must not render as the "click Load"
  // prompt — PF/ESI/PT/TDS dues would look un-run when the fetch actually failed.
  const [loadFailed, setLoadFailed] = useState(false);
  // apex-payroll-yearend-09: `statutory_summary` correctly answers
  // `{success: true, data: null}` for a month with no run — a legitimate,
  // loaded answer, not a failure — but nothing here told that apart from
  // never having loaded at all, so both read the same generic pre-Load
  // prompt. This flips once, on the first attempt of any kind, load-failed
  // included, and stays that way for the rest of this tab's life.
  const [hasLoaded, setHasLoaded] = useState(false);

  async function load() {
    setLoading(true);
    setLoadFailed(false);
    try {
      const res = await apiFetch<StatutoryData>(`/api/payroll/reports/statutory-summary?client_id=${clientId}&month=${month}`);
      if (!res || (res as { success?: boolean }).success === false) { setLoadFailed(true); setData(null); return; }
      setData(objectOrNull<StatutoryData>(res.data));
    } catch {
      setLoadFailed(true); setData(null);
    } finally {
      setLoading(false);
      setHasLoaded(true);
    }
  }

  return (
    <div className="p-5 space-y-4">
      <div className="flex items-center gap-3 max-sm:flex-wrap">
        <input aria-label="Payroll month" type="month" value={month} onChange={e => setMonth(e.target.value)}
          className="border border-ps-border rounded-lg px-3 py-1.5 text-sm outline-none focus:border-brand" />
        <button onClick={load} disabled={loading} className="px-4 py-1.5 bg-gold text-brand-dark text-xs rounded-lg hover:bg-gold-hover disabled:opacity-50">
          {loading ? "Loading…" : "Load"}
        </button>
      </div>

      {data && (
        <div className="grid grid-cols-2 gap-3">
          {[
            // The PF card shows the CHALLAN, not the contributions. EDLI and the
            // admin charge are remitted on the same challan, and a card headed
            // "PF Challan" showing only the 12% either side was about 1% of PF
            // wages short of what the CA was about to pay — with no line to
            // explain the gap. The two are named underneath so the total can be
            // taken apart again.
            // THE FIGURE CLASS IS SPELLED OUT, NEVER BUILT. This row used to
            // carry `color: "blue"` and render a class built from it, which
            // Tailwind never emitted (it scans SOURCE TEXT), so all four figures
            // fell back to the body colour. Since 10-12-2026 (POST-A-143) the
            // four are ONE ink on purpose: four challans of one kind are told
            // apart by their labels, not by four colours that meant nothing else.
            // Same rule `components/banking/BankBook.tsx` records for its
            // alignment classes.
            {
              label: "PF Challan (Employer + Employee)",
              amount: data.pf_challan_total_paise ?? data.pf_total_paise,
              due: "15th of following month", tone: "text-ps-ink",
              detail: `Contributions ${fmt(data.pf_total_paise ?? 0)} · EDLI ${fmt(data.edli_paise ?? 0)} · Admin ${fmt(data.pf_admin_paise ?? 0)}`,
            },
            { label: "ESI Challan (Employer + Employee)", amount: data.esi_total_paise, due: "15th of following month", tone: "text-ps-ink", detail: "" },
            { label: "PT Challan", amount: data.pt_total_paise, due: "varies by state", tone: "text-ps-ink", detail: "" },
            { label: "TDS — 24Q", amount: data.tds_24q_paise, due: "7th of following month", tone: "text-ps-ink", detail: "" },
          ].map(({ label, amount, due, tone, detail }) => (
            <div key={label} className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
              <p className="text-2xs font-semibold text-ps-label">{label}</p>
              <p className={`text-2xl font-bold mt-1 ${tone}`}>{fmt(amount ?? 0)}</p>
              {detail && <p className="text-3xs text-ps-hint mt-1 font-mono">{detail}</p>}
              <p className="text-3xs text-ps-hint mt-1">Due: {due}</p>
            </div>
          ))}
        </div>
      )}

      {/* apex-payroll-yearend-10: the PF Challan card above shows the FLOORED
          admin charge (the ₹500-per-establishment minimum), while the salary
          register and every payslip PDF show each employee's own unfloored
          0.5% — so the two never footed for a small client the floor actually
          bit. This is the SERVER's own reconciling sentence, rendered
          verbatim, never recomposed here. */}
      {data?.pf_admin_reconciliation && (
        <p className="text-2xs text-ps-label bg-white rounded-xl border border-ps-border px-3 py-2">
          {data.pf_admin_reconciliation}
        </p>
      )}

      {data && (data.one_time_paise ?? 0) !== 0 && (
        <p className="text-2xs text-ps-label">
          {fmt(data.one_time_paise ?? 0)} of the gross this month was one-time
          earnings — a bonus, arrears or a reimbursement — not the recurring
          salary bill. It is the usual reason a month&apos;s challans jump.
        </p>
      )}

      {!data && !loading && (
        loadFailed ? (
          <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
            <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load statutory dues — the request failed or timed out.</p>
            <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
          </div>
        ) : hasLoaded ? (
          // apex-payroll-yearend-09: `{success: true, data: null}` is a
          // genuine, loaded answer — this client simply has no payroll run
          // for this month — and it must not read as the pre-Load prompt
          // below, which would tell a CA to do something they already did.
          <div className="bg-white rounded-xl border border-ps-border p-8 text-center text-ps-hint text-sm shadow-sm">
            No payroll run recorded for {formatMonthYear(month)}
          </div>
        ) : (
          <div className="bg-white rounded-xl border border-ps-border p-8 text-center text-ps-hint text-sm shadow-sm">
            Select a month and click Load to view statutory dues
          </div>
        )
      )}
    </div>
  );
}

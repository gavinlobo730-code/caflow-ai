"use client";

import { CreditRiskSelect, CreditRiskUnsaid, type CreditRisk } from "@/components/reports/CreditRisk";
import { ReportHeader } from "@/components/reports/ReportsFrame";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  RefreshCw, AlertTriangle, Info, Loader2, Check,
} from "lucide-react";
import {
  api, type ApiResp, type AgeingSchedule, type AgeingTable, type AgeingDocument,
  type AdvanceCurrencyLine, type AgeingAdvance, type AgeingDetail, type AgeingClassifyBody, type AgeingParty,
} from "@/lib/api";
import { formatMoney, formatPaise } from "@/lib/services/formatting";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { useClientNav } from "@/lib/workspace/ClientNavContext";

import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { Callout, GapList } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import type { Column } from "@/lib/table/types";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { SectionPlaceholder } from "@/components/ui/page-frame";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
/**
 * Trade Receivables and Trade Payables ageing schedules — the notes to the
 * balance sheet required by Schedule III to the Companies Act 2013 as amended
 * by MCA Notification G.S.R. 207(E) of 24 March 2021 (Division I).
 *
 * ZERO BUSINESS LOGIC HERE. Every figure comes from
 * /api/accounting/schedule-iii/ageing, which is computed by
 * public.schedule_iii_ageing (migration 303) with domain/reporting/ageing.py as
 * its pinned twin. This file decides layout and nothing else — it does not know
 * what six months means, which enterprises are MSME, or which row a document
 * belongs in, and it must not learn.
 *
 * THREE THINGS ON THIS SCREEN ARE DELIBERATE AND EASY TO "TIDY" WRONG:
 *
 *  1. The two tables have DIFFERENT columns. Receivables age in five prescribed
 *     buckets from six months, payables in four from one year. Columns are read
 *     off each table's own `buckets`, never hardcoded, so neither can acquire
 *     the other's shape.
 *
 *  2. "Not due" is NOT a prescribed column and is marked as such. Every
 *     outstanding amount must appear somewhere for the total to tie to the
 *     balance sheet, and folding not-yet-due balances into "less than 6 months"
 *     overstates the ageing of a current book. Both figures are here so a filer
 *     can present either shape.
 *
 *  3. Unclassified vendors are shown ABOVE the payables table, not inside it.
 *     IT Act s.43B(h) disallows a deduction for sums payable to a micro or
 *     small enterprise beyond the MSMED s.15 limit unless actually paid, so
 *     calling an unclassified vendor "Others" would change the client's taxable
 *     income. The note is not finished until that list is empty.
 *
 *  4. Unbilled dues sit BESIDE each table and are never aged. Both notes end
 *     "Unbilled dues shall be disclosed separately", and the reason is the same
 *     reason they get no bucket: the tables age from the due date, or where
 *     none is specified the transaction date, and an unbilled due has neither.
 *     The figure is absent rather than zero until somebody records that they
 *     have been through the chart of accounts — an unreviewed nil claims the
 *     client has none when the truth is that nobody has looked.
 */

type Tab = "note" | "receivables" | "payables" | "unbilled";

const TABS: { id: Tab; label: string; hint: string }[] = [
  { id: "note", label: "Schedule III note", hint: "The two prescribed tables" },
  { id: "receivables", label: "Receivables detail", hint: "Open invoices, and what to mark" },
  { id: "payables", label: "Payables detail", hint: "Open bills, and what to mark" },
  { id: "unbilled", label: "Unbilled dues", hint: "Which accounts hold them, and the review that lets the figure be printed" },
];

/** An account a CA can mark. Only assets and liabilities are offered: accrued
 *  income is an asset and accrued expenses are a liability, and the database
 *  CHECK refuses anything else — the P&L leg of an accrual is not the due, and
 *  marking it would double the disclosure. */
type MarkableAccount = {
  id: string;
  account_code: string;
  account_name: string;
  account_type: string;
  unbilled_dues_side: "receivable" | "payable" | null;
};

type MsmeStatus = NonNullable<AgeingClassifyBody["msme_status"]>;

/** Four values and an empty one, because "not classified" is a real state the
 *  CA can return a vendor to — not an absence of a choice. Medium is labelled
 *  with where it lands: MSMED s.22 and s.2(n) both stop at small, so a medium
 *  enterprise is registered and still belongs in Others. */
const MSME_OPTIONS: { value: "" | MsmeStatus; label: string }[] = [
  { value: "", label: "Not classified" },
  { value: "micro", label: "Micro" },
  { value: "small", label: "Small" },
  { value: "medium", label: "Medium (→ Others)" },
  { value: "not_registered", label: "Not registered under MSMED" },
];



function Amount({ paise }: { paise: number }) {
  return (
    <span className={paise ? "tabular-nums text-ps-ink" : "tabular-nums text-ps-hint"}>
      {paise ? formatPaise(paise) : "—"}
    </span>
  );
}

/** One prescribed table. Columns come from the payload, never from this file. */
function ScheduleTable({ table }: { table: AgeingTable }) {
  return (
    <div role="region" aria-label="Ageing schedule" tabIndex={0} className="overflow-x-auto focus:outline-hidden focus-visible:ring-2 focus-visible:ring-brand">
      <table className="w-full text-2xs border-collapse">
        <thead>
          <tr className="border-b border-ps-border bg-ps-bg">
            <th className="text-left font-medium text-ps-label px-4 py-2.5 min-w-[280px] max-sm:min-w-[150px] max-lg:sticky max-lg:left-0 max-lg:z-[1] max-lg:shadow-[inset_-1px_0_0_theme(colors.ps.border)] max-lg:bg-white">
              Particulars
            </th>
            {table.buckets.map((b) => (
              <th
                key={b.key}
                className={`text-right font-medium px-3 py-2.5 whitespace-nowrap ${
                  b.prescribed ? "text-ps-label" : "text-ps-label italic border-r border-dashed border-ps-border"
                }`}
              >
                {b.label}
                {!b.prescribed && <sup className="ml-0.5">†</sup>}
              </th>
            ))}
            <th className="text-right font-semibold text-ps-body px-4 py-2.5">Total</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-ps-border">
          {table.rows.map((r) => (
            <tr key={r.key} className="hover:bg-ps-bg">
              <td className="px-4 py-2.5 text-ps-body max-lg:sticky max-lg:left-0 max-lg:z-[1] max-lg:shadow-[inset_-1px_0_0_theme(colors.ps.border)] max-lg:bg-white">{r.label}</td>
              {table.buckets.map((b) => (
                <td
                  key={b.key}
                  className={`text-right px-3 py-2.5 ${
                    b.prescribed ? "" : "border-r border-dashed border-ps-border bg-ps-bg"
                  }`}
                >
                  <Amount paise={r.amounts[b.key] ?? 0} />
                </td>
              ))}
              <td className="text-right px-4 py-2.5 font-medium">
                <Amount paise={r.total_paise} />
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t-2 border-ps-border bg-ps-bg">
            <td className="px-4 py-2.5 font-semibold text-ps-ink max-lg:sticky max-lg:left-0 max-lg:z-[1] max-lg:shadow-[inset_-1px_0_0_theme(colors.ps.border)] max-lg:bg-ps-bg">Total</td>
            {table.buckets.map((b) => (
              <td key={b.key} className="text-right px-3 py-2.5 font-semibold">
                <Amount paise={table.column_totals[b.key] ?? 0} />
              </td>
            ))}
            <td className="text-right px-4 py-2.5 font-semibold">
              <Amount paise={table.total_paise} />
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

export default function ClientAgeingSchedulePage() {
  // Not useParams(): apps/web is a static export and Cloudflare's 200-rewrite
  // serves the pre-rendered "_placeholder" HTML for every real client URL.
  const { clientId } = useClientNav();

  // Reports lists Receivables ageing and Payables ageing as two reports of this page: its address names the side to open on.
  const askedTab = useSearchParams().get("tab");
  const [tab, setTab] = useState<Tab>(() => (TABS.some((t) => t.id === askedTab) ? (askedTab as Tab) : "note"));
  // India's day, not the browser's. A note to a balance sheet is aged against ONE date, so a blank box or text that is not a date is NOT read: the server answers a missing date as at
  // today, which put today's figures under a box that said nothing (or said, in its own sentence, that it was not a date).
  const [asOf, setAsOf] = useState<string>(todayIstISO());
  const dates = useDateProblems();
  // The LATEST reading asked for, per kind. A slow answer for a date the box no longer holds (cleared, or changed) arrives after the screen has moved on, and used to be drawn over it: the
  // old schedule under a cleared box, beside the note that says nothing is shown. An answer that is not the latest asked for is dropped.
  const latestSchedule = useRef(0);
  const latestDetail = useRef(0);
  const [schedule, setSchedule] = useState<AgeingSchedule | null>(null);
  const [invoices, setInvoices] = useState<AgeingDocument[] | null>(null);
  const [bills, setBills] = useState<AgeingDocument[] | null>(null);
  // The same ageing one line per customer or supplier, added up by the server (POST-A-707); which way it is read is kept in
  // the address, so it can be linked and saved under My reports.
  const [arParties, setArParties] = useState<AgeingParty[] | null>(null);
  const [apParties, setApParties] = useState<AgeingParty[] | null>(null);
  const params = useSearchParams();
  const router = useRouter();
  const byParty = params.get("by") === "party";
  const readBy = (party: boolean) => {
    const q = new URLSearchParams(params.toString());
    if (party) q.set("by", "party"); else q.delete("by");
    router.replace(`?${q.toString()}`, { scroll: false });
  };
  // The advances section (PUR-24), kept beside the rows rather than folded
  // into them: an advance is not an open document and must never enter the
  // buckets. Held per side because the two reconcile to different accounts.
  const [arAdvances, setArAdvances] = useState<AdvanceSection | null>(null);
  const [apAdvances, setApAdvances] = useState<AdvanceSection | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  const [accounts, setAccounts] = useState<MarkableAccount[] | null>(null);
  const [reviewNote, setReviewNote] = useState("");

  const load = useCallback(async () => {
    if (!clientId) return;
    const mine = ++latestSchedule.current;
    // No date, no reading, and nothing left on the screen from the last one.
    if (!asOf) { setSchedule(null); setError(null); setDetailError(null); setLoading(false); return; }
    setLoading(true);
    setError(null);
    try {
      const r = await api.accounting.scheduleIiiAgeing(clientId, asOf) as ApiResp<AgeingSchedule>;
      if (mine !== latestSchedule.current) return;
      if (!r.success) throw new Error(r.error ?? "Could not build the ageing schedule");
      // The page reads `schedule.receivables.*` and `schedule.payables.*` (POST-A-360): a schedule without both tables is no schedule.
      const sched = objectOrNull<AgeingSchedule>(r.data);
      if (!sched || !objectOrNull(sched.receivables) || !objectOrNull(sched.payables)) {
        throw new Error("The ageing schedule came back in a shape this screen cannot read.");
      }
      setSchedule(sched);
    } catch (e) {
      if (mine !== latestSchedule.current) return;
      setError(e instanceof Error ? e.message : "Could not build the ageing schedule");
    } finally {
      if (mine === latestSchedule.current) setLoading(false);
    }
  }, [clientId, asOf]);

  const loadDetail = useCallback(async () => {
    if (!clientId || !asOf) return;
    const mine = ++latestDetail.current;
    setDetailError(null);
    try {
      const [ar, ap] = await Promise.all([
        api.ageing.receivables(clientId, asOf),
        api.ageing.payables(clientId, asOf),
      ]);
      if (mine !== latestDetail.current) return;
      setInvoices(ar.success ? ar.data.invoices ?? [] : []);
      setBills(ap.success ? ap.data.bills ?? [] : []);
      // A server one deploy behind sends no party lines: null, said in words, never an empty list that reads as "none open".
      setArParties(ar.success && Array.isArray(ar.data.by_customer) ? ar.data.by_customer : null);
      setApParties(ap.success && Array.isArray(ap.data.by_vendor) ? ap.data.by_vendor : null);
      setArAdvances(ar.success ? {
        advances: ar.data.advances ?? [],
        total_advances_paise: ar.data.total_advances_paise ?? 0,
        total_outstanding_paise: ar.data.total_outstanding_paise ?? 0,
        journals: arrayOrEmpty(ar.data.journals_on_account),
        total_journals_paise: ar.data.total_journals_on_account_paise ?? 0,
        net_paise: ar.data.net_receivable_paise ?? ar.data.total_outstanding_paise ?? 0,
        noDueDate: ar.data.no_due_date_note ?? null,
        gaps: ar.data.advance_gaps ?? [],
        byCurrency: ar.data.advances_by_currency ?? [],
      } : null);
      setApAdvances(ap.success ? {
        advances: ap.data.advances ?? [],
        total_advances_paise: ap.data.total_advances_paise ?? 0,
        total_outstanding_paise: ap.data.total_outstanding_paise ?? 0,
        journals: arrayOrEmpty(ap.data.journals_on_account),
        total_journals_paise: ap.data.total_journals_on_account_paise ?? 0,
        net_paise: ap.data.net_payable_paise ?? ap.data.total_outstanding_paise ?? 0,
        noDueDate: ap.data.no_due_date_note ?? null,
        gaps: ap.data.advance_gaps ?? [],
        byCurrency: ap.data.advances_by_currency ?? [],
      } : null);
      if (!ar.success) setDetailError(ar.error ?? "Could not load the open invoices");
      else if (!ap.success) setDetailError(ap.error ?? "Could not load the open bills");
    } catch (e) {
      if (mine !== latestDetail.current) return;
      setDetailError(e instanceof Error ? e.message : "Could not load the open documents");
    }
  }, [clientId, asOf]);

  /** The client's asset and liability accounts, read directly — this is a read,
   *  and RLS governs it (see CLAUDE.md on the frontend's second data path). The
   *  WRITE goes through the guarded classify endpoint, because marking an
   *  account puts its balance into a statutory disclosure. */
  const loadAccounts = useCallback(async () => {
    if (!clientId) return;
    setDetailError(null);
    try {
      const sb = getSupabaseClient();
      // Paged: an account past PostgREST's silent ~1000-row cut could not be marked, and marking puts
      // its balance into a statutory disclosure. `.order("id")` is the unique tiebreaker the OFFSET
      // paging needs, since an account code is only unique within one chart.
      const { data, error: err } = await selectAll<MarkableAccount>(() => sb
        .from("chart_of_accounts")
        .select("id, account_code, account_name, account_type, unbilled_dues_side")
        // A firm-level account (client_id IS NULL) is allowed on any of the
        // firm's entries and is just as markable as one scoped to this
        // client — see CLAUDE.md on chart_of_accounts tenancy.
        .or(`client_id.eq.${clientId},client_id.is.null`)
        .in("account_type", ["Asset", "Liability"])
        .eq("is_active", true)
        .order("account_code")
        .order("id"));
      if (err) throw new Error(err.message);
      setAccounts(data);
    } catch (e) {
      setDetailError(e instanceof Error ? e.message : "Could not load the chart of accounts");
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if ((tab === "receivables" || tab === "payables")
        && invoices === null && bills === null) loadDetail();
  }, [tab, invoices, bills, loadDetail]);
  useEffect(() => {
    if (tab === "unbilled" && accounts === null) loadAccounts();
  }, [tab, accounts, loadAccounts]);

  /** Mark or un-mark one account, then rebuild the note so the figure moves. */
  const markAccount = useCallback(async (
    account: MarkableAccount, side: "receivable" | "payable" | null,
  ) => {
    setSaving(account.id);
    setDetailError(null);
    try {
      const r = await api.accounting.classifyForAgeing({
        client_id: clientId, target: "account", target_id: account.id,
        unbilled_dues_side: side,
      });
      if (!r.success) throw new Error(r.error ?? "Could not mark the account");
      await Promise.all([load(), loadAccounts()]);
    } catch (e) {
      setDetailError(e instanceof Error ? e.message : "Could not mark the account");
    } finally {
      setSaving(null);
    }
  }, [clientId, load, loadAccounts]);

  /** Record — or withdraw — the review that lets the figure be printed. */
  const setReviewed = useCallback(async (reviewed: boolean) => {
    setSaving("review");
    setDetailError(null);
    try {
      const r = await api.accounting.reviewUnbilledDues({
        client_id: clientId, reviewed, note: reviewNote.trim() || null,
      });
      if (!r.success) throw new Error(r.error ?? "Could not record the review");
      setReviewNote("");
      await load();
    } catch (e) {
      setDetailError(e instanceof Error ? e.message : "Could not record the review");
    } finally {
      setSaving(null);
    }
  }, [clientId, reviewNote, load]);

  /** Record one classification, then rebuild the note so the figures move. */
  const classify = useCallback(async (
    key: string,
    body: Parameters<typeof api.accounting.classifyForAgeing>[0],
  ) => {
    setSaving(key);
    setDetailError(null);
    try {
      const r = await api.accounting.classifyForAgeing(body);
      if (!r.success) throw new Error(r.error ?? "Could not record the classification");
      // The note always: the mark changes which ROW of the note the amount is
      // in. The detail lists only if they are already open — a classification
      // made from the note tab has no toggle on screen to refresh, and
      // refetching them there would be two requests for nothing.
      await Promise.all(
        (invoices !== null || bills !== null) ? [load(), loadDetail()] : [load()]);
    } catch (e) {
      setDetailError(e instanceof Error ? e.message : "Could not record the classification");
    } finally {
      setSaving(null);
    }
  }, [load, loadDetail, invoices, bills]);

  const unclassified = schedule?.payables?.unclassified_vendors ?? [];

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-5">
      <div className="flex items-start justify-between gap-4 max-md:flex-col max-md:gap-3">
        <div className="min-w-0">
          <ReportHeader id={tab === "payables" ? "ap-ageing" : "ar-ageing"} />
          <p className="text-2xs text-ps-hint mt-1">
            {schedule?.statute ??
              "Schedule III to the Companies Act 2013, as amended by MCA Notification G.S.R. 207(E) dated 24 March 2021"}
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0 max-md:flex-wrap">
          <label htmlFor="ageing-as-at" className="text-2xs text-ps-label">As at</label>
          <DateInput id="ageing-as-at" aria-label="Ageing as at"
            value={asOf}
            onChange={(v) => { setAsOf(v); latestDetail.current += 1; setInvoices(null); setBills(null); setArParties(null); setApParties(null); setArAdvances(null); setApAdvances(null); }}
            onStateChange={dates.watch("asOf", "As at")}
            size="sm" className="text-ps-body text-2xs w-auto"
          />
          <button
            onClick={() => { setInvoices(null); setBills(null); setArParties(null); setApParties(null); setArAdvances(null); setApAdvances(null); load(); }}
            className="flex items-center gap-1.5 text-2xs text-ps-label hover:text-ps-body border border-ps-border rounded-lg px-2.5 py-1.5"
          >
            <RefreshCw size={12} /> Refresh
          </button>
        </div>
      </div>

      <div className="flex gap-1 border-b border-ps-border ps-tabs">
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            title={t.hint}
            className={`text-2xs px-3 py-2 border-b-2 -mb-px transition-colors ${
              tab === t.id
                ? "border-brand text-brand font-medium"
                : "border-transparent text-ps-hint hover:text-ps-label"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {loading && (
        <SectionPlaceholder label="Building the schedule" rows={5} cols={6} />
      )}

      {error && <Callout tone="problem">{error}</Callout>}

      {!asOf && (
        <Callout tone="note">
          As at: enter the date this schedule is as at. It is aged against one date, so nothing is shown until the box holds one{dates.first ? " (the box says why it cannot read what it holds)" : ""}.
        </Callout>
      )}

      {detailError && (
        <div className="flex items-start gap-2.5 bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3">
          <AlertTriangle size={14} className="text-state-attention shrink-0 mt-0.5" />
          <p className="text-2xs text-state-attention">{detailError}</p>
        </div>
      )}

      {!loading && !error && schedule && (
        <>
          {/* The gaps, always visible — they are what stops the note being signed. */}
          <GapList gaps={schedule.gaps} tone="attention" />

          {tab === "note" && (
            <div className="space-y-5">
              <section className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
                <div className="px-4 py-3 border-b border-ps-border">
                  <p className="text-xs font-semibold text-ps-body">
                    {schedule.receivables.title}
                  </p>
                  <p className="text-3xs text-ps-hint mt-0.5">
                    Outstanding for the following periods from {formatDate(schedule.ageing_from)}.
                  </p>
                </div>
                <ScheduleTable table={schedule.receivables} />
                <CreditRiskUnsaid table={schedule.receivables} onOpen={() => setTab("receivables")} />
                <UnbilledLine table={schedule.receivables}
                              reviewedOn={schedule.unbilled_reviewed_on}
                              onReview={() => setTab("unbilled")} />
              </section>

              {unclassified.length > 0 && (
                <section className="bg-white rounded-xl border border-state-attention-border overflow-hidden">
                  <div className="px-4 py-3 border-b border-state-attention-border bg-state-attention-surface/50">
                    <p className="text-xs font-semibold text-ps-body">
                      Classify these vendors before signing the payables note
                    </p>
                    <p className="text-3xs text-ps-hint mt-0.5">
                      {formatPaise(schedule.payables.unclassified_paise)} across{" "}
                      {unclassified.length} vendor{unclassified.length === 1 ? "" : "s"} is in
                      neither row. Micro and small are row (i); medium and unregistered are
                      Others (MSMED s.22, s.2(n)).
                    </p>
                  </div>
                  <div className="divide-y divide-ps-border">
                    {unclassified.map((v) => (
                      <div key={v.vendor_id ?? v.vendor_name}
                           className="px-4 py-2.5 flex items-center gap-4 max-sm:flex-wrap max-sm:justify-between max-sm:gap-y-1.5">
                        <p className="text-2xs text-ps-body flex-1 min-w-0 truncate max-sm:basis-full max-sm:whitespace-normal">
                          {v.vendor_name}
                        </p>
                        <p className="text-2xs tabular-nums text-ps-label">
                          {formatPaise(v.outstanding_paise)}
                        </p>
                        <MsmeSelect
                          value=""
                          busy={saving === `vendor:${v.vendor_id}`}
                          onChange={(value) => classify(`vendor:${v.vendor_id}`, {
                            client_id: clientId, target: "vendor",
                            target_id: v.vendor_id ?? "",
                            msme_status: value === "" ? null : value,
                          })}
                        />
                      </div>
                    ))}
                  </div>
                </section>
              )}

              <section className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
                <div className="px-4 py-3 border-b border-ps-border">
                  <p className="text-xs font-semibold text-ps-body">
                    {schedule.payables.title}
                  </p>
                  <p className="text-3xs text-ps-hint mt-0.5">
                    Four prescribed columns, from one year — deliberately not the receivables&apos;
                    five. Row (i), headed MSME, is read with the balance sheet&apos;s own line, dues of micro enterprises and small enterprises.
                  </p>
                </div>
                <ScheduleTable table={schedule.payables} />
                <UnbilledLine table={schedule.payables}
                              reviewedOn={schedule.unbilled_reviewed_on}
                              onReview={() => setTab("unbilled")} />
              </section>

              <div className="flex items-start gap-2.5 bg-ps-bg border border-ps-border rounded-xl px-4 py-3">
                <Info size={13} className="text-ps-hint shrink-0 mt-0.5" />
                <p className="text-3xs text-ps-label">
                  <span className="font-medium">†</span> &ldquo;Not due&rdquo; is not one of the
                  prescribed columns. It is shown separately because folding not-yet-due balances
                  into the first bucket overstates the ageing of a current book. To present the
                  prescribed table, add it into the first column — the row totals are the same
                  number either way.
                </p>
              </div>
            </div>
          )}

          {(tab === "receivables" || tab === "payables") && (
            <>
              {/* A PDF of the very ageing the tables below show (accounting-16): the
                  server calls the same report function this tab loaded, so the
                  file and the screen cannot differ. These are the OPERATIONAL
                  buckets; the statutory note is the first tab. */}
              <div className="flex justify-end">
                <ReportExportButtons
                  report={tab === "receivables" ? "ar-ageing" : "ap-ageing"}
                  clientId={clientId} params={{ as_of: asOf }}
                  disabled={(tab === "receivables" ? invoices : bills) === null} />
              </div>
              <AdvancesPanel
                kind={tab}
                section={tab === "receivables" ? arAdvances : apAdvances}
              />
              {(tab === "receivables" ? arAdvances : apAdvances)?.noDueDate && (
                <p className="text-2xs text-ps-label">{(tab === "receivables" ? arAdvances : apAdvances)?.noDueDate}</p>
              )}
              <div role="group" aria-label="Read the ageing" className="flex w-fit overflow-hidden rounded border border-ps-border text-xs">
                <button type="button" aria-pressed={!byParty} onClick={() => readBy(false)}
                  className={`px-3 py-1 font-medium ${!byParty ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>
                  {tab === "receivables" ? "By invoice" : "By bill"}
                </button>
                <button type="button" aria-pressed={byParty} onClick={() => readBy(true)}
                  className={`border-l border-ps-border px-3 py-1 font-medium ${byParty ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>
                  {tab === "receivables" ? "By customer" : "By supplier"}
                </button>
              </div>
              {byParty ? (
                <PartyList kind={tab} lines={tab === "receivables" ? arParties : apParties}
                  loaded={(tab === "receivables" ? invoices : bills) !== null} />
              ) : (
                <DocumentList
                  kind={tab}
                  rows={(tab === "receivables" ? invoices : bills) ?? null}
                  saving={saving}
                  onClassify={classify}
                  clientId={clientId}
                  credit={schedule.credit_risks}
                />
              )}
            </>
          )}

          {tab === "unbilled" && (
            <UnbilledPanel
              accounts={accounts}
              reviewedOn={schedule.unbilled_reviewed_on}
              note={reviewNote}
              onNote={setReviewNote}
              saving={saving}
              onMark={markAccount}
              onReviewed={setReviewed}
            />
          )}
        </>
      )}
    </div>
  );
}

/** Beside the table, never inside it. Both notes end "Unbilled dues shall be
 *  disclosed separately", and an unbilled due has no due date to age from — a
 *  bucket here would be an invented one. */
function UnbilledLine({ table, reviewedOn, onReview }: {
  table: AgeingTable; reviewedOn: string | null; onReview: () => void;
}) {
  const paise = table.unbilled_dues_paise;
  return (
    <div className="px-4 py-2.5 border-t border-ps-border">
      <div className="flex items-center gap-2">
        <p className="text-3xs text-ps-label flex-1">
          Unbilled dues <span className="text-ps-hint">(disclosed separately)</span>
        </p>
        {paise === null ? (
          <button onClick={onReview}
            className="text-3xs border border-state-attention-border bg-state-attention-surface text-state-attention rounded-md px-2 py-0.5 hover:bg-state-attention-hover">
            Not reviewed — review the accounts
          </button>
        ) : (
          <p className="text-3xs tabular-nums text-ps-ink font-medium">
            {formatPaise(paise)}
          </p>
        )}
      </div>
      {/* What the figure is made of. A CA signing the note needs to see which
          accounts it came from, and it is a handful of them. */}
      {table.unbilled_accounts.length > 0 && (
        <div className="mt-1.5 space-y-0.5">
          {table.unbilled_accounts.map((a) => (
            <div key={a.account_id} className="flex items-center gap-2 pl-3">
              <span className="text-3xs text-ps-hint tabular-nums">{a.account_code}</span>
              <span className="text-3xs text-ps-hint flex-1 truncate max-sm:whitespace-normal">{a.account_name}</span>
              <span className={`text-3xs tabular-nums ${
                a.balance_paise < 0 ? "text-state-problem" : "text-ps-hint"}`}>
                {formatPaise(a.balance_paise)}
              </span>
            </div>
          ))}
        </div>
      )}
      {paise !== null && reviewedOn && (
        <p className="text-3xs text-ps-hint mt-1">
          Chart of accounts reviewed {reviewedOn}
          {table.unbilled_accounts.length === 0 && " — no account holds unbilled dues"}
        </p>
      )}
    </div>
  );
}

function MsmeSelect({ value, busy, onChange }: {
  value: "" | MsmeStatus; busy: boolean; onChange: (v: "" | MsmeStatus) => void;
}) {
  return (
    <div className="relative flex items-center">
      <Select aria-label="MSME status of this supplier"
        value={value}
        disabled={busy}
        onChange={(e) => onChange(e.target.value as "" | MsmeStatus)}
        size="sm" className="w-auto py-1.5 pl-2.5 text-2xs text-ps-body"
      >
        {MSME_OPTIONS.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </Select>
      {busy && <Loader2 size={11} className="ml-1.5 shrink-0 animate-spin text-ps-hint" />}
    </div>
  );
}

/** What the ageing report owes its control account. Held per side because the
 *  two reconcile to different accounts and mean opposite things. */
type AdvanceSection = {
  advances: AgeingAdvance[];
  total_advances_paise: number;
  total_outstanding_paise: number;
  /** Manual journals that name a party and no document (POST-B-180): on their statement and in the ledger, in no bucket. */
  journals: NonNullable<AgeingDetail<"invoices">["journals_on_account"]>;
  total_journals_paise: number;
  /** Documents outstanding less the advances — the tie-up figure, computed
   *  server-side (CLAUDE.md: zero business logic in the frontend). */
  net_paise: number;
  /** What the report says about the documents with no due date, or null. */
  noDueDate: string | null;
  gaps: string[];
  /** What is left in each currency, only where an advance is in a foreign one. */
  byCurrency: AdvanceCurrencyLine[];
};

/** An amount in its own currency, with that currency's own decimals, or a sentence where it is not on record. */
function asBilled(minor: number | null | undefined, currency: string, minorUnit: number | null | undefined): string {
  return minor === null || minor === undefined ? `amount in ${currency} not on record` : formatMoney(minor, currency, minorUnit ?? null);
}

/**
 * MONEY THAT HAS MOVED WITH NO DOCUMENT TO SIT AGAINST (PUR-24).
 *
 * A payment made to a supplier before the bill arrives, or a receipt taken
 * from a customer before the invoice is raised, is real cash that the journal
 * has already put through Trade Payables or Trade Receivables. The ageing
 * listed open documents only, so it could not be tied to the control account
 * and legitimately disagreed with the party statement — which debits or
 * credits every payment and receipt.
 *
 * Shown ABOVE the documents and never inside them. A supplier advance is an
 * ASSET and a customer advance a LIABILITY, so folding either into the buckets
 * would misstate the very Schedule III note this screen builds; the reconciling
 * line is the whole point of the panel.
 */
function AdvancesPanel({ kind, section }: {
  kind: "receivables" | "payables";
  section: AdvanceSection | null;
}) {
  if (section === null) return null;
  const isAr = kind === "receivables";
  const control = isAr ? "Trade Receivables" : "Trade Payables";
  const noun = isAr ? "customer advance" : "supplier advance";
  // What is left of an issued credit or debit note stands in the account the way an advance does, so it is on this list and says what it is (POST-A-585).
  const withNotes = section.advances.some((a) => a.kind);

  return (
    <section className="bg-white rounded-xl border border-ps-border overflow-hidden mb-5 shadow-sm">
      <div className="px-4 py-3 border-b border-ps-border">
        <p className="text-xs font-semibold text-ps-body">
          {isAr ? "Advances received" : "Advances paid"} — on account
        </p>
        <p className="text-3xs text-ps-hint mt-0.5">
          {section.advances.length === 0
            ? `No ${noun} is outstanding, so the documents below are the whole of ${control}.`
            : `A ${noun} has no document to age against. It is listed here, outside the `
              + `buckets — ${isAr ? "an advance received is a liability" : "an advance paid is an asset"}, `
              + `and adding it to the ${isAr ? "receivables" : "payables"} note would misstate it.`}
        </p>
      </div>

      {section.gaps.length > 0 && (
        <div className="px-4 py-3 bg-state-attention-surface/60 border-b border-state-attention-border space-y-1.5">
          {section.gaps.map((g, i) => (
            <div key={i} className="flex items-start gap-2">
              <AlertTriangle size={12} className="text-state-attention shrink-0 mt-0.5" />
              <p className="text-3xs text-state-attention">{g}</p>
            </div>
          ))}
        </div>
      )}

      {section.advances.length > 0 && (
        <div role="region" aria-label={isAr ? "Receipts not set against an invoice" : "Payments not set against a bill"} tabIndex={0} className="overflow-x-auto focus:outline-hidden focus-visible:ring-2 focus-visible:ring-brand">
          <table className="w-full text-2xs">
            <thead>
              <tr className="border-b border-ps-border text-left text-ps-label bg-ps-bg">
                <th className="font-medium px-4 py-2">{isAr ? "Receipt" : "Payment"}{withNotes ? " or note" : ""}</th>
                <th className="font-medium px-3 py-2">{isAr ? "Customer" : "Vendor"}</th>
                <th className="font-medium px-3 py-2">Date</th>
                <th className="font-medium px-3 py-2 text-right">Unapplied</th>
                <th className="font-medium px-3 py-2 text-right">Days old</th>
                <th className="font-medium px-4 py-2">Bucket</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {section.advances.map((a) => (
                <tr key={a.document_id} className="hover:bg-ps-bg">
                  <td className="px-4 py-2 text-ps-body">
                    {a.document_no || "—"}
                    {a.kind && <span className="ml-1.5 text-3xs text-ps-hint">{a.kind === "credit_note" ? "credit note" : "debit note"}</span>}
                    {a.txn_currency && (
                      <span className="ml-1.5 text-3xs text-ps-hint">{a.txn_currency}</span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-ps-label truncate max-w-[180px]">
                    {a.party_name || "—"}
                  </td>
                  <td className="px-3 py-2 text-ps-label">{formatDate(a.document_date)}</td>
                  <td className="px-3 py-2 text-right tabular-nums text-ps-ink">
                    {formatPaise(a.unapplied_paise)}
                    {a.txn_currency && a.unapplied_foreign_minor !== undefined && (
                      <p className="text-3xs text-ps-hint">{asBilled(a.unapplied_foreign_minor, a.txn_currency, a.minor_unit)}</p>
                    )}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-ps-label">{a.days_old}</td>
                  <td className="px-4 py-2 text-ps-hint">{a.aging_bucket}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {section.byCurrency.length > 0 && (
        <div className="px-4 py-3 border-t border-ps-border space-y-1">
          <p className="text-3xs font-semibold text-ps-label">Not set against anything yet, by currency</p>
          {section.byCurrency.map((line) => (
            <div key={line.currency} className="flex justify-between text-2xs text-ps-label">
              <span>{line.currency} ({line.documents} {line.documents === 1 ? noun : `${noun}s`})</span>
              <span className="tabular-nums">
                {line.currency !== "INR" && <>{asBilled(line.unapplied_foreign_minor, line.currency, line.minor_unit)}, carried at </>}
                {formatPaise(line.unapplied_base_paise)}
              </span>
            </div>
          ))}
        </div>
      )}

      {section.journals.length > 0 && (
        <div className="px-4 py-3 border-t border-ps-border space-y-1">
          <p className="text-3xs font-semibold text-ps-label">Manual journals that name a {isAr ? "customer" : "supplier"} and no {isAr ? "invoice" : "bill"}</p>
          {section.journals.map((j) => (
            <div key={`${j.entry_id}-${j.party_id}-${j.lowers_paise}`} className="flex justify-between gap-3 text-2xs text-ps-label">
              <span>{j.party_name || "—"}, {formatDate(j.entry_date)}, {j.entry_no || "no number"}</span>
              <span className="tabular-nums">{formatPaise(j.lowers_paise)}</span>
            </div>
          ))}
        </div>
      )}

      {/* THE TIE-UP. Three lines, in the order a CA checks them. */}
      <div className="px-4 py-3 border-t border-ps-border bg-ps-bg space-y-1">
        <div className="flex justify-between text-2xs text-ps-label">
          <span>{isAr ? "Open invoices" : "Open bills"}</span>
          <span className="tabular-nums">{formatPaise(section.total_outstanding_paise)}</span>
        </div>
        <div className="flex justify-between text-2xs text-ps-label">
          <span>Less advances on account</span>
          <span className="tabular-nums">({formatPaise(section.total_advances_paise)})</span>
        </div>
        {section.journals.length > 0 && (
          <div className="flex justify-between text-2xs text-ps-label">
            <span>Less manual journals against no {isAr ? "invoice" : "bill"} ({section.journals.length})</span>
            <span className="tabular-nums">({formatPaise(section.total_journals_paise)})</span>
          </div>
        )}
        <div className="flex justify-between text-2xs font-semibold text-ps-ink pt-1 border-t border-ps-border">
          <span>{control}</span>
          <span className="tabular-nums">{formatPaise(section.net_paise)}</span>
        </div>
      </div>
    </section>
  );
}

/**
 * The per-document ageing that sits behind the note, with the two marks the
 * note needs. Its buckets are the OPERATIONAL ones the collections view uses
 * (0-30 / 31-60 / 61-90 / 90+ days), not the statutory ones — a different
 * question, deliberately answered differently.
 *
 * THROUGH THE SHARED DataTable, not a hand-rolled `rows.map` (apex-accounting-
 * reports-05). A real book has thousands of open documents — 5,655 for one
 * Apex client — and the old table built a row and up to two MarkToggle
 * buttons for every single one on every render, unpaged and unsorted (server
 * order: 147, 508, 506, 250… days overdue, no pattern). The fetch alone was
 * 8.8s and a single click took 27.1s to register because the main thread was
 * replaying all 5,655 rows. DataTable's own `page.rows.map`
 * (lib/table/useDataTable → lib/table/process.ts) slices to one page BEFORE
 * building cells, so a column's `render` — MarkToggle included — is only ever
 * constructed for the 50-100 rows on screen, never the whole set; search and
 * sort still run over the full array, which is cheap, and the DOM is not.
 */
/** The ageing one line per customer or supplier: the server's own lines, each the party's open documents added up in the
 *  report's buckets (POST-A-707). Nothing is added up here; the buckets are read in the order the server sends them. */
function PartyList({ kind, lines, loaded }: { kind: "receivables" | "payables"; lines: AgeingParty[] | null; loaded: boolean }) {
  const isAr = kind === "receivables";
  if (!loaded) return <LoadingRegion label="Reading the ageing"><SkeletonText lines={4} /></LoadingRegion>;
  if (lines === null) {
    return <Callout tone="attention">The server did not send the ageing by {isAr ? "customer" : "supplier"}. Read it by {isAr ? "invoice" : "bill"} meanwhile.</Callout>;
  }
  if (lines.length === 0) return <p className="text-sm text-ps-hint">Nothing is open on this date.</p>;
  const keys = Object.keys(lines[0].buckets);
  const label = (k: string) => (k === "not_due" ? "Not due" : `${k} days`);
  return (
    <div role="region" aria-label={isAr ? "What each customer owes, by age" : "What is owed to each supplier, by age"} tabIndex={0} className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm focus:outline-hidden focus-visible:ring-2 focus-visible:ring-brand">
      <table className="w-full text-xs">
        <thead>
          <tr className="border-b border-ps-border bg-ps-bg text-3xs text-ps-label">
            <th className="px-4 py-2 text-left font-semibold">{isAr ? "Customer" : "Supplier"}</th>
            <th className="px-3 py-2 text-right font-semibold max-sm:hidden">{isAr ? "Invoices" : "Bills"}</th>
            {keys.map((k) => <th key={k} className="whitespace-nowrap px-3 py-2 text-right font-semibold max-sm:hidden">{label(k)} (₹)</th>)}
            <th className="px-4 py-2 text-right font-semibold">Total (₹)</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => (
            <tr key={l.party_id ?? "none"} className="border-b border-ps-border last:border-0">
              <td className="px-4 py-2 text-ps-body">{l.party_name || (l.party_id ? "—" : `No ${isAr ? "customer" : "supplier"} recorded`)}</td>
              <td className="px-3 py-2 text-right tabular-nums text-ps-label max-sm:hidden">{l.documents}</td>
              {keys.map((k) => <td key={k} className="whitespace-nowrap px-3 py-2 text-right font-mono text-ps-body max-sm:hidden">{l.buckets[k] ? formatPaise(l.buckets[k]) : "—"}</td>)}
              <td className="whitespace-nowrap px-4 py-2 text-right font-mono font-semibold text-ps-ink">{formatPaise(l.total_paise)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DocumentList({ kind, rows, saving, onClassify, clientId, credit }: {
  kind: "receivables" | "payables";
  rows: AgeingDocument[] | null;
  saving: string | null;
  onClassify: (key: string, body: Parameters<typeof api.accounting.classifyForAgeing>[0]) => unknown;
  clientId: string;
  /** The kinds of doubt Schedule III Division II asks for; none for a client on Division I. */
  credit: CreditRisk[] | undefined;
}) {
  const isAr = kind === "receivables";
  const risks = useMemo(() => arrayOrEmpty<CreditRisk>(credit), [credit]);

  const columns = useMemo<Column<AgeingDocument>[]>(() => {
    const cols: Column<AgeingDocument>[] = [
      {
        key: "document_no",
        header: isAr ? "Invoice" : "Bill",
        sortable: true,
        searchable: true,
        accessor: (d) => (isAr ? d.invoice_no : d.bill_no) ?? "",
        render: (d) => (isAr ? d.invoice_no : d.bill_no) || "—",
      },
      {
        key: "party_name",
        header: isAr ? "Customer" : "Vendor",
        sortable: true,
        searchable: true,
        accessor: (d) => (isAr ? d.customer_name : d.vendor_name) ?? "",
        render: (d) => (
          <span className="block max-w-[180px] truncate">
            {(isAr ? d.customer_name : d.vendor_name) || "—"}
          </span>
        ),
      },
      {
        key: "document_date",
        header: "Date",
        sortable: true,
        accessor: (d) => (isAr ? d.invoice_date : d.bill_date) ?? "",
        render: (d) => formatDate(isAr ? d.invoice_date : d.bill_date),
      },
      {
        key: "outstanding_paise",
        header: "Outstanding",
        align: "right",
        sortable: true,
        accessor: (d) => d.outstanding_paise,
        exportValue: (d) => d.outstanding_paise / 100,
        render: (d) => <Amount paise={d.outstanding_paise} />,
      },
      {
        // The default sort, DESCENDING (apex-accounting-reports-05): how long a
        // document has been open is what a CA works this list by, and the
        // un-paged screen served it in whatever order the server happened to
        // return it in.
        key: "days_overdue",
        header: "Days",
        align: "right",
        sortable: true,
        accessor: (d) => d.days_overdue,
        render: (d) => <span className="tabular-nums text-ps-label">{d.days_overdue}</span>,
      },
      {
        key: "aging_bucket",
        header: "Bucket",
        sortable: true,
        accessor: (d) => d.aging_bucket,
        render: (d) => <span className="text-ps-hint">{d.aging_bucket}</span>,
      },
      {
        key: "is_disputed",
        header: "Disputed",
        hideable: false,
        accessor: (d) => !!d.is_disputed,
        render: (d) => {
          const id = (isAr ? d.invoice_id : d.bill_id) ?? "";
          const key = `${isAr ? "invoice" : "bill"}:${id}`;
          return (
            <MarkToggle
              on={!!d.is_disputed}
              busy={saving === key}
              onClick={() => onClassify(key, {
                client_id: clientId,
                target: isAr ? "invoice" : "bill",
                target_id: id, is_disputed: !d.is_disputed,
              })}
            />
          );
        },
      },
    ];
    if (isAr && risks.length > 0) {
      cols.push({
        key: "credit_risk",
        header: "Credit risk",
        hideable: false,
        accessor: (d) => (d.considered_doubtful ? d.credit_risk ?? "unsaid" : "good"),
        render: (d) => {
          const id = d.invoice_id ?? "";
          return (
            <CreditRiskSelect d={d} risks={risks} busy={saving === `invoice:${id}`}
              onMark={(mark) => onClassify(`invoice:${id}`, { client_id: clientId, target: "invoice", target_id: id, ...mark })} />
          );
        },
      });
    } else if (isAr) {
      cols.push({
        key: "considered_doubtful",
        header: "Doubtful",
        hideable: false,
        accessor: (d) => !!d.considered_doubtful,
        render: (d) => {
          const id = d.invoice_id ?? "";
          const key = `invoice:${id}`;
          return (
            <MarkToggle
              on={!!d.considered_doubtful}
              busy={saving === key}
              onClick={() => onClassify(key, {
                client_id: clientId, target: "invoice",
                target_id: id, considered_doubtful: !d.considered_doubtful,
              })}
            />
          );
        },
      });
    }
    return cols;
  }, [isAr, saving, onClassify, clientId, risks]);

  return (
    <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <div className="px-4 py-3 border-b border-ps-border">
        <p className="text-xs font-semibold text-ps-body">
          {isAr ? "Open invoices" : "Open bills"}
        </p>
        <p className="text-3xs text-ps-hint mt-0.5">
          Marking a document disputed{isAr ? " or doubtful" : ""} moves it between the rows of
          the Schedule III note. Nothing is marked until somebody marks it.
        </p>
      </div>
      <div className="p-3">
        <DataTable
          data={rows ?? []}
          columns={columns}
          getRowId={(d) => (isAr ? d.invoice_id : d.bill_id) ?? ""}
          loading={rows === null}
          searchPlaceholder={isAr ? "Search invoices or customers…" : "Search bills or vendors…"}
          initialSort={{ key: "days_overdue", dir: "desc" }}
          persistKey={isAr ? "ageing.detail.receivables" : "ageing.detail.payables"}
          emptyTitle="Nothing outstanding"
        />
      </div>
    </div>
  );
}

/** A mark, and a way to take it back. A one-way button would be the wrong
 *  affordance for something that moves an amount between the rows of a signed
 *  note — a CA who marks the wrong invoice needs to be able to unmark it. */
function MarkToggle({ on, busy, onClick }: { on: boolean; busy: boolean; onClick: () => unknown }) {
  return (
    <Button
      variant="plain" size="none" spinner={false}
      onClick={onClick}
      disabled={busy}
      aria-pressed={on}
      className={`text-3xs border rounded-md px-2 py-0.5 disabled:opacity-50 transition-colors ${
        on
          ? "border-state-attention-border bg-state-attention-surface text-state-attention hover:bg-state-attention-hover"
          : "border-ps-border text-ps-hint hover:bg-ps-muted hover:text-ps-label"
      }`}
    >
      {busy ? "…" : on ? "Yes" : "No"}
    </Button>
  );
}


/**
 * Where the two human steps behind the unbilled disclosure are taken.
 *
 * THEY ARE TWO STEPS, AND THAT IS THE POINT. Marking accounts says "these hold
 * unbilled dues". Only the review says "and there are no others" — which is
 * what the note actually claims, and what makes a nil printable. A client with
 * genuinely none marks nothing and records the review; a client nobody has
 * looked at has no figure at all, which is the truth.
 */
function UnbilledPanel({
  accounts, reviewedOn, note, onNote, saving, onMark, onReviewed,
}: {
  accounts: MarkableAccount[] | null;
  reviewedOn: string | null;
  note: string;
  onNote: (v: string) => void;
  saving: string | null;
  onMark: (a: MarkableAccount, side: "receivable" | "payable" | null) => void;
  onReviewed: (reviewed: boolean) => void;
}) {
  if (accounts === null) {
    return (
      <SectionPlaceholder label="Loading the chart of accounts" rows={5} cols={4} />
    );
  }
  const marked = accounts.filter((a) => a.unbilled_dues_side);

  return (
    <div className="space-y-5">
      <section className={`rounded-xl border overflow-hidden ${
        reviewedOn ? "bg-white border-ps-border" : "bg-state-attention-surface/50 border-state-attention-border"}`}>
        <div className="px-4 py-3">
          <p className="text-xs font-semibold text-ps-body">
            {reviewedOn ? `Reviewed ${reviewedOn}` : "Not yet reviewed"}
          </p>
          <p className="text-3xs text-ps-label mt-1">
            {reviewedOn
              ? `The note discloses ${marked.length === 0
                  ? "nil unbilled dues, affirmed by somebody rather than assumed"
                  : `the balances on ${marked.length} marked account${marked.length === 1 ? "" : "s"}`}.`
              : "Until somebody records that they have been through this client's chart of "
                + "accounts, the note shows no unbilled figure at all. A zero would claim the "
                + "client has none, when the truth is that nobody has looked."}
          </p>
          <div className="mt-2.5 flex items-center gap-2">
            {!reviewedOn && (
              <Input aria-label="Note on what you checked (optional)"
                value={note}
                onChange={(e) => onNote(e.target.value)}
                placeholder="Optional note — what you checked"
                size="sm" className="flex-1 text-ps-body text-2xs w-auto"
              />
            )}
            <button
              onClick={() => onReviewed(!reviewedOn)}
              disabled={saving === "review"}
              className={`flex items-center gap-1.5 text-2xs rounded-lg px-3 py-1.5 disabled:opacity-50 ${
                reviewedOn
                  ? "border border-ps-border text-ps-label hover:bg-ps-muted"
                  : "border border-brand-light bg-white text-brand hover:bg-brand-surface"}`}
            >
              {saving === "review" ? <Loader2 size={12} className="animate-spin" />
                : reviewedOn ? null : <Check size={12} />}
              {reviewedOn ? "Withdraw the review" : "I have marked every account that holds unbilled dues"}
            </button>
          </div>
          {reviewedOn && (
            <p className="text-3xs text-ps-hint mt-2">
              Withdrawing puts the disclosure back into its gap — for when the chart of
              accounts has moved on and the review no longer stands.
            </p>
          )}
        </div>
      </section>

      <section className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-4 py-3 border-b border-ps-border">
          <p className="text-xs font-semibold text-ps-body">
            Which accounts hold unbilled dues
          </p>
          <p className="text-3xs text-ps-hint mt-0.5">
            Accrued income is an ASSET and goes under receivables; accrued expenses and
            goods received not invoiced are a LIABILITY and go under payables. Only assets
            and liabilities are listed — the P&amp;L leg of an accrual is not the due, and
            marking it would count the same money twice.
          </p>
        </div>
        {accounts.length === 0 ? (
          <p className="px-4 py-6 text-2xs text-ps-hint text-center">
            This client has no active asset or liability accounts.
          </p>
        ) : (
          <div className="divide-y divide-ps-border">
            {accounts.map((a) => (
              <div key={a.id} className="px-4 py-2 flex items-center gap-3 max-sm:flex-wrap max-sm:gap-y-1.5">
                <span className="text-3xs text-ps-hint tabular-nums w-14 shrink-0">
                  {a.account_code}
                </span>
                <span className="text-2xs text-ps-body flex-1 truncate max-sm:whitespace-normal">{a.account_name}</span>
                <span className="text-3xs text-ps-hint w-16 shrink-0">{a.account_type}</span>
                <Select aria-label={`Unbilled dues side — ${a.account_code} ${a.account_name}`}
                  value={a.unbilled_dues_side ?? ""}
                  disabled={saving === a.id}
                  onChange={(e) => onMark(
                    a, (e.target.value || null) as "receivable" | "payable" | null)}
                  size="sm" className="text-ps-body max-sm:w-full pl-2 py-1 text-3xs w-auto"
                >
                  <option value="">Not unbilled dues</option>
                  {/* Offered per type, because the database refuses the other
                      pairing anyway — an asset cannot hold accrued expenses. */}
                  {a.account_type === "Asset"
                    ? <option value="receivable">Unbilled — receivables</option>
                    : <option value="payable">Unbilled — payables</option>}
                </Select>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

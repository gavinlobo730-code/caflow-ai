"use client";

/**
 * The Outputs tab of a client's Payroll (POST-A-133): the files and statements a released month gives. Drawn here and in Reports, loaded when opened.
 */
import { useCallback, useEffect, useState } from "react";
import { Play } from "lucide-react";
import { api } from "@/lib/api";
import type { AnnexureIIResponse } from "@/lib/api";
import { financialYearOfMonth } from "@/lib/dates/periods";
import { SalaryTdsCertificatesPanel } from "@/components/payroll/SalaryTdsCertificatesPanel";
import { TableSkeleton, TransactionListSkeleton } from "@/components/ui/skeleton";
import { EpfoFilingOrder } from "@/components/payroll/EpfoFilingOrder";
import { AnnexureIITable } from "@/components/payroll/AnnexureIITable";
import { Callout, GapList } from "@/components/ui/callout";
import { YearPicker } from "@/components/ui/year-picker";
import { formatMonthYear } from "@/lib/dates/format";
import { objectWithLists } from "@/lib/api/shape";
import { EmptyState, ErrorState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { failureSentence } from "@/lib/api/failureSentence";
import { statusWords } from "@/lib/text/statusWords";
import type { PayrollRun } from "@/components/payroll/payrollShared";
import { apiFetch, fmt } from "@/components/payroll/payrollShared";
import { StatutoryTab } from "@/components/payroll/StatutoryTab";
import { ReportsTab } from "@/components/payroll/ReportsTab";

// ─── Outputs — this client-month's shelf, every file server-built ────────────
//
// Each of these existed and could only be reached from the firm rail, behind a
// client dropdown — on a different screen from the month they describe. The ECR
// and the ESIC return REFUSE a run that is not finalised, because both report
// contributions actually made; the button says so rather than spending a round
// trip to be told.

export function OutputsTab({ clientId }: { clientId: string }) {
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [runId, setRunId] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "warn" | "err"; text: string } | null>(null);
  // A read that did not answer is not an empty list (POST-A-515 (d)): it used to draw "No payroll runs yet".
  const [runsFailed, setRunsFailed] = useState<string | null>(null);

  // No `setLoading(true)` here: the screen blocks with "Loading…" for its first read only, and a retry is a read the failure sentence stays up
  // through (clearing it first would draw "No payroll runs yet" while the retry is in flight, which is the false nothing this replaces).
  const loadRuns = useCallback(async () => {
    try {
      const res = await apiFetch<PayrollRun[]>(`/api/payroll/runs?client_id=${clientId}`);
      const list = res?.data ?? [];
      setRuns(list);
      setRunId(list[0]?.id ?? "");
      setRunsFailed(null);
    } catch (e) {
      setRuns([]);
      setRunsFailed(failureSentence(e, "The payroll runs could not be read.", "read"));
    } finally { setLoading(false); }
  }, [clientId]);

  useEffect(() => {
    loadRuns();
  }, [loadRuns]);

  const run = runs.find((r) => r.id === runId);

  async function go(key: string, fn: () => Promise<unknown>, ok: string) {
    setBusy(key); setMsg(null);
    try { await fn(); setMsg({ kind: "ok", text: ok }); }
    catch (e) { setMsg({ kind: "err", text: e instanceof Error ? e.message : "That did not work." }); }
    finally { setBusy(null); }
  }

  if (loading) return <div className="p-5"><TransactionListSkeleton rows={3} /></div>;
  if (runsFailed) {
    return <ErrorState className="m-5" title="The payroll runs could not be read" message={`${runsFailed} This is not a client with no runs; try again.`} onRetry={loadRuns} />;
  }
  if (runs.length === 0) {
    return (
      <div className="p-5 space-y-4">
        <EmptyState
          icon={<Play size={28} />}
          className="py-10"
          title="No payroll runs yet"
          description="The month's files are built from a run, so compute one on the Register tab first."
          action={
            <EmptyStateActions>
              <EmptyStateAction requires={["payroll", "write"]} icon={<Play size={14} />} label="Go to Register"
                href={`/clients/${clientId}/payroll?tab=register`} />
            </EmptyStateActions>
          }
        />
        <EpfoFilingOrder clientId={clientId} />
      </div>
    );
  }

  const items: { key: string; label: string; hint: string; run: () => void; ready: boolean }[] = [
    { key: "payslips", label: "Payslips (zip)", ready: true,
      hint: "Every payslip in this run, one PDF per employee.",
      run: () => go("payslips", async () => {
        const problems = await api.payroll.downloadRunPayslips(run!.id, run!.month);
        if (problems.length) setMsg({ kind: "warn", text: `The zip is missing ${problems.length} payslip(s): ${problems.join("; ")}` });
      }, "Payslips downloaded.") },
    { key: "register", label: "Salary register (CSV)", ready: true,
      hint: "Twenty-eight columns in the document's order — the sheet that goes to the client and into the audit file.",
      run: () => go("register", () => api.payroll.downloadSalaryRegister(clientId, run!.month), "Register downloaded.") },
    { key: "24q", label: "Form 24Q working paper", ready: true,
      hint: "The quarter's deductee rows. A working paper, not a return — CA review required, nothing is filed.",
      run: () => go("24q", () => {
        const [y, m] = run!.month.split("-").map(Number);
        const quarter = m >= 4 && m <= 6 ? "Q1" : m >= 7 && m <= 9 ? "Q2" : m >= 10 && m <= 12 ? "Q3" : "Q4";
        const fyStart = m >= 4 ? y : y - 1;
        return api.payroll.download24QWorkingPaper(clientId, `${fyStart}-${String(fyStart + 1).slice(2)}`, quarter);
      }, "24Q working paper downloaded.") },
  ];

  return (
    <div className="p-5 space-y-4">
      <div className="flex items-center gap-3 flex-wrap">
        <label className="text-2xs text-ps-label">Month</label>
        <select aria-label="Month" value={runId} onChange={(e) => { setRunId(e.target.value); setMsg(null); }}
          className="border border-ps-border rounded-lg px-3 py-1.5 text-sm outline-none focus:border-brand">
          {runs.map((r) => <option key={r.id} value={r.id}>{formatMonthYear(r.month)} · {statusWords(r.status)}</option>)}
        </select>
      </div>

      {msg && (
        <p className={`text-xs px-3 py-2 rounded-lg ${
          msg.kind === "ok" ? "bg-state-ready-surface text-state-ready"
          : msg.kind === "warn" ? "bg-state-attention-surface text-state-attention"
          : "bg-state-problem-surface text-state-problem"}`}>{msg.text}</p>
      )}

      <EpfoFilingOrder clientId={clientId} />

      <div className="grid grid-cols-2 gap-3">
        {items.map((it) => (
          <div key={it.key} className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
            <p className="text-xs font-semibold text-ps-ink">{it.label}</p>
            <p className="text-3xs text-ps-hint mt-1 min-h-[28px]">{it.hint}</p>
            <button onClick={it.run} disabled={!it.ready || busy !== null}
              className="mt-2 px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-40">
              {busy === it.key ? "Building…" : it.ready ? "Download" : "Not yet"}
            </button>
          </div>
        ))}
      </div>

      {/* Both belong on the shelf. The statutory summary is the figure a CA
          reconciles the challans against before paying them, and the register
          is the month read employee by employee — the Reports tab that used to
          hold it was a noun for the same thing. */}
      {/* The ECR and the ESIC file, and recording what came back, have MOVED
          to the File tab. They were never shelf items: a CA downloading the ECR
          is mid-way through a filing, not collecting a document, and the
          establishment code, the figures the portal will ask them to confirm
          and the field for the TRRN were on three other screens. Two copies of
          one filing flow would drift, so this points at the one that is left.
          Track F, phase F3. */}
      <p className="text-2xs text-ps-label bg-ps-bg border border-ps-border
                    rounded-xl px-3 py-2">
        Filing EPF, ESI or professional tax for this month? That is on the{" "}
        <span className="font-semibold text-ps-body">File</span> tab — the
        identifiers, the figures the portal will ask you to confirm, the file
        and somewhere to record what came back, in the order the portal asks
        for them.
      </p>

      <AnnexureIIPanel clientId={clientId} month={run?.month} />

      {/* POST-B-147: what TRACES makes from that annexure, delivered to each employee in the portal once a member shows it. */}
      <SalaryTdsCertificatesPanel clientId={clientId} month={run?.month} />

      {/* apex-payroll-yearend-09: the month actually selected on this shelf
          (e.g. "August 2026 - draft"), not the two tabs' own `new Date()`
          default — an initial value only, so switching the shelf's own
          dropdown afterwards does not reach back into either tab. */}
      <StatutoryTab clientId={clientId} initialMonth={run?.month} />
      <ReportsTab clientId={clientId} initialMonth={run?.month} />
    </div>
  );
}

// ─── 24Q Annexure II — the year-end deliverable ───────────────────────────────
//
// PAY-11. The endpoint has been finished since the payroll module was built and
// NOTHING CALLED IT. A CA closing a client's year had to produce the annual
// salary detail somewhere else, which is the deliverable the whole year of
// payroll exists to produce.
//
// IT IS NOT A FORM 16 AND MUST NOT LOOK LIKE ONE. CBDT Notification 09/2019
// makes Part B a TRACES download; an employer who prints their own has issued
// nothing. TRACES builds Part B from exactly one input — this annexure, filed
// with Q4 — so this is the honest thing to hand over, and the panel says so
// rather than leaving a CA to infer it.
//
// ON THE OUTPUTS SHELF, next to the ECR and the 24Q working paper, because it
// is an output. It is deliberately NOT on the deadline list: a deadline row is
// not a return.

function AnnexureIIPanel({ clientId, month }: { clientId: string; month?: string }) {
  // Default to the financial year of the month the shelf is showing, so a CA
  // who selected March 2027 is offered 2026-27 rather than today's year.
  const [fy, setFy] = useState(() => financialYearOfMonth(month));
  const [data, setData] = useState<AnnexureIIResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => { setFy(financialYearOfMonth(month)); }, [month]);

  const load = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      const res = await api.payroll.annexureII(clientId, fy);
      if (!res?.success) throw new Error(res?.error ?? "That did not load.");
      setData(objectWithLists<AnnexureIIResponse>(res.data, "problems"));
    } catch (e) {
      setData(null);
      setErr(e instanceof Error ? e.message : "That did not load.");
    } finally { setLoading(false); }
  }, [clientId, fy]);

  useEffect(() => { if (open) load(); }, [open, load]);

  const rows = data?.rows ?? [];
  const totals = data?.totals ?? {};

  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div className="min-w-0">
          {/* The year's own names, from the server (POST-A-629): Form 24Q Annexure II and Form 16 up to FY 2025-26, Form 138
              and Form 130 from tax year 2026-27. Until the answer comes, the panel names the detail without a form. */}
          <p className="text-xs font-semibold text-ps-ink">
            {data?.heading ?? "Annual salary detail"}
          </p>
          {data?.note && <p className="text-3xs text-ps-hint mt-1 max-w-[60ch]">{data.note}</p>}
        </div>
        <div className="flex items-center gap-2 shrink-0 max-sm:flex-wrap max-sm:shrink">
          <YearPicker value={fy} onChange={setFy} anchorMonth={month} size="sm" className="w-auto" />
          <button onClick={() => setOpen((v) => !v)}
            className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">
            {open ? "Hide" : "Show"}
          </button>
          <button
            onClick={async () => {
              setBusy(true); setErr(null);
              try { await api.payroll.downloadAnnexureII(clientId, fy); }
              catch (e) { setErr(e instanceof Error ? e.message : "That did not download."); }
              finally { setBusy(false); }
            }}
            disabled={busy}
            className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-40">
            {busy ? "Building…" : "Download CSV"}
          </button>
        </div>
      </div>

      {err && <Callout tone="problem">{err}</Callout>}

      {open && (loading ? <div className="mt-3"><TableSkeleton cols={6} rows={3} bare /></div> : (
        <div className="mt-3 space-y-3">
          {/* PROBLEMS BLOCK, GAPS DO NOT — and the two must not be one list.
              A gap is something only the employee holds (§17(2), a §10
              exemption, Chapter VI-A), and an annexure with no Chapter VI-A is
              correct for someone who declared none. */}
          {!!data?.problems?.length && (
            <div className="rounded-lg border border-state-problem-border bg-state-problem-surface p-3">
              <p className="text-2xs font-semibold text-state-problem">
                Not ready to file — {data.problems.length} problem{data.problems.length === 1 ? "" : "s"}
              </p>
              <ul className="mt-1 space-y-0.5">
                {data.problems.map((p, i) => (
                  <li key={i} className="text-2xs text-state-problem">· {p}</li>
                ))}
              </ul>
            </div>
          )}
          <GapList gaps={data?.gaps ?? []} tone="withheld"
                   title="What payroll cannot know — the employee holds these" />

          {rows.length === 0 ? (
            <p className="text-xs text-ps-hint py-6 text-center">
              No finalised payroll in {fy}, so there is no annual salary detail to show.
            </p>
          ) : (
            <AnnexureIITable rows={rows} totals={totals} fmt={fmt} />
          )}
        </div>
      ))}
    </div>
  );
}

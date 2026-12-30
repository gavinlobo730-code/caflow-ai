"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import { ShieldCheck, RefreshCw, Bell, PlayCircle, AlertTriangle, CalendarClock, Download } from "lucide-react";
import { api, type ApiResp } from "@/lib/api";
import { PartnerGuard } from "@/components/practice/PartnerGuard";

import { downloadCsv } from "@/components/ui/data-table";
import { Select } from "@/components/ui/field";
import { toCsv } from "@/lib/table/process";
import { objectOrNull } from "@/lib/api/shape";
import { MarkFiledModal } from "@/components/compliance/MarkFiledModal";
import { describeFilingOutcome } from "@/lib/compliance/filingOutcome";
import { PageHeader } from "@/components/ui/page-header";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { PagePlaceholder, pageFrameClass } from "@/components/ui/page-frame";
import { statusWords } from "@/lib/text/statusWords";
import { getObligationNames, obligationName } from "@/lib/data/compliance";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
// Compliance lifecycle (mirrors the server-side VALID_TRANSITIONS — presentation
// only; the backend is the source of truth and rejects invalid transitions).
const NEXT_STATUS: Record<string, string[]> = {
  "Not Started": ["Awaiting Documents", "In Progress"],
  "Awaiting Documents": ["In Progress"],
  "In Progress": ["Ready For Review", "Awaiting Documents"],
  "Ready For Review": ["Ready To File", "In Progress"],
  "Ready To File": ["Filed"],
  "Filed": ["Completed"],
  "Completed": [],
  "Overdue": ["In Progress", "Awaiting Documents"],
  // Reached and left only with a written reason, from Deadlines or the client's Compliance tab (POST-A-267, item 4).
  "Not Required": [],
};
const STATUS_BADGE: Record<string, string> = {
  "Not Started": "bg-ps-muted text-ps-label",
  "Awaiting Documents": "bg-state-attention-surface text-state-attention",
  "In Progress": "bg-state-working-surface text-state-working",
  "Ready For Review": "bg-state-attention-surface text-state-attention",
  "Ready To File": "bg-state-attention-surface text-state-attention",
  "Filed": "bg-state-ready-surface text-state-ready",
  "Completed": "bg-state-ready-surface text-state-ready",
  "Overdue": "bg-state-problem-surface text-state-problem",
  "Not Required": "bg-ps-muted text-ps-label",
};

interface Obligation {
  id: string; client_id: string; compliance_type: string; obligation_type?: string | null;
  period_label?: string; due_date: string; status: string;
  preparer_id?: string | null; reviewer_id?: string | null; approver_id?: string | null;
  risk_score?: number;
  /** Resolved server-side by `GET /api/compliance/dashboard` — this is the
   *  FIRM-WIDE queue, so a row without its client is a row nobody can act on.
   *  Optional because a backend older than the field does not send it. */
  client_name?: string | null;
  /** The server's answer, by the one rule (`domain/practice/compliance_overdue`): not filed or completed, and either moved to Overdue
   *  by hand or past its due date. The stored `status` is NOT this: nothing sets "Overdue" when a date passes, so the status filter
   *  listed only the rows somebody had moved there by hand while the tile above counted every late one. Optional because a backend
   *  older than the field does not send it. */
  overdue?: boolean;
}
/** The queue filter that means "late", as distinct from a stored status. */
const OVERDUE_FILTER = "__overdue";
/** What an obligation is called: its period's own label, or its kind by name. The stored kind is a key ("GSTR3B"), never what a person is told. */
const calledBy = (names: Record<string, string>, o: Obligation) => o.period_label ?? obligationName(names, o.obligation_type ?? o.compliance_type);

// Mirrors the visible "Compliance queue" table columns (see the <td> cells below).
// The file falls back to the client ID where the name is absent: a blank cell
// in an exported file cannot be looked up, an ID can.
const queueExportColumns = (names: Record<string, string>): { key: string; header: string; accessor: (row: Obligation) => unknown }[] => [
  { key: "client",      header: "Client",      accessor: (o) => o.client_name ?? o.client_id },
  { key: "obligation",  header: "Obligation",  accessor: (o) => calledBy(names, o) },
  { key: "type",        header: "Type",        accessor: (o) => obligationName(names, o.compliance_type) },
  { key: "due_date",    header: "Due Date",    accessor: (o) => o.due_date },
  { key: "status",      header: "Status",      accessor: (o) => o.status },
  { key: "risk_score",  header: "Risk Score",  accessor: (o) => o.risk_score ?? "" },
];
// `key` is the bucket's ID (a client or staff UUID, or "unassigned") and stays
// the React key; `label` is the name the server resolved for it. A backend
// older than `label` sends only the key, which is still rendered rather than
// dropping the row.
interface WorkloadRow { key: string; label?: string | null; obligations: number; overdue: number }
interface Dashboard {
  summary: { total_obligations: number; open_obligations: number; due_this_week: number; due_this_month: number; overdue: number };
  by_staff: WorkloadRow[];
  by_client: WorkloadRow[];
  queue: Obligation[];
  /** The first day of the financial year the figures count from; absent from a server older than POST-B-330, which counted every year. */
  since?: string;
}

/** Whether a queue row is late: the server's flag, with the old reading only for the window where this page is deployed ahead of the
 *  backend that sends it. */
function isLate(o: Obligation, today: string): boolean {
  return o.overdue ?? (o.status !== "Filed" && o.status !== "Completed" && o.status !== "Not Required" && o.due_date < today);
}

function ComplianceDashboard() {
  const [dash, setDash] = useState<Dashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  useEffect(() => { let live = true; getObligationNames().then((n) => { if (live) setNames(n); }); return () => { live = false; }; }, []);
  const [busy, setBusy] = useState(false);
  const [statusFilter, setStatusFilter] = useState("all");
  const [typeFilter, setTypeFilter] = useState("all");
  // The obligation being moved to Filed. That move is the one that RECORDS a
  // filing — and, for a GSTR-1 or GSTR-3B, closes its period — so it asks for
  // the date the return was filed rather than stamping one; every other move is
  // a plain status change.
  const [filing, setFiling] = useState<Obligation | null>(null);
  const [filingError, setFilingError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const d = await api.complianceOps.dashboard() as ApiResp<Dashboard>;
      setDash(objectOrNull(d.data));
    } catch (e) { setError(e instanceof Error ? e.message : "Failed to load compliance dashboard"); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  async function act(fn: () => Promise<unknown>, okMsg: (r: unknown) => string) {
    setBusy(true); setMsg(null);
    try { const r = await fn(); setMsg(okMsg(r)); await load(); }
    catch (e) { setMsg(e instanceof Error ? e.message : "Action failed"); }
    finally { setBusy(false); }
  }

  async function transition(o: Obligation, status: string) {
    if (status === "Filed") { setFilingError(null); setFiling(o); return; }
    await act(() => api.complianceOps.transition(o.id, status),
      () => `${obligationName(names, o.obligation_type ?? o.compliance_type)} → ${status}`);
  }

  async function markFiled(v: { filedDate: string; arn: string }) {
    if (!filing) return;
    const o = filing;
    setBusy(true); setFilingError(null);
    try {
      const res = await api.complianceOps.markFiled(o.id, {
        acknowledgementNo: v.arn || undefined, filedDate: v.filedDate,
      });
      const outcome = describeFilingOutcome(res.data, calledBy(names, o));
      setFiling(null);
      setMsg(`${outcome.title}. ${outcome.description}`);
      await load();
    } catch (e) {
      setFilingError(e instanceof Error ? e.message : "Couldn't mark this filed.");
    } finally { setBusy(false); }
  }

  const today = todayIstISO();
  const queue = useMemo(() => {
    const rows = dash?.queue ?? [];
    return rows.filter((o) => {
      if (statusFilter === OVERDUE_FILTER) { if (!isLate(o, today)) return false; }
      else if (statusFilter !== "all" && o.status !== statusFilter) return false;
      if (typeFilter !== "all" && o.compliance_type !== typeFilter) return false;
      return true;
    }).sort((a, b) => (a.due_date ?? "").localeCompare(b.due_date ?? ""));
  }, [dash, statusFilter, typeFilter, today]);

  const types = useMemo(
    () => Array.from(new Set((dash?.queue ?? []).map((o) => o.compliance_type))).sort(),
    [dash]
  );

  const list = useList(queue, {
    client: (o) => o.client_name,
    obligation: (o) => calledBy(names, o),
    type: (o) => obligationName(names, o.compliance_type),
    due: (o) => o.due_date,
    status: (o) => statusWords(o.status),
    risk: (o) => o.risk_score,
  });
  if (loading) return <PagePlaceholder label="Loading the compliance workload" shape="dashboard" action={false} />;
  if (error) return <div role="alert" className={pageFrameClass("data", "text-sm text-state-problem")}>{error}</div>;

  const s = dash?.summary;
  return (
    <div className={pageFrameClass("data")}>
      <PageHeader
        icon={<ShieldCheck size={18} className="text-brand" />}
        title="Compliance"
        actions={
          <div className="flex items-center gap-3">
            <button onClick={() => act(() => api.complianceOps.generate(), (r) => {
              const d = (r as ApiResp<{ generated: number }>).data; return `${d?.generated ?? 0} obligation(s) generated.`;
            })} disabled={busy}
              className="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg border border-ps-border text-brand hover:bg-ps-bg disabled:opacity-50">
              <PlayCircle size={13} /> Generate obligations
            </button>
            <button onClick={() => act(() => api.complianceOps.runEscalations(), (r) => {
              const d = (r as ApiResp<{ escalated: number }>).data; return `${d?.escalated ?? 0} escalation(s) sent (internal).`;
            })} disabled={busy}
              className="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-gold text-brand-dark disabled:opacity-50">
              <Bell size={13} /> Run escalations
            </button>
            <button onClick={load} className="flex items-center gap-1.5 text-xs text-ps-hint hover:text-brand">
              <RefreshCw size={13} /> Refresh
            </button>
          </div>
        }
        className="mb-5"
      />

      {msg && <div className="mb-3 text-xs px-3 py-2 rounded-lg bg-brand-surface text-brand">{msg}</div>}

      {/* Summary */}
      <div className="grid grid-cols-5 max-sm:grid-cols-2 gap-3 mb-6">
        {[
          { label: "Total", value: s?.total_obligations ?? 0, cls: "text-brand" },
          { label: "Open", value: s?.open_obligations ?? 0, cls: "text-brand" },
          { label: "Due this week", value: s?.due_this_week ?? 0, cls: "text-state-attention" },
          { label: "Due this month", value: s?.due_this_month ?? 0, cls: "text-state-working" },
          { label: "Overdue", value: s?.overdue ?? 0, cls: "text-state-problem" },
        ].map((t) => (
          <div key={t.label} className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
            <p className="text-2xs text-ps-hint uppercase">{t.label}</p>
            <p className={`text-2xl font-semibold tabular-nums mt-1 ${t.cls}`}>{t.value}</p>
          </div>
        ))}
      </div>
      {dash?.since && (
        <p className="text-xs text-ps-hint -mt-4 mb-6">
          Counts everything due since {formatDate(dash.since)}, and everything still open from before it. Work settled in an earlier year is not counted.
        </p>
      )}

      {/* Workload */}
      <div className="grid grid-cols-2 max-sm:grid-cols-1 gap-4 mb-6">
        <WorkloadCard title="Workload by staff" rows={dash?.by_staff ?? []} emptyLabel="No assigned obligations" />
        <WorkloadCard title="Workload by client" rows={dash?.by_client ?? []} emptyLabel="No open obligations" />
      </div>

      {/* Queue */}
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="flex items-center justify-between px-4 py-3 border-b border-ps-border max-md:flex-wrap max-md:gap-2">
          <div className="flex items-center gap-2">
            <CalendarClock size={15} className="text-brand" />
            <h2 className="text-sm font-semibold text-brand">Compliance queue</h2>
            <span className="text-2xs text-ps-hint">{queue.length} of {dash?.queue?.length ?? 0}</span>
          </div>
          <div className="flex gap-2 max-md:flex-wrap">
            <Select aria-label="Filter by status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}
              size="sm" className="text-ps-label pl-2 py-1 w-auto">
              <option value="all">All statuses</option>
              <option value={OVERDUE_FILTER}>Overdue (past its due date)</option>
              {Object.keys(NEXT_STATUS).filter((st) => st !== "Overdue").map((st) => <option key={st} value={st}>{st}</option>)}
            </Select>
            <Select aria-label="Filter by type" value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}
              size="sm" className="text-ps-label pl-2 py-1 w-auto">
              <option value="all">All types</option>
              {types.map((t) => <option key={t} value={t}>{obligationName(names, t)}</option>)}
            </Select>
            <button onClick={() => downloadCsv("compliance-queue.csv", toCsv(queue, queueExportColumns(names)))}
              disabled={queue.length === 0}
              className="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg border border-ps-border text-brand hover:bg-ps-bg disabled:opacity-50">
              <Download size={13} /> Export
            </button>
          </div>
        </div>
        {queue.length === 0 ? (
          <p className="text-sm text-ps-hint text-center py-12">No obligations match the filters.</p>
        ) : (
          <>
            <ListSearch list={list} label="Search the obligations" of="the practice" file={false} />
          <table className="w-full text-xs">
            <thead>
              <tr className="text-ps-label border-b border-ps-border bg-ps-bg">
                <SortTh list={list} by="client" className="px-4 py-2.5 text-left font-semibold">Client</SortTh>
                <SortTh list={list} by="obligation" className="px-3 py-2.5 text-left font-semibold">Obligation</SortTh>
                <SortTh list={list} by="type" className="px-3 py-2.5 text-left font-semibold">Type</SortTh>
                <SortTh list={list} by="due" className="px-3 py-2.5 text-left font-semibold">Due</SortTh>
                <SortTh list={list} by="status" className="px-3 py-2.5 text-left font-semibold">Status</SortTh>
                <SortTh list={list} by="risk" className="px-3 py-2.5 text-right font-semibold">Risk</SortTh>
                <th className="px-4 py-2.5 text-right font-semibold">Advance</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((o) => {
                const overdue = isLate(o, today);
                return (
                  <tr key={o.id} className="hover:bg-ps-bg">
                    <td className="px-4 py-2.5 text-ps-body truncate max-w-[200px]" title={o.client_name ?? o.client_id}>
                      {o.client_name ?? "—"}
                    </td>
                    <td className="px-3 py-2.5 font-medium text-ps-ink">{calledBy(names, o)}</td>
                    <td className="px-3 py-2.5 text-ps-hint">{obligationName(names, o.compliance_type)}</td>
                    <td className={`px-3 py-2.5 whitespace-nowrap ${overdue ? "text-state-problem font-medium" : "text-ps-label"}`}>
                      {overdue && <AlertTriangle size={11} className="inline mr-1 -mt-0.5" />}{formatDate(o.due_date)}
                    </td>
                    <td className="px-3 py-2.5">
                      <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${STATUS_BADGE[o.status] ?? "bg-ps-muted text-ps-label"}`}>{statusWords(o.status)}</span>
                    </td>
                    <td className="px-3 py-2.5 text-right tabular-nums text-ps-hint">{o.risk_score ?? "—"}</td>
                    <td className="px-4 py-2.5 text-right">
                      {(NEXT_STATUS[o.status] ?? []).length === 0 ? (
                        <span className="text-ps-hint">—</span>
                      ) : (
                        <Select aria-label={`Move ${o.client_name ?? "this client"}: ${calledBy(names, o)} to another status`} disabled={busy} defaultValue=""
                          onChange={(e) => { if (e.target.value) transition(o, e.target.value); }}
                          size="sm" className="text-brand pl-1.5 py-1 text-2xs w-auto">
                          <option value="">→ move to…</option>
                          {(NEXT_STATUS[o.status] ?? []).map((st) => <option key={st} value={st}>{st}</option>)}
                        </Select>
                      )}
                    </td>
                  </tr>
                );
              })}

              <NoMatchRow list={list} span={7} />
            </tbody>
          </table>
          </>
        )}
      </div>

      {filing && (
        <MarkFiledModal
          intro={`${filing.client_name ?? "Client"} — ${calledBy(names, filing)}`}
          busy={busy}
          error={filingError}
          onConfirm={markFiled}
          onClose={() => { setFiling(null); setFilingError(null); }}
        />
      )}

      <p className="text-2xs text-ps-hint mt-4">
        Obligations are generated from active engagements using statutory due dates. Escalations are internal only —
        clients are never emailed. Nothing here files or submits to any government portal.
      </p>
    </div>
  );
}

function WorkloadCard({ title, rows, emptyLabel }: { title: string; rows: WorkloadRow[]; emptyLabel: string }) {
  return (
    <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <div className="px-4 py-3 border-b border-ps-border">
        <h2 className="text-sm font-semibold text-brand">{title}</h2>
      </div>
      {rows.length === 0 ? (
        <p className="text-xs text-ps-hint text-center py-8">{emptyLabel}</p>
      ) : (
        <table className="w-full text-xs">
          <tbody className="divide-y divide-ps-border">
            {rows.slice(0, 8).map((r) => (
              <tr key={r.key} className="hover:bg-ps-bg">
                <td
                  className={`px-4 py-2.5 text-ps-body truncate max-w-[260px] ${r.label ? "" : "font-mono"}`}
                  title={r.label ? r.key : undefined}
                >
                  {r.label ?? r.key}
                </td>
                <td className="px-3 py-2.5 text-right text-ps-hint">{r.obligations} open</td>
                <td className="px-4 py-2.5 text-right">
                  {r.overdue > 0
                    ? <span className="text-state-problem font-medium">{r.overdue} overdue</span>
                    : <span className="text-ps-hint">0 overdue</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export default function CompliancePracticePage() {
  return <PartnerGuard><ComplianceDashboard /></PartnerGuard>;
}

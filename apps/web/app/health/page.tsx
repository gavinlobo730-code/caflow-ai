"use client";

import { Button } from "@/components/ui/button";
import { useState, useEffect, useMemo } from "react";
import { RefreshCw } from "lucide-react";
import { useRouter } from "next/navigation";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { getSupabaseClient } from "@/lib/supabase/client";
import { DataTable } from "@/components/ui/data-table";
import type { Column, FilterDef } from "@/lib/table/types";
import { formatDate } from "@/lib/dates/format";
import {
  GRADE_BAR_CLASS, HEALTH_GRADE_BANDS, gradeBadgeClass, gradeForScore, gradeOf, gradeRangeLabel, scoreBarClass, scoreTextClass,
  type HealthGrade,
} from "@/lib/health/vocabulary";
import { PageHeader } from "@/components/ui/page-header";
import { selectAll } from "@/lib/supabase/selectAll";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson, LONG_REQUEST_BOUND_MS } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function apiFetch(path: string, opts?: RequestInit) {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const token = session?.access_token ?? "";
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  // A failed status is read by lib/api's `errorMessage`, the one reader of a refusal: FastAPI's `{detail}` carries no `error`, so the
  // server's sentence was lost and the screen said its own fallback or nothing (POST-A-650).
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

// Normalize backend shape to frontend shape
// Supports both legacy flat columns and new Product Bible Chapter 16 dimensions dict
function normalizeScore(raw: Record<string, unknown>): ClientHealth {
  // New shape: raw.dimensions is an object keyed by dimension name
  const dims = raw.dimensions as Record<string, { score: number }> | undefined;
  return {
    id: String(raw.id ?? ""),
    client_id: String(raw.client_id ?? ""),
    client_name: String(raw.client_name ?? "—"),
    overall_score: Number(raw.overall_score ?? 0),
    // The server's word where it is one of the five bands; a legacy letter or
    // an absent grade reads as the band of the score rather than "Critical".
    grade: gradeOf(raw.grade ?? raw.health_grade, Number(raw.overall_score ?? 0)),
    dimensions: {
      compliance_health:     Number(dims?.compliance_health?.score     ?? raw.compliance_score        ?? 0),
      accounting_quality:    Number(dims?.accounting_quality?.score    ?? raw.accounting_score        ?? 0),
      work_progress:         Number(dims?.work_progress?.score         ?? raw.engagement_health_score ?? 0),
      document_health:       Number(dims?.document_health?.score       ?? raw.documents_score         ?? 0),
      ai_risk_signals:       Number(dims?.ai_risk_signals?.score       ?? 100),
      open_notices:          Number(dims?.open_notices?.score          ?? raw.financial_risk_score    ?? 0),
      client_responsiveness: Number(dims?.client_responsiveness?.score ?? raw.responsiveness_score   ?? 0),
    },
    last_calculated: String(raw.last_calculated_at ?? raw.calculated_at ?? raw.last_calculated ?? ""),
  };
}

// ─── Types ───────────────────────────────────────────────────────────────────

// Product Bible Chapter 16 score bands: the engine's five grades (`lib/health/vocabulary`).
type Grade = HealthGrade;

// Product Bible Chapter 16 — 7 dimensions
interface HealthDimensions {
  compliance_health: number;
  accounting_quality: number;
  work_progress: number;
  document_health: number;
  ai_risk_signals: number;
  open_notices: number;
  client_responsiveness: number;
}

interface ClientHealth {
  id: string;
  client_id: string;
  client_name: string;
  overall_score: number;
  grade: Grade;
  dimensions: HealthDimensions;
  last_calculated: string | null;
}

interface ApiResponse<T> {
  success: boolean;
  data: T;
  error: string | null;
}

type FilterTab = "All" | "Critical" | "At-Risk" | "Healthy";

const GRADES: Grade[] = ["Healthy", "Good", "Needs Attention", "At Risk", "Critical"];
// Sort order for the grade column (Healthy best → Critical worst).
const GRADE_RANK: Record<Grade, number> = {
  "Healthy": 5,
  "Good": 4,
  "Needs Attention": 3,
  "At Risk": 2,
  "Critical": 1,
};

// ─── Helpers ─────────────────────────────────────────────────────────────────

// ─── Mini dimension dots ─────────────────────────────────────────────────────

function DimensionDots({ dimensions }: { dimensions: HealthDimensions }) {
  const scores = [
    dimensions.compliance_health,
    dimensions.accounting_quality,
    dimensions.work_progress,
    dimensions.document_health,
    dimensions.ai_risk_signals,
    dimensions.open_notices,
    dimensions.client_responsiveness,
  ];

  return (
    <div className="flex items-center gap-1">
      {scores.map((score, i) => (
        <div
          key={i}
          className={`w-2.5 h-2.5 rounded-full ${scoreBarClass(score)}`}
          title={`${score}/100`}
        />
      ))}
    </div>
  );
}

// ─── Component ───────────────────────────────────────────────────────────────

export default function HealthPage() {
  const router = useRouter();
  const [clients, setClients] = useState<ClientHealth[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [recalculating, setRecalculating] = useState(false);
  const [filterTab, setFilterTab] = useState<FilterTab>("All");

  useEffect(() => {
    loadHealthData();
  }, []);

  async function loadHealthData() {
    setLoading(true);
    setError(null);
    try {
      // Direct Supabase, not /api/health/scores — a plain firm-scoped select
      // (routers/health.py:list_scores with no is_critical/is_at_risk
      // params). RLS (health_scores_assignment_scope, migration 084)
      // enforces the same can_access_client() assignment scoping list_scores
      // applies in Python via filter_by_client() — verified against the
      // live DB. Every stat on this page (avg score, band counts, the
      // distribution chart) is already computed client-side below from the
      // raw rows, same as before.
      const supabase = getSupabaseClient();
      const { data, error: sbError } = await selectAll(() => supabase
        .from("health_scores")
        .select("*")
        .order("overall_score")
        .order("id"));
      if (sbError) throw sbError;
      setClients(((data as Record<string, unknown>[]) ?? []).map(normalizeScore));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }

  async function handleRecalculateAll() {
    setRecalculating(true);
    try {
      const json: ApiResponse<{ updated: number; failed?: number }> = await apiFetch(
        "/api/health/recalculate-all",
        // Every client of the firm is scored in one request: the long bound (POST-A-470).
        { method: "POST", signal: AbortSignal.timeout(LONG_REQUEST_BOUND_MS) }
      );
      if (!json.success) throw new Error(json.error ?? "Recalculation failed");
      await loadHealthData();
      // A client whose calculation lost a read keeps whatever score it had (or stays unscored) and is said so here, not shown as done.
      const failed = json.data?.failed ?? 0;
      if (failed > 0) {
        setError(`${failed} client${failed === 1 ? "" : "s"} could not be scored just now; any score ${failed === 1 ? "it" : "they"} had is unchanged.`);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Recalculation failed");
    } finally {
      setRecalculating(false);
    }
  }

  // ─── Derived stats — the engine's five grades (`lib/health/vocabulary`) ─────

  const avgScore =
    clients.length > 0
      ? Math.round(clients.reduce((s, c) => s + c.overall_score, 0) / clients.length)
      : 0;
  // Counted by the engine's own word for each row (`grade`, which the server stores beside the score and which already accounts for a
  // hard override), not by score lines the page draws itself: a line drawn here is a second place to change when the bands move.
  const countOf = (grade: Grade) => clients.filter((c) => c.grade === grade).length;
  const criticalCount = countOf("Critical");
  const atRiskCount = countOf("At Risk");
  const healthyCount = countOf("Healthy");

  // Score distribution (Product Bible bands)
  const gradeCounts: Record<Grade, number> = { "Healthy": 0, "Good": 0, "Needs Attention": 0, "At Risk": 0, "Critical": 0 };
  for (const c of clients) {
    if (gradeCounts[c.grade] !== undefined) gradeCounts[c.grade]++;
    else gradeCounts["Critical"]++;
  }
  const maxGradeCount = Math.max(...Object.values(gradeCounts), 1);

  // The band tabs (All / Critical / At-Risk / Healthy) pre-scope the rows fed to
  // the DataTable; the grade/band selects and search then run inside the table.
  const filtered = useMemo(
    () =>
      clients.filter((c) => {
        if (filterTab === "Critical") return c.grade === "Critical";
        if (filterTab === "At-Risk") return c.grade === "At Risk";
        if (filterTab === "Healthy") return c.grade === "Healthy";
        return true;
      }),
    [clients, filterTab],
  );

  const columns: Column<ClientHealth>[] = useMemo(() => [
    {
      key: "client_name",
      header: "Client",
      accessor: (c) => c.client_name,
      searchable: true,
      sortable: true,
      sticky: true,
      hideable: false,
      render: (c) => <span className="font-medium text-ps-ink">{c.client_name}</span>,
    },
    {
      key: "overall_score",
      header: "Score",
      accessor: (c) => c.overall_score,
      sortable: true,
      align: "right",
      render: (c) => (
        <span>
          <span className={`text-lg font-bold ${scoreTextClass(c.overall_score)}`}>{c.overall_score}</span>
          <span className="text-xs text-ps-hint">/100</span>
        </span>
      ),
    },
    {
      key: "grade",
      header: "Grade",
      accessor: (c) => GRADE_RANK[c.grade] ?? 0,
      sortable: true,
      render: (c) => (
        <Badge className={`text-xs font-bold ${gradeBadgeClass(c.grade)}`}>{c.grade}</Badge>
      ),
    },
    {
      key: "dimensions",
      header: "Dimensions",
      accessor: () => "",
      sortable: false,
      hideable: true,
      render: (c) => <DimensionDots dimensions={c.dimensions} />,
    },
    {
      key: "last_calculated",
      header: "Last Calculated",
      accessor: (c) => c.last_calculated ?? "",
      sortable: true,
      align: "right",
      render: (c) => <span className="text-ps-hint text-xs">{formatDate(c.last_calculated)}</span>,
    },
  ], []);

  const filters: FilterDef<ClientHealth>[] = useMemo(() => [
    {
      key: "grade",
      label: "Grade",
      type: "select",
      accessor: (c) => c.grade,
      options: GRADES.map((g) => ({ value: g, label: g })),
    },
    {
      key: "band",
      label: "Band",
      type: "select",
      // The score's band on the ENGINE's table (`lib/health/vocabulary`). This
      // was a four-rung ladder of its own that called 50–79 "Good" beside a
      // Grade column calling 50–64 "Needs Attention" — two words for one row.
      accessor: (c) => gradeForScore(c.overall_score),
      options: HEALTH_GRADE_BANDS.map((b, i) => ({
        value: b.grade,
        label: `${b.grade} (${b.min}–${i === 0 ? 100 : HEALTH_GRADE_BANDS[i - 1].min - 1})`,
      })),
    },
  ], []);

  return (
    <div className="p-6 space-y-5 bg-ps-bg min-h-full">
      {/* Header */}
      <PageHeader
        title="Client Health Monitor"
        subtitle={<>{clients.length} clients tracked</>}
        actions={
          <Button variant="plain" size="none" spinner={false}
            onClick={handleRecalculateAll}
            disabled={recalculating}
            className="flex items-center gap-1.5 text-sm text-brand border border-brand-light px-3 py-1.5 rounded-md hover:bg-brand-surface disabled:opacity-50"
          >
            <RefreshCw size={13} className={recalculating ? "animate-spin" : ""} />
            {recalculating ? "Recalculating…" : "Recalculate All"}
          </Button>
        }
      />

      {/* Stats */}
      <div className="grid grid-cols-4 gap-4 max-sm:grid-cols-2">
        <Card className="bg-white border-ps-border shadow-sm">
          <CardContent className="p-4 text-center">
            <p className={`text-3xl font-bold ${scoreTextClass(avgScore)}`}>{avgScore}</p>
            <p className="text-xs text-ps-hint mt-1">Avg Score</p>
          </CardContent>
        </Card>
        <Card className="bg-state-problem-surface border-state-problem-border shadow-sm">
          <CardContent className="p-4 text-center">
            <p className="text-3xl font-bold text-state-problem">{criticalCount}</p>
            <p className="text-xs text-state-problem mt-1">Critical ({gradeRangeLabel("Critical")})</p>
          </CardContent>
        </Card>
        <Card className="bg-state-attention-surface border-state-attention-border shadow-sm">
          <CardContent className="p-4 text-center">
            <p className="text-3xl font-bold text-state-attention">{atRiskCount}</p>
            <p className="text-xs text-state-attention mt-1">At Risk ({gradeRangeLabel("At Risk")})</p>
          </CardContent>
        </Card>
        <Card className="bg-state-ready-surface border-state-ready-border shadow-sm">
          <CardContent className="p-4 text-center">
            <p className="text-3xl font-bold text-state-ready">{healthyCount}</p>
            <p className="text-xs text-state-ready mt-1">Healthy ({gradeRangeLabel("Healthy")})</p>
          </CardContent>
        </Card>
      </div>

      {/* Score distribution bar chart */}
      <Card className="bg-white border-ps-border shadow-sm">
        <CardContent className="p-5">
          <p className="text-xs text-ps-hint font-medium mb-4">Score Distribution</p>
          <div className="flex items-end gap-2 h-20">
            {(["Healthy", "Good", "Needs Attention", "At Risk", "Critical"] as Grade[]).map((grade) => {
              const count = gradeCounts[grade];
              const heightPct = maxGradeCount > 0 ? (count / maxGradeCount) * 100 : 0;
              const shortLabel: Record<Grade, string> = {
                "Healthy":         "H",
                "Good":            "G",
                "Needs Attention": "N",
                "At Risk":         "R",
                "Critical":        "C",
              };
              return (
                <div key={grade} className="flex flex-col items-center gap-1 flex-1" title={grade}>
                  <span className="text-xs text-ps-hint">{count}</span>
                  <div className="w-full flex items-end" style={{ height: "60px" }}>
                    <div
                      className={`w-full rounded-t ${GRADE_BAR_CLASS[grade]} transition-all`}
                      style={{ height: `${Math.max(heightPct, 4)}%` }}
                    />
                  </div>
                  <span className="text-xs font-bold text-ps-body">{shortLabel[grade]}</span>
                </div>
              );
            })}
          </div>
        </CardContent>
      </Card>

      {/* Filter tabs (band scope) */}
      <div className="flex gap-1 border-b border-ps-border ps-tabs">
        {(["All", "Critical", "At-Risk", "Healthy"] as FilterTab[]).map((tab) => (
          <button
            key={tab}
            onClick={() => setFilterTab(tab)}
            className={`px-4 py-2 text-xs font-medium border-b-2 transition-colors ${
              filterTab === tab
                ? "border-brand text-brand"
                : "border-transparent text-ps-hint hover:text-ps-body"
            }`}
          >
            {tab}
            <span className="ml-1 text-ps-hint">
              (
              {tab === "All"
                ? clients.length
                : tab === "Critical"
                ? criticalCount
                : tab === "At-Risk"
                ? atRiskCount
                : healthyCount}
              )
            </span>
          </button>
        ))}
      </div>

      {/* Table — shared DataTable (search, sort, grade/band filters, pagination, export, prefs) */}
      <DataTable
        data={filtered}
        columns={columns}
        filters={filters}
        getRowId={(c) => c.id}
        loading={loading}
        error={error}
        onRetry={loadHealthData}
        onRefresh={loadHealthData}
        searchPlaceholder="Search by client name…"
        initialSort={{ key: "overall_score", dir: "asc" }}
        exportFilename="client-health"
        persistKey="health.clients"
        emptyTitle="No clients in this category"
        emptyDescription="Adjust the filters or recalculate scores to populate this list."
        onRowClick={(c) => router.push(`/health/${c.client_id}`)}
        // The client's health page as an address (POST-A-588): a middle-click or a Ctrl-click opens it in a new tab.
        rowHref={(c) => `/health/${c.client_id}`}
        rowActions={(c) => (
          <a
            href={`/health/${c.client_id}`}
            onClick={(e) => e.stopPropagation()}
            className="text-xs text-brand hover:text-brand/70"
          >
            View →
          </a>
        )}
      />
    </div>
  );
}

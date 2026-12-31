"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import { FileText, BarChart3, Package, Download, Loader2, AlertTriangle, X } from "lucide-react";
import { yearEndApi, type ExportRecord, type YearEndEngagement } from "@/lib/api/yearEnd";
import { UdinBox } from "@/components/year-end/UdinBox";
import { getSupabaseClient } from "@/lib/supabase/client";
import { CardGridSkeleton } from "@/components/ui/skeleton";
import { useEngagementId } from "../_engagementId";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { useClientEntityType } from "@/lib/clients/useClientEntityType";
import { usesScheduleIII } from "@/lib/entityObligations";
import { formatDate } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { objectOrNull } from "@/lib/api/shape";

function timeAgo(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

const EXPORT_CONFIGS: {
  type: "financial_statements" | "notes" | "complete_pack";
  label: string;
  description: string;
  icon: React.ElementType;
  primary?: boolean;
}[] = [
  {
    type: "financial_statements",
    label: "Financial Statements PDF",
    // Filled per entity below — Schedule III is a Companies Act schedule
    // (§129(1)) and naming it here for a proprietorship or firm would label
    // the deliverable with a format that does not bind it.
    description: "",
    icon: BarChart3,
  },
  {
    type: "notes",
    label: "Notes to Accounts PDF",
    description: "All notes to accounts (auto-generated + manual)",
    icon: FileText,
  },
  {
    type: "complete_pack",
    label: "Complete Year-End Pack",
    description: "Financial statements + notes + adjustments register",
    icon: Package,
    primary: true,
  },
];

const TYPE_LABELS: Record<string, string> = {
  financial_statements: "Financial Statements",
  notes: "Notes to Accounts",
  complete_pack: "Complete Pack",
};

export default function ExportsPage() {
  // window.location, not useParams(): on the deployed static export every
  // dynamic segment is "_placeholder" (see ../_engagementId.ts).
  const engagementId = useEngagementId();
  const { clientId } = useClientNav();
  const entity = useClientEntityType(clientId);
  // Schedule III (Companies Act 2013 §129(1)) binds companies. Naming it on a
  // deliverable a proprietorship or firm is about to hand its client would
  // assert a format that does not apply — the same wrong claim the landing
  // subtitle already gates. One predicate, both places.
  const statementsDescription = usesScheduleIII(entity.entityType)
    ? "Balance Sheet and P&L in Schedule III format"
    : "Balance Sheet and P&L";

  const [exports, setExports] = useState<ExportRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [generatingType, setGeneratingType] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [toast, setToast] = useState<{ msg: string; ok: boolean } | null>(null);
  const [engagement, setEngagement] = useState<YearEndEngagement | null>(null);

  const load = useCallback(async () => {
    // Right after router.push the id is still "" for one render (the hook
    // reads window.location, which has not moved yet) — querying with it
    // sends `engagement_id=eq.` to PostgREST. The effect re-runs with the id.
    if (!engagementId) return;
    setLoading(true);
    setError(null);
    try {
      // Both are plain filtered/single-row selects (year_end_exports,
      // year_end_engagements; RLS-scoped to the firm) — no server-side
      // computation, so read directly instead of round-tripping through the
      // FastAPI backend. Mirrors routers/year_end_exports.py::list_exports
      // (same table, engagement_id filter, created_at-desc ordering) and
      // routers/year_end.py::get_engagement (single row by id) — the
      // `status` and the UDIN of the latter are used here.
      const supabase = getSupabaseClient();
      const [exRes, engRes] = await Promise.all([
        supabase
          .from("year_end_exports")
          .select("*")
          .eq("engagement_id", engagementId)
          .order("created_at", { ascending: false }),
        supabase.from("year_end_engagements").select("*").eq("id", engagementId).single(),
      ]);
      if (exRes.error) throw exRes.error;
      setExports((exRes.data as ExportRecord[]) ?? []);
      if (!engRes.error && engRes.data) setEngagement(engRes.data as YearEndEngagement);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [engagementId]);

  useEffect(() => { load(); }, [load]);

  // A success may go by itself; a FAILURE stays until the CA dismisses it.
  // Generating a PDF takes several seconds, so a failure that cleared itself
  // after five was routinely gone before anybody looked — the export simply
  // appeared to do nothing. One timer, cleared on every new message, so a
  // success's pending timeout cannot wipe the failure that replaced it.
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => {
    if (toastTimer.current) clearTimeout(toastTimer.current);
  }, []);

  function showToast(msg: string, ok: boolean) {
    if (toastTimer.current) {
      clearTimeout(toastTimer.current);
      toastTimer.current = null;
    }
    setToast({ msg, ok });
    if (ok) toastTimer.current = setTimeout(() => setToast(null), 5000);
  }

  function dismissToast() {
    if (toastTimer.current) {
      clearTimeout(toastTimer.current);
      toastTimer.current = null;
    }
    setToast(null);
  }

  async function handleGenerate(type: "financial_statements" | "notes" | "complete_pack") {
    setGeneratingType(type);
    try {
      const res = await yearEndApi.exports.generate(engagementId, type);
      if (!res.success) throw new Error(res.error ?? "Failed to generate");
      const created = objectOrNull<ExportRecord>(res.data);
      if (!created) throw new Error("The answer came back in a form this screen cannot read. Reload to see the current state.");
      setExports((prev) => [created, ...prev]);
      showToast(`${TYPE_LABELS[type]} generated successfully.`, true);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Generation failed", false);
    } finally {
      setGeneratingType(null);
    }
  }

  async function handleDownload(record: ExportRecord) {
    setDownloadingId(record.id);
    try {
      // Export records don't carry a download URL themselves — only the
      // storage path. A signed URL (1hr expiry) is minted fresh on every
      // download instead of being cached from generate-time.
      const res = await yearEndApi.exports.download(engagementId, record.id);
      if (!res.success) throw new Error(res.error ?? "Failed to get download link");
      window.open(res.data.download_url, "_blank");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Download failed", false);
    } finally {
      setDownloadingId(null);
    }
  }

  // Most recent export per type
  const latestByType: Record<string, ExportRecord | undefined> = {};
  for (const exp of exports) {
    if (!latestByType[exp.export_type]) latestByType[exp.export_type] = exp;
  }

  const isDraft = engagement?.status === "draft" || engagement?.status === "in_review";

  if (loading) {
    return (
      <div className="p-4 sm:p-6 space-y-4 max-w-4xl mx-auto">
        <CardGridSkeleton count={3} className="grid-cols-1 sm:grid-cols-3" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="p-4 sm:p-6">
        <div className="bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-4 text-sm text-state-problem">
          {error}
          <button onClick={load} className="ml-3 underline text-xs">Retry</button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-4xl mx-auto">
      {/* Draft warning banner */}
      {isDraft && (
        <div className="flex items-center gap-2 bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3">
          <AlertTriangle size={14} className="text-state-attention flex-shrink-0" />
          <p className="text-xs font-medium text-state-attention">
            DRAFT — All exports will be watermarked. Approve the engagement to generate final copies.
          </p>
        </div>
      )}

      {engagement && (
        <UdinBox engagementId={engagementId} recorded={engagement.udin ?? null} recordedAt={engagement.udin_recorded_at ?? null} onSaved={setEngagement} />
      )}

      {/* Export cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        {EXPORT_CONFIGS.map((cfg) => {
          const latest = latestByType[cfg.type];
          const Icon = cfg.icon;
          const description =
            cfg.type === "financial_statements" ? statementsDescription : cfg.description;
          const isGenerating = generatingType === cfg.type;

          return (
            <div
              key={cfg.type}
              className={`bg-white rounded-xl border p-4 space-y-3 flex flex-col ${
                cfg.primary ? "border-brand-light bg-brand-surface/30" : "border-ps-border"
              }`}
            >
              <div className="flex items-start gap-2">
                <Icon size={16} className={cfg.primary ? "text-brand" : "text-ps-label"} />
                <div className="flex-1 min-w-0">
                  <p className={`text-xs font-semibold ${cfg.primary ? "text-brand" : "text-ps-body"}`}>
                    {cfg.label}
                  </p>
                  <p className="text-3xs text-ps-hint mt-0.5">{description}</p>
                </div>
              </div>

              {latest && (
                <p className="text-3xs text-ps-hint">
                  Last generated: {timeAgo(latest.generated_at ?? latest.created_at)}
                  {(latest.is_draft ?? false) && " · DRAFT"}
                </p>
              )}

              <div className="flex gap-2 mt-auto">
                <Button variant="plain" size="none"
                  onClick={() => handleGenerate(cfg.type)}
                  disabled={!!generatingType}
                  className={`flex-1 flex items-center justify-center gap-1.5 text-xs py-2 rounded-lg disabled:opacity-50 ${
                    cfg.primary
                      ? "bg-gold text-brand-dark hover:bg-gold-hover"
                      : "border border-ps-border text-ps-label hover:bg-ps-bg"
                  }`}
                >
                  {isGenerating ? <Loader2 size={11} className="animate-spin" /> : null}
                  {isGenerating ? "Generating…" : "Generate"}
                </Button>
                {latest && (
                  <button
                    onClick={() => handleDownload(latest)}
                    disabled={downloadingId === latest.id}
                    className="flex items-center gap-1 text-xs px-2 py-2 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label disabled:opacity-50"
                    title="Download latest"
                  >
                    {downloadingId === latest.id ? <Loader2 size={11} className="animate-spin" /> : <Download size={11} />}
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* The outcome sits directly under the buttons that caused it, not at
          the top of the page where it used to render out of sight. */}
      {toast && (
        <div
          role={toast.ok ? "status" : "alert"}
          className={`rounded-lg px-4 py-3 text-xs font-medium border flex items-start justify-between gap-3 ${toast.ok ? "bg-state-ready-surface border-state-ready-border text-state-ready" : "bg-state-problem-surface border-state-problem-border text-state-problem"}`}
        >
          <span className="min-w-0 break-words">{toast.msg}</span>
          <button
            type="button"
            onClick={dismissToast}
            aria-label="Dismiss message"
            title="Dismiss"
            className="shrink-0"
          >
            <X size={12} />
          </button>
        </div>
      )}

      {/* Export history table */}
      {exports.length > 0 && (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="px-4 py-3 border-b border-ps-border">
            <p className="text-xs font-semibold text-ps-body">Export History</p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                  <th className="px-4 py-2.5 text-left font-semibold">Type</th>
                  <th className="px-3 py-2.5 text-left font-semibold">Version</th>
                  <th className="px-3 py-2.5 text-left font-semibold">Generated By</th>
                  <th className="px-3 py-2.5 text-left font-semibold">Date</th>
                  <th className="px-3 py-2.5 text-left font-semibold">Status</th>
                  <th className="px-4 py-2.5 text-left font-semibold">Download</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {exports.map((exp) => (
                  <tr key={exp.id} className="hover:bg-ps-bg">
                    <td className="px-4 py-2.5 text-ps-body">{TYPE_LABELS[exp.export_type] ?? exp.export_type}</td>
                    <td className="px-3 py-2.5 text-ps-label">v{exp.version_number ?? 1}</td>
                    <td className="px-3 py-2.5 text-ps-label">{exp.generated_by ?? exp.created_by}</td>
                    <td className="px-3 py-2.5 text-ps-label whitespace-nowrap">
                      {formatDate(exp.generated_at ?? exp.created_at)}
                    </td>
                    <td className="px-3 py-2.5">
                      {(exp.is_draft ?? false) ? (
                        <span className="text-3xs font-medium px-1.5 py-0.5 rounded-full bg-state-attention-surface text-state-attention">Draft</span>
                      ) : (
                        <span className="text-3xs font-medium px-1.5 py-0.5 rounded-full bg-state-ready-surface text-state-ready">Final</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      <button
                        onClick={() => handleDownload(exp)}
                        disabled={downloadingId === exp.id}
                        className="flex items-center gap-1 text-xs text-link hover:underline disabled:opacity-50"
                      >
                        {downloadingId === exp.id ? <Loader2 size={11} className="animate-spin" /> : <Download size={11} />} Download
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {exports.length === 0 && (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            className="py-10"
            title="No exports generated yet"
            description="Press Generate above to produce one; each export is listed here with the time it was made."
          />
        </div>
      )}
    </div>
  );
}

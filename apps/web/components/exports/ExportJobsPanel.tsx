"use client";

/**
 * The firm's books exports prepared in the background (POST-A-205, slice 5): where each stands, what it found, and a Download for a
 * finished one whose seven days are not up. Every date, size and status is the server's. While one is being prepared the list is read
 * again every ten seconds, and stops when none is.
 */
import { useCallback, useEffect, useState } from "react";
import { api, type DataExportJob } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { formatDateTime } from "@/lib/dates/format";

const STATUS_WORDS: Record<DataExportJob["status"], string> = {
  queued: "Waiting to start",
  running: "Being prepared",
  done: "Ready",
  failed: "Failed",
  expired: "Removed after seven days",
};

function size(bytes: number | null): string {
  if (!bytes) return "";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function ExportJobsPanel({ refreshKey = 0 }: { refreshKey?: number }) {
  const [rows, setRows] = useState<DataExportJob[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [opening, setOpening] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await api.dataExport.jobs();
      if (!res?.success) throw new Error(res?.error || "The prepared exports could not be read.");
      setRows(Array.isArray(res.data?.jobs) ? res.data.jobs : []);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The prepared exports could not be read.");
    }
  }, []);

  useEffect(() => { void load(); }, [load, refreshKey]);

  const busy = (rows ?? []).some((r) => r.status === "queued" || r.status === "running");
  useEffect(() => {
    if (!busy) return;
    const t = window.setInterval(() => { void load(); }, 10_000);
    return () => window.clearInterval(t);
  }, [busy, load]);

  async function download(job: DataExportJob) {
    setOpening(job.id);
    setError(null);
    try {
      const res = await api.dataExport.jobLink(job.id);
      if (!res?.success || !res.data?.url) throw new Error(res?.error || "The link to this export could not be made.");
      window.open(res.data.url, "_blank", "noopener");
    } catch (e) {
      setError(e instanceof Error ? e.message : "The link to this export could not be made.");
    } finally {
      setOpening(null);
    }
  }

  if (rows === null && !error) return <LoadingRegion label="Reading the prepared exports"><SkeletonText lines={2} /></LoadingRegion>;
  return (
    <div className="space-y-2">
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      {rows && rows.length === 0 && (
        <p className="text-xs text-ps-hint">An export you ask for is prepared in the background and listed here for seven days.</p>
      )}
      {rows && rows.length > 0 && (
        <ul className="divide-y divide-ps-border rounded-xl border border-ps-border bg-white shadow-sm">
          {rows.map((r) => (
            <li key={r.id} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0 text-xs">
                <p className="font-medium text-ps-ink break-words">{r.scope === "firm" ? "The whole firm" : (r.client_name ?? "A client")}</p>
                <p className="text-ps-label">
                  {STATUS_WORDS[r.status]} · asked {formatDateTime(r.requested_at)}
                  {r.status === "done" && r.expires_at ? ` · ${size(r.file_bytes)}, kept until ${formatDateTime(r.expires_at)}` : ""}
                </p>
                {r.error && <p className="text-state-problem">{r.error}</p>}
                {r.status === "done" && (r.summary?.clients ?? []).some((c) => c.status !== "written") && (
                  <p className="text-state-attention">
                    Left out: {(r.summary?.clients ?? []).filter((c) => c.status !== "written").map((c) => c.client_name).join(", ")}. The file&apos;s manifest says why.
                  </p>
                )}
              </div>
              {r.status === "done" && (
                <Button variant="plain" size="none" spinner={false} disabled={opening === r.id} onClick={() => download(r)}
                  className="shrink-0 rounded-lg border border-ps-border px-3 py-1.5 text-xs text-ps-body hover:bg-ps-bg disabled:opacity-50">
                  {opening === r.id ? "Opening…" : "Download"}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

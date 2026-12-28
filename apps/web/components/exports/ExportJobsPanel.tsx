"use client";

/**
 * The firm's exports prepared in the background (POST-A-205, slice 5): where each stands, what it found, and a Download for a
 * finished one whose seven days are not up. Every date, size and status is the server's. While one is being prepared the list is read
 * again every ten seconds, and stops when none is.
 */
import { useCallback, useEffect, useState } from "react";
import { api, type DataExportJob } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { formatDateTime } from "@/lib/dates/format";
import { EXPORT_KINDS } from "@/components/exports/AskForExport";

const STATUS_WORDS: Record<DataExportJob["status"], string> = {
  queued: "Waiting to start",
  running: "Being prepared",
  done: "Ready",
  failed: "Failed",
  expired: "Removed after seven days",
};

const KIND_WORDS = Object.fromEntries(EXPORT_KINDS.map((k) => [k.kind, k.title]));

/** What an export found wrong with itself or could not hold, in the server's words. */
function remarks(job: DataExportJob): string[] {
  const s = job.summary ?? {};
  const wrong = [...(s.problems ?? []), ...(s.clients ?? []).flatMap((c) => (c.problems ?? []).map((p) => `${c.client_name}: ${p}`))];
  return [s.nothing, s.left_out, s.note, ...wrong.slice(0, 3), wrong.length > 3 ? `And ${wrong.length - 3} more, listed in the file.` : null].filter((x): x is string => Boolean(x));
}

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

  async function download(job: DataExportJob, part: number) {
    setOpening(`${job.id}-${part}`);
    setError(null);
    try {
      const res = await api.dataExport.jobLink(job.id, part);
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
                <p className="font-medium text-ps-ink break-words">{KIND_WORDS[r.kind] ?? "Export"}, {r.scope === "firm" ? "the whole firm" : (r.client_name ?? "a client")}</p>
                <p className="text-ps-label">
                  {STATUS_WORDS[r.status]} · asked {formatDateTime(r.requested_at)}
                  {r.status === "done" && r.expires_at ? ` · ${size(r.file_bytes)}, kept until ${formatDateTime(r.expires_at)}` : ""}
                </p>
                {r.error && <p className="text-state-problem">{r.error}</p>}
                {r.status === "done" && (r.summary?.clients ?? []).some((c) => c.status === "left out") && (
                  <p className="text-state-attention">
                    Left out: {(r.summary?.clients ?? []).filter((c) => c.status === "left out").map((c) => c.client_name).join(", ")}. The file&apos;s manifest says why.
                  </p>
                )}
                {r.status === "done" && remarks(r).map((line) => <p key={line} className="text-ps-label">{line}</p>)}
                {r.status === "done" && r.parts.length > 1 && <p className="text-ps-label">In {r.parts.length} files. Download each and extract them into one folder.</p>}
              </div>
              {r.status === "done" && (
                <div className="flex shrink-0 flex-wrap gap-2">
                  {(r.parts.length ? r.parts : [{ part: 1 }]).map((p) => (
                    <Button key={p.part} variant="plain" size="none" spinner={false} disabled={opening !== null} onClick={() => download(r, p.part)}
                      className="rounded-lg border border-ps-border px-3 py-1.5 text-xs text-ps-body hover:bg-ps-bg disabled:opacity-50">
                      {opening === `${r.id}-${p.part}` ? "Opening…" : r.parts.length > 1 ? `Download ${p.part} of ${r.parts.length}` : "Download"}
                    </Button>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

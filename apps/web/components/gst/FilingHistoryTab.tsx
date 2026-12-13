"use client";

// The filing history tab of the GST workspace, loaded when it is opened (POST-A-133).
import { useState, useEffect, useCallback } from "react";
import { TableSkeleton } from "@/components/ui/skeleton";
import { apiFetch, STATUS_COLORS } from "@/components/gst/gstWorkspaceShared";

export default function FilingHistoryTab({ clientId }: { clientId: string }) {
  const [data, setData] = useState<{ gstr1_filed: Record<string, unknown>[]; gstr3b_filed: Record<string, unknown>[] } | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(() => {
    setLoading(true);
    apiFetch(`/api/gst-workspace/filing-history?client_id=${clientId}`)
      .then((r) => {
        if (r.success) { setData(r.data); setLoadError(null); }
        else { setData(null); setLoadError(r.error ?? "Failed to load filing history."); }
      })
      .catch(() => { setData(null); setLoadError("Failed to load filing history. Please try again."); })
      .finally(() => setLoading(false));
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  if (loading) return <TableSkeleton cols={4} bare />;
  if (!data) return (
    <div className="text-center py-6 space-y-2">
      <p className="text-sm text-state-problem">{loadError ?? "Failed to load filing history."}</p>
      <button onClick={load} className="text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
    </div>
  );

  // Latest period first, as the server ranks it (`period_order`); the two lists are merged, not re-ranked here. It was
  // sorted by when each row was CREATED, which is the order the filings were keyed in and not the order of the periods.
  const all = ([
    ...(data.gstr1_filed ?? []).map((r) => ({ ...r, type: "GSTR-1" })),
    ...(data.gstr3b_filed ?? []).map((r) => ({ ...r, type: "GSTR-3B" })),
  ] as Record<string, unknown>[]).sort((a, b) =>
    Number(b.period_order ?? 0) - Number(a.period_order ?? 0)
    || String(a.type).localeCompare(String(b.type))
  );

  return (
    <div className="space-y-4">
      <h3 className="font-medium">Filing History</h3>
      <div className="ps-table-scroll"><table className="w-full text-sm border-collapse">
        <thead>
          <tr className="bg-ps-bg text-left">
            <th className="px-3 py-2 border-b">Type</th>
            <th className="px-3 py-2 border-b">Period</th>
            <th className="px-3 py-2 border-b">ARN</th>
            <th className="px-3 py-2 border-b">Status</th>
          </tr>
        </thead>
        <tbody>
          {all.map((r) => (
            <tr key={r.id as string} className="border-b hover:bg-ps-bg">
              <td className="px-3 py-2 font-medium">{r.type as string}</td>
              <td className="px-3 py-2">{r.period as string}</td>
              <td className="px-3 py-2 text-xs">{(r.arn as string) ?? "—"}</td>
              <td className="px-3 py-2">
                <span className={`text-xs px-2 py-0.5 rounded-full ${STATUS_COLORS[r.status as string] ?? ""}`}>
                  {r.status as string}
                </span>
              </td>
            </tr>
          ))}
          {all.length === 0 && (
            <tr><td colSpan={4} className="px-3 py-4 text-center text-ps-hint"><div>No filed returns yet.</div></td></tr>
          )}
        </tbody>
      </table></div>
    </div>
  );
}

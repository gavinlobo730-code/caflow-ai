"use client";

/**
 * The reports the daily run PREPARED from the firm's schedules (PRE-B-002): each is opened, sent or put aside here, and nothing is
 * mailed except by the Send on its row. Every word about a report's state, and every refusal, is the server's; the server judges the
 * recipients again at the moment Send is pressed and says who was reached.
 */

import { useCallback, useEffect, useState } from "react";
import { FileSpreadsheet, FileText, Send, Archive, AlertCircle } from "lucide-react";
import { api, type ScheduledReportRun } from "@/lib/api";
import { readWindow } from "@/lib/lists/readWindow";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatDate, formatDateTime } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/states";
import { SectionPlaceholder } from "@/components/ui/page-frame";

const LIMIT = 100;

export function ScheduledReportRuns({
  mailSentence,
  recipientsOf,
  onMessage,
}: {
  /** The server's sentence when the practice's mail is switched off, or null when it is on. */
  mailSentence: string | null;
  /** The schedule's stored recipients, for the confirmation; the server judges them again. */
  recipientsOf: (scheduleId: string) => string[] | undefined;
  onMessage: (message: string, type: "success" | "error") => void;
}) {
  const [runs, setRuns] = useState<ScheduledReportRun[] | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await api.scheduledReports.runs(LIMIT);
      const window = readWindow<ScheduledReportRun>(res?.data, "runs", LIMIT);
      if (!window) throw new Error("The prepared reports could not be read.");
      setRuns(window.rows);
      setHasMore(window.hasMore);
      setLoadError(null);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "The prepared reports could not be read.");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function open(run: ScheduledReportRun, format: "pdf" | "xlsx") {
    setBusy(true);
    try {
      const res = await api.scheduledReports.openFile(run.id, format);
      if (!res?.data?.url) throw new Error("The file could not be opened just now. Try again in a minute.");
      window.open(res.data.url, "_blank");
    } catch (e) {
      onMessage(e instanceof Error ? e.message : "The file could not be opened just now.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function send(run: ScheduledReportRun) {
    const to = recipientsOf(run.schedule_id) ?? [];
    const who = to.length ? to.join(", ") : "the recipients on its schedule";
    if (!(await confirmDialog({
      message: `Send the ${run.report_label} of ${run.client_name ?? "this client"} for ${run.period_label} to ${who}? `
        + "Each recipient is checked again before anything is sent.",
      confirmLabel: "Send",
    }))) return;
    setBusy(true);
    try {
      const res = await api.scheduledReports.send(run.id);
      const out = objectOrNull<{ sent_to?: string[]; problem?: string | null }>(res?.data);
      if (!out) throw new Error("It is not known whether the report was sent. Refresh the list before sending again.");
      if (out.problem) onMessage(out.problem, "error");
      else onMessage(`Sent to ${arrayOrEmpty<string>(out.sent_to).join(", ")}.`, "success");
    } catch (e) {
      onMessage(e instanceof Error ? e.message : "The report was not sent.", "error");
    } finally {
      setBusy(false);
      await load();
    }
  }

  async function dismiss(run: ScheduledReportRun) {
    if (!(await confirmDialog({
      message: `Put aside the ${run.report_label} of ${run.client_name ?? "this client"} for ${run.period_label}? `
        + "It stays on this list as put aside and is not sent.",
      confirmLabel: "Put aside",
    }))) return;
    setBusy(true);
    try {
      await api.scheduledReports.dismiss(run.id);
      onMessage("Put aside.", "success");
    } catch (e) {
      onMessage(e instanceof Error ? e.message : "The report was not put aside.", "error");
    } finally {
      setBusy(false);
      await load();
    }
  }

  return (
    <section aria-labelledby="prepared-reports" className="space-y-3">
      <h2 id="prepared-reports" className="text-sm font-semibold text-ps-ink">Prepared reports</h2>
      {mailSentence && <Callout tone="problem">{mailSentence}</Callout>}
      {runs === null && !loadError ? (
        <SectionPlaceholder label="Loading prepared reports" shape="list" rows={3} />
      ) : loadError ? (
        <div className="bg-white rounded-xl border border-ps-border px-5 py-8 text-center shadow-sm">
          <AlertCircle className="w-6 h-6 text-state-problem mx-auto mb-2" />
          <p className="text-sm text-state-problem font-medium">{loadError}</p>
          <Button variant="plain" size="none" spinner={false} onClick={() => load()}
            className="mt-3 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">
            Retry
          </Button>
        </div>
      ) : (runs ?? []).length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            icon={<FileText size={28} />}
            title="No report has been prepared yet"
            description="A schedule prepares its report on its due day, early in the morning. It appears here for you to check and send."
          />
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-ps-border text-xs text-ps-label bg-ps-bg">
                <th className="px-5 py-3 text-left font-semibold">Report</th>
                <th className="px-4 py-3 text-left font-semibold">Client</th>
                <th className="px-4 py-3 text-left font-semibold">Period</th>
                <th className="px-4 py-3 text-left font-semibold">Due</th>
                <th className="px-4 py-3 text-left font-semibold">State</th>
                <th className="px-5 py-3 text-left font-semibold">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {(runs ?? []).map(run => (
                <tr key={run.id} className="align-top">
                  <td className="px-5 py-3 text-xs font-medium text-ps-ink">{run.report_label}</td>
                  <td className="px-4 py-3 text-xs text-ps-label">{run.client_name ?? "Client not named"}</td>
                  <td className="px-4 py-3 text-xs text-ps-label">{run.period_label}</td>
                  <td className="px-4 py-3 text-xs text-ps-label">{formatDate(run.due_on)}</td>
                  <td className="px-4 py-3 text-xs text-ps-label max-w-[260px]">
                    <p className="font-medium text-ps-ink">{run.status_label}</p>
                    {run.sent_at && <p>{formatDateTime(run.sent_at)}</p>}
                    {arrayOrEmpty<string>(run.sent_to).length > 0 && <p>To {arrayOrEmpty<string>(run.sent_to).join(", ")}</p>}
                    {run.problem && <p className="text-state-problem">{run.problem}</p>}
                  </td>
                  <td className="px-5 py-3">
                    <div className="flex flex-wrap gap-2">
                      {arrayOrEmpty<ScheduledReportRun["files"][number]>(run.files).map(f => (
                        <Button key={f.format} variant="plain" size="none" disabled={busy}
                          onClick={() => open(run, f.format)}
                          className="flex items-center gap-1 text-xs text-brand hover:underline">
                          {f.format === "pdf" ? <FileText size={12} /> : <FileSpreadsheet size={12} />}
                          Open {f.format === "pdf" ? "PDF" : "Excel"}
                        </Button>
                      ))}
                      {run.can_send && (
                        <Button variant="plain" size="none" disabled={busy || mailSentence !== null}
                          onClick={() => send(run)}
                          className="flex items-center gap-1 text-xs font-medium text-brand hover:underline">
                          <Send size={12} /> Send
                        </Button>
                      )}
                      {run.can_dismiss && (
                        <Button variant="plain" size="none" disabled={busy}
                          onClick={() => dismiss(run)}
                          className="flex items-center gap-1 text-xs text-ps-label hover:underline">
                          <Archive size={12} /> Put aside
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {hasMore && (
            <p className="px-5 py-2 text-xs text-ps-hint border-t border-ps-border">
              Showing the latest {LIMIT} prepared reports. Older ones are not listed here.
            </p>
          )}
        </div>
      )}
    </section>
  );
}

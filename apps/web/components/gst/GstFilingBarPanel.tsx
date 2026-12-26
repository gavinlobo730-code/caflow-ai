"use client";

/**
 * Unfiled GST returns at or near the three-year bar (POST-B-095; CGST Act ss.37(5), 39(11), 44(2) and 52(15), inserted by the Finance Act
 * 2023). Each section says a return "shall not be allowed" to be furnished three years after its due date, and GSTN enforces it on the
 * portal from the July 2025 tax period. The bar rolls forward every month, which no practice can follow by hand across its clients.
 *
 * THIS SCREEN DECIDES NOTHING: which returns are listed, their last day, whether one is past, and every sentence are the server's
 * (`domain/gst/filing_bar`). The words are the owner's choice: "cannot be furnished on the portal", never "time-barred". A list that
 * could not be read says so, never that there is nothing near the bar. Nothing is shown when the server finds nothing.
 */
import { useCallback, useEffect, useState } from "react";
import { CalendarX2 } from "lucide-react";
import { api, type GstFilingBar } from "@/lib/api";
import { objectOrNull, arrayOrEmpty } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";

export function GstFilingBarPanel({ clientId }: { clientId?: string }) {
  const [report, setReport] = useState<GstFilingBar | null>(null);
  const [failed, setFailed] = useState("");

  const load = useCallback(async () => {
    setFailed("");
    try {
      const r = await api.complianceOps.gstFilingBar(clientId);
      const got = r?.success ? objectOrNull<GstFilingBar>(r.data) : null;
      if (!got) throw new Error(r?.error ?? "The GST returns near the three-year limit could not be read.");
      setReport({ ...got, rows: arrayOrEmpty(got.rows) });
    } catch (e) {
      setReport(null);
      setFailed(e instanceof Error ? e.message : "The GST returns near the three-year limit could not be read.");
    }
  }, [clientId]);

  useEffect(() => { void load(); }, [load]);

  if (failed) {
    return (
      <div className="rounded-xl border border-ps-border bg-white p-4 shadow-sm" data-gst-filing-bar="unread">
        <p role="alert" className="text-sm text-state-problem">{failed}</p>
        <p className="mt-1 text-xs text-ps-label">That is not the same as no return being near the limit.</p>
        <Button type="button" size="sm" variant="outline" className="mt-2" onClick={() => load()}>Try again</Button>
      </div>
    );
  }
  const rows = arrayOrEmpty<GstFilingBar["rows"][number]>(report?.rows);
  if (!report || rows.length === 0) return null;

  const past = rows.filter((r) => r.state === "past").length;
  return (
    <section className="rounded-xl border border-state-attention-border bg-white shadow-sm" aria-labelledby="gst-filing-bar" data-gst-filing-bar="ready">
      <div className="border-b border-ps-border px-5 py-4">
        <h2 id="gst-filing-bar" className="flex items-center gap-2 text-sm font-semibold text-ps-ink">
          <CalendarX2 size={15} className="text-state-attention" />
          GST returns near the three-year limit
        </h2>
        <p className="mt-1 text-xs text-ps-label">
          {past > 0 ? `${past} cannot be furnished on the portal any more. ` : ""}
          Listed when the last day is within {report.within_days} days or has passed. {report.source}
        </p>
        {report.extension_note && <p className="mt-1 text-xs text-ps-label">{report.extension_note}</p>}
      </div>
      {/* One card per row on a phone (`table.ps-cards`): the long sentence beside four narrow columns made each row a tower. */}
      <div>
        <table className="w-full text-sm ps-cards">
          <thead>
            <tr className="bg-ps-bg text-left text-2xs uppercase tracking-wide text-ps-label">
              {!clientId && <th scope="col" className="px-5 py-2 font-medium">Client</th>}
              <th scope="col" className="px-5 py-2 font-medium">Return</th>
              <th scope="col" className="px-5 py-2 font-medium">Due</th>
              <th scope="col" className="px-5 py-2 font-medium">Last day</th>
              <th scope="col" className="px-5 py-2 font-medium">Where it stands</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.obligation_id ?? `${r.client_id}-${r.obligation_type}-${r.due_date}`} className="border-t border-ps-border align-top">
                {!clientId && <td data-label="Client" className="px-5 py-2 text-ps-ink">{r.client_name ?? "A client"}</td>}
                <td data-label="Return" className="px-5 py-2 text-ps-ink">{r.period_label ?? r.return_name}</td>
                <td data-label="Due" className="px-5 py-2 whitespace-nowrap text-ps-label">{formatDate(r.due_date)}</td>
                <td data-label="Last day" className="px-5 py-2 text-ps-label">
                  {formatDate(r.last_day)}
                  {r.last_day_if_extended ? ` (or ${formatDate(r.last_day_if_extended)})` : ""}
                </td>
                <td data-label="Where it stands" className={`px-5 py-2 ${r.state === "past" ? "text-state-problem" : "text-ps-body"}`}>{r.sentence}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

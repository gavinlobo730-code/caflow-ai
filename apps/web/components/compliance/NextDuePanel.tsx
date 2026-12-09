"use client";

import { useEffect, useState } from "react";
import { api, type NextDue, type NextDueRow } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

/**
 * What this client has due next in GST or TDS (POST-A-688), from the compliance calendar's own records: for each kind of return
 * or deposit, the earliest one not yet filed, with its period and due date, nearest first. The server decides what is open and
 * what is overdue; this draws it. A calendar with nothing on it and one where everything is filed are said in the server's
 * words, never shown as nothing due.
 */
export function NextDuePanel({ clientId, area }: { clientId: string; area: "gst" | "tds" }) {
  const [data, setData] = useState<NextDue | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setFailed(false);
    api.complianceOps.nextDue(clientId, area)
      .then((res) => {
        if (cancelled) return;
        // `objectOrNull` at the setter and `arrayOrEmpty` at the read: `{}` is truthy and would pass a bare check.
        const answer = res.success ? objectOrNull<NextDue>(res.data) : null;
        if (!answer) { setFailed(true); return; }
        setData(answer);
      })
      .catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; };
  }, [clientId, area]);

  const rows = arrayOrEmpty<NextDueRow>(data?.rows);

  return (
    <section className="rounded border p-4" aria-labelledby={`next-due-${area}`}>
      <h3 id={`next-due-${area}`} className="text-sm font-semibold text-ps-ink">What is due next</h3>
      {failed ? (
        <p className="mt-2 text-sm text-state-problem" role="status">
          What is due next could not be loaded. The Deadlines list has this client&apos;s dates.
        </p>
      ) : data === null ? (
        <LoadingRegion label="Loading what is due next">
          <SkeletonText lines={3} />
        </LoadingRegion>
      ) : rows.length === 0 ? (
        <p className="mt-2 text-sm text-ps-muted">{data.sentence}</p>
      ) : (
        <ul className="mt-2 divide-y divide-ps-border">
          {rows.map((r) => (
            <li key={r.obligation_type} className="flex items-center justify-between gap-3 py-2 text-sm">
              <span className="min-w-0">
                <span className="font-medium text-ps-ink">{r.name}</span>
                {r.period_label ? <span className="text-ps-muted"> · {r.period_label}</span> : null}
              </span>
              <span className={r.overdue ? "shrink-0 font-medium text-state-problem" : "shrink-0 text-ps-ink"}>
                {r.overdue ? `Overdue since ${formatDate(r.due_date)}` : `Due ${formatDate(r.due_date)}`}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

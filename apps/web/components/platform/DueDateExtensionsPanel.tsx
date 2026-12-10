"use client";

/**
 * The central list of due-date extensions (POST-B-324, migration 803), on the platform pages, READ ONLY since 7-12-2026.
 *
 * The owner's decision of the night of 6 to 7 December 2026 (POST-A-653): an extension is recorded in the product's own code,
 * from the notification read in full and stored with the repository's primary sources, where every entry is reviewed and
 * tested; the API writes it into this list when it starts and moves every obligation it covers, in every firm. So this panel
 * shows what is in force and what was withdrawn, and offers no form: a date typed here could not be traced to the text it came
 * from. The list ships empty.
 */
import { useCallback, useEffect, useState } from "react";
import { api, type DueDateExtension } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { EmptyState } from "@/components/ui/states";

export function DueDateExtensionsPanel() {
  const [rows, setRows] = useState<DueDateExtension[] | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const res = await api.platform.dueDateExtensions();
      if (!res?.success) throw new Error(res?.error ?? "The extensions did not load.");
      const d = objectOrNull<{ rows: DueDateExtension[] }>(res.data);
      setRows(arrayOrEmpty<DueDateExtension>(d?.rows));
    } catch (e) {
      setRows(null);
      setError(e instanceof Error ? e.message : "The extensions did not load.");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  return (
    <section aria-label="Due-date extensions" className="rounded-xl border border-ps-border bg-white p-4 space-y-3 shadow-sm">
      <div>
        <p className="text-sm font-semibold text-ps-ink">Due-date extensions</p>
        <p className="text-xs text-ps-label mt-0.5 max-w-[80ch]">
          One list for every firm. An extension is recorded in the product itself, from the notification read in full, and moves
          the due date of every obligation it covers in every firm; a firm cannot change it. This list shows what is in force and
          what was withdrawn.
        </p>
      </div>
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      {rows === null ? null : rows.length === 0 ? (
        <EmptyState title="No extension is in force"
          description="Every obligation carries the date its rule gives. An extension appears here once its notification has been read and recorded." />
      ) : (
        <ul className="divide-y divide-ps-border text-xs">
          {rows.map((r) => (
            <li key={r.id} className="py-2">
              <p className="text-ps-ink font-medium">
                {r.obligation_type}, periods from {formatDate(r.covers_from)} to {formatDate(r.covers_to)}: due {formatDate(r.extended_due_date)}
                {r.state_codes?.length ? ` (states ${r.state_codes.join(", ")})` : " (everywhere)"}
              </p>
              <p className="text-ps-label">{r.notification}, dated {formatDate(r.notification_date)}. Read: {r.read_from}</p>
              {r.withdrawn_at && <p className="text-state-problem">Withdrawn on {formatDate(r.withdrawn_at)}: {r.withdrawn_reason}</p>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

"use client";

/** The lines of a quotation or a goods receipt, read when it is opened. The server sends them in the document's own order. */
import { useEffect, useState } from "react";
import { Callout } from "@/components/ui/callout";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { failureSentence } from "@/lib/api/failureSentence";

export interface DocumentLineColumn<Row> { head: string; cell: (row: Row) => string; number?: boolean }

export function DocumentLines<Row extends { id: string }>({ read, version, columns }: {
  /** Asks the server for the lines. */
  read: () => Promise<{ success: boolean; data: unknown; error?: string | null }>;
  /** Reads again when this changes (the document's id and state). */
  version: string;
  columns: readonly DocumentLineColumn<Row>[];
}) {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setRows(null); setProblem(null);
    read().then((res) => {
      if (!live) return;
      const got = res.success && Array.isArray(res.data) ? (res.data as Row[]) : null;
      if (got) setRows(got);
      else setProblem(res.error ?? "The lines could not be read.");
    }).catch((e) => { if (live) setProblem(failureSentence(e, "The lines could not be read.", "read")); });
    return () => { live = false; };
    // `read` is written inline by its caller, so it is new on every render; `version` says when the answer can have changed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version]);

  if (problem) return <Callout tone="problem">{problem}</Callout>;
  if (!rows) return <LoadingRegion label="Reading the lines"><SkeletonText lines={2} /></LoadingRegion>;
  if (rows.length === 0) return <p className="text-sm text-ps-label">This document has no lines.</p>;
  return (
    <div className="overflow-x-auto rounded border border-ps-border">
      <table className="w-full text-sm">
        <thead>
          <tr className="bg-ps-bg text-left text-xs uppercase text-ps-label">
            {columns.map((c) => <th key={c.head} className={`px-3 py-2 ${c.number ? "text-right" : ""}`}>{c.head}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} className="border-t border-ps-border">
              {columns.map((c) => <td key={c.head} className={`px-3 py-2 ${c.number ? "text-right tabular-nums" : ""}`}>{c.cell(row)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

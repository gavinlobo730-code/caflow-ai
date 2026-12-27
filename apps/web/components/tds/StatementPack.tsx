"use client";

/**
 * HOW THIS STATEMENT IS FURNISHED (POST-A-476). No source read describes a way for software to furnish a TDS statement, so the
 * walk-through that simulated one was retired on the owner's decision of 16-12-2026 and this panel takes its place: the steps on
 * the department's side, the due date in force, the fee, who must furnish electronically, the correction route and what the texts read leave
 * open, each sentence the server's (`domain/tds/statement_pack`). It holds no rule of its own: it lays out what it is sent.
 */
import { useEffect, useState } from "react";

import { formatDate } from "@/lib/dates/format";
import { fetchTdsStatementPack, type TdsStatementPack } from "@/lib/data/tds";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

export function StatementPack({ financialYear, quarter, routingKey }: {
  financialYear: string; quarter: string; routingKey: string;
}) {
  const [pack, setPack] = useState<TdsStatementPack | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setPack(null);
    setError(null);
    fetchTdsStatementPack(financialYear, quarter, routingKey)
      .then((p) => { if (live) setPack(p); })
      .catch((e: unknown) => { if (live) setError(e instanceof Error ? e.message : "Could not read how this statement is furnished."); });
    return () => { live = false; };
  }, [financialYear, quarter, routingKey]);

  if (error) {
    return (
      <p className="text-xs text-ps-label">
        <strong className="text-ps-body">How to furnish this statement could not be read.</strong> {error}
      </p>
    );
  }
  if (!pack) {
    return <LoadingRegion label="Reading how this statement is furnished"><SkeletonText lines={3} /></LoadingRegion>;
  }
  return (
    <section aria-label="How to furnish this statement" className="rounded border border-ps-border bg-ps-bg px-3 py-3 text-sm space-y-2">
      <h4 className="font-semibold text-ps-ink">
        How to furnish Form {pack.form} for {pack.quarter} of FY {pack.financial_year}
      </h4>
      <p className="text-ps-body">
        Due by <strong>{formatDate(pack.due_date)}</strong>, under {pack.statute}. {pack.fee}
      </p>
      <ol className="list-decimal pl-5 space-y-1 text-ps-body">
        {pack.steps.map((s) => (
          <li key={s.text}>
            {s.text} <span className="text-xs text-ps-label">({s.source})</span>
          </li>
        ))}
      </ol>
      <p className="text-xs text-ps-body">{pack.who_must_go_electronic}</p>
      <p className="text-xs text-ps-body">{pack.correction}</p>
      {pack.not_confirmed && <p className="text-xs text-ps-label">{pack.not_confirmed}</p>}
    </section>
  );
}

"use client";

/**
 * Prepare returns — one return for every client on one page (POST-B-328): GSTR-1 and GSTR-3B of a month, the TDS statements of a quarter, the yearly company forms.
 *
 * Only the choice of return and period lives here; the list and its steps are `components/deadlines/ReturnsDesk`. Nothing is filed from this page.
 * CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
 */
import { useState } from "react";
import { useSearchParams } from "next/navigation";
import type { DeskKind } from "@/lib/api/returnsDesk";
import { ReturnsDesk } from "@/components/deadlines/ReturnsDesk";
import { usePermissions } from "@/lib/auth/AuthContext";
import { financialYearChoicesAround, monthEndsPassed, quartersPassed } from "@/lib/dates/periods";
import { formatMonthYear } from "@/lib/dates/format";
import { EmptyState } from "@/components/ui/states";
import { PageHeader } from "@/components/ui/page-header";
import { Field, Select } from "@/components/ui/field";
import { YearPicker } from "@/components/ui/year-picker";

const KINDS: Array<{ id: DeskKind; label: string; module: "gst" | "tds" | "mca" }> = [
  { id: "gstr1", label: "GSTR-1", module: "gst" },
  { id: "gstr3b", label: "GSTR-3B", module: "gst" },
  { id: "tds", label: "TDS statements", module: "tds" },
  { id: "mca", label: "Company forms", module: "mca" },
];

/** 2026-09-30 as the return's own way of writing a month, 092026. */
const asPeriod = (monthEnd: string) => `${monthEnd.slice(5, 7)}${monthEnd.slice(0, 4)}`;

export default function PrepareReturnsPage() {
  const { can } = usePermissions();
  const offered = KINDS.filter((k) => can(k.module, "read"));
  const wanted = useSearchParams().get("return");
  const [picked, setPicked] = useState<DeskKind | null>(null);
  const kind = (offered.find((k) => k.id === (picked ?? wanted)) ?? offered[0])?.id;
  const months = monthEndsPassed(24);
  const quarters = quartersPassed(12);
  // A return is prepared once its period is over, so each choice starts at the last one that is.
  const [month, setMonth] = useState(months[0]);
  const [quarterEnd, setQuarterEnd] = useState(quarters[0].end);
  const [year, setYear] = useState(financialYearChoicesAround(null)[1]);
  const [busy, setBusy] = useState(false);
  const quarter = quarters.find((q) => q.end === quarterEnd) ?? quarters[0];

  return (
    <div className="space-y-4 p-4 sm:p-6">
      <PageHeader back={{ href: "/deadlines", label: "Deadlines" }} title="Prepare returns"
        subtitle="One return for every client: prepare them together, then approve and record each one" />
      {kind === undefined ? (
        <EmptyState title="Nothing to prepare here" description="This page needs access to GST, TDS or company law. A Partner can give it on the Team page." />
      ) : (
        <>
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="flex max-w-full gap-1 overflow-x-auto border-b ps-tabs" role="group" aria-label="Which return">
              {offered.map((k) => (
                <button key={k.id} type="button" aria-pressed={k.id === kind} disabled={busy} onClick={() => setPicked(k.id)}
                  className={`whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium disabled:opacity-60 ${k.id === kind ? "border-brand text-brand" : "border-transparent text-ps-label hover:text-ps-body"}`}>
                  {k.label}
                </button>
              ))}
            </div>
            <div className="w-52">
              {(kind === "gstr1" || kind === "gstr3b") && (
                <Field label="Month"><Select value={month} disabled={busy} onChange={(e) => setMonth(e.target.value)}>
                  {months.map((m) => <option key={m} value={m}>{formatMonthYear(m)}</option>)}
                </Select></Field>
              )}
              {kind === "tds" && (
                <Field label="Quarter"><Select value={quarter.end} disabled={busy} onChange={(e) => setQuarterEnd(e.target.value)}>
                  {quarters.map((q) => <option key={q.end} value={q.end}>{q.quarter} FY {q.financialYear}</option>)}
                </Select></Field>
              )}
              {kind === "mca" && (
                <Field label="Financial year"><YearPicker value={year} onChange={setYear} className="w-full" /></Field>
              )}
            </div>
          </div>
          <Desk key={`${kind}-${month}-${quarter.end}-${year}`} kind={kind} month={asPeriod(month)} financialYear={kind === "tds" ? quarter.financialYear : year} quarter={quarter.quarter} onBusy={setBusy} />
        </>
      )}
    </div>
  );
}

/** One return of one period. Another choice is another list, so what was chosen, typed or said about the last one is not carried over (`key`, above). */
function Desk({ kind, month, financialYear, quarter, onBusy }: { kind: DeskKind; month: string; financialYear: string; quarter: string; onBusy: (busy: boolean) => void }) {
  const [at] = useState({ month, financialYear, quarter });
  return <ReturnsDesk kind={kind} at={at} onBusy={onBusy} />;
}

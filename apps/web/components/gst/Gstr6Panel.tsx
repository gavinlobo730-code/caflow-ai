"use client";

/**
 * An Input Service Distributor's month: who shares its credit, the services it was billed for, what is issued, and FORM GSTR-6 (POST-B-102).
 *
 * Every share, reason and figure is the server's (`services/isd_service.py`). Nothing on this panel files anything: the CA keys the return on the GST portal and records it here.
 */
import { useCallback, useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { Field, Select } from "@/components/ui/field";
import { OldBooksNote } from "@/components/ui/old-books-note";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { Gstr6HandOver } from "@/components/gst/Gstr6HandOver";
import { Gstr6Issue } from "@/components/gst/Gstr6Issue";
import { Gstr6Recipients } from "@/components/gst/Gstr6Recipients";
import { Gstr6Return } from "@/components/gst/Gstr6Return";
import { Gstr6Services } from "@/components/gst/Gstr6Services";
import { failureSentence } from "@/lib/api/failureSentence";
import { isdApi, type IsdMonth } from "@/lib/api/isd";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { monthsToOpen } from "@/lib/gst/isdMonth";
import { gstPeriodLabel } from "@/lib/gst/period";

const NOT_READ = "The distributor's month could not be read.";

/** What every part of the panel is handed: the month, what the person may do, and how to say what happened and read the month again. */
export interface Gstr6Part {
  clientId: string; month: IsdMonth; months: string[]; mayWrite: boolean;
  /** The rows of an earlier month ticked to go out with this one, by id. */
  also: ReadonlySet<string>;
  onAlso: (id: string, on: boolean) => void;
  /** Something changed: say it, and read the month again. */
  onDone: (words: string) => Promise<void>;
  onProblem: Dispatch<SetStateAction<string | null>>;
}

export default function Gstr6Panel({ clientId, gstin, openPeriod }: { clientId: string; gstin: string; openPeriod?: string | null }) {
  const { can } = usePermissions();
  const mayWrite = can("gst", "compute");
  const running = monthsToOpen(todayIstISO());
  // The month a return is due for is the one that has just ended. A ledger entry opens its own.
  const [period, setPeriod] = useState(() => openPeriod ?? running[1] ?? running[0]);
  useEffect(() => { if (openPeriod) setPeriod(openPeriod); }, [openPeriod]);
  const months = running.includes(period) ? running : [...running, period];
  const [month, setMonth] = useState<IsdMonth | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [also, setAlso] = useState<ReadonlySet<string>>(new Set());
  const ticket = useRef(0);

  const load = useCallback(async () => {
    const mine = ++ticket.current;
    try {
      const res = await isdApi.month(clientId, gstin, period);
      const got = res.success ? objectWithLists<IsdMonth>(res.data, "recipients", "lines", "not_shared", "to_issue", "documents", "to_pass") : null;
      if (mine !== ticket.current) return;
      if (!got) throw new Error(res.error ?? NOT_READ);
      setMonth(got);
      setAlso(new Set());
    } catch (e) {
      if (mine === ticket.current) setProblem(failureSentence(e, NOT_READ, "read"));
    }
  }, [clientId, gstin, period]);
  useEffect(() => { setMonth(null); setProblem(null); setSaid(null); void load(); }, [load]);

  const onDone = useCallback(async (words: string) => { setProblem(null); setSaid(words); await load(); }, [load]);
  const onProblem = useCallback<Dispatch<SetStateAction<string | null>>>((words) => { setSaid(null); setProblem(words); }, []);
  const onAlso = useCallback((id: string, on: boolean) => setAlso((was) => { const next = new Set(was); if (on) next.add(id); else next.delete(id); return next; }), []);

  const part: Gstr6Part | null = month && { clientId, month, months, mayWrite, also, onAlso, onDone, onProblem };
  return (
    <section aria-label={`GSTR-6 of ${gstin}`} className="space-y-4 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-ps-ink">GSTR-6: share the credit out</h3>
          <p className="mt-1 font-mono text-xs text-ps-body">{gstin}</p>
          <p className="mt-1 max-w-prose text-xs text-ps-label">
            Say who used each service billed to this registration, issue the documents, then key the return on the GST portal and record it here.
          </p>
        </div>
        <Field label="Month" size="sm" className="w-44">
          <Select size="sm" value={period} onChange={(e) => setPeriod(e.target.value)}>{months.map((p) => <option key={p} value={p}>{gstPeriodLabel(p)}</option>)}</Select>
        </Field>
      </div>
      {month?.filed && <Callout tone="note">The GSTR-6 of {month.month} is recorded as filed on {formatDate(month.filed.filed_on)}{month.filed.arn ? `, ARN ${month.filed.arn}` : ""}.</Callout>}
      {said && <Callout tone="note">{said}</Callout>}
      {problem && <Callout tone="problem">{problem} {!month && <Button variant="link" size="sm" onClick={() => { setProblem(null); void load(); }}>Try again</Button>}</Callout>}
      <OldBooksNote note={month?.old_books_note} />
      {!month && !problem && <LoadingRegion label="Reading the distributor's month"><SkeletonText lines={5} /></LoadingRegion>}
      {part && (
        <>
          <Gstr6Recipients {...part} />
          <Gstr6Services {...part} />
          <Gstr6HandOver {...part} />
          <Gstr6Issue {...part} />
          <Gstr6Return {...part} mayFile={can("gst", "approve")} />
        </>
      )}
    </section>
  );
}

"use client";

/**
 * A client that must deduct GST from its suppliers, one month at a time: the bills to look at, what was deducted, and FORM GSTR-7 (POST-B-102).
 *
 * Every figure, reason and refusal is the server's (`services/gst_tds_service.py`). Nothing on this panel files anything: the CA keys the return on the GST portal and records it here.
 */
import { useCallback, useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { Gstr7Bills } from "@/components/gst/Gstr7Bills";
import { Gstr7Deducted } from "@/components/gst/Gstr7Deducted";
import { Gstr7Return } from "@/components/gst/Gstr7Return";
import { failureSentence } from "@/lib/api/failureSentence";
import { gstTdsApi, type DeductsOn, type Gstr7Month } from "@/lib/api/gstTds";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { monthsToOpen } from "@/lib/gst/isdMonth";
import { gstPeriodLabel } from "@/lib/gst/period";

const NOT_READ = "The month could not be read.";
const NOT_SAVED = "What it deducts from was not saved.";

/** What every part of the panel is handed: the month, what the person may do, and how to say what happened and read the month again. */
export interface Gstr7Part {
  clientId: string; month: Gstr7Month; mayWrite: boolean;
  /** Something changed: say it, and read the month again. `problem` is what did not go through beside it. */
  onDone: (words: string, problem?: string) => Promise<void>;
  onProblem: Dispatch<SetStateAction<string | null>>;
}

export default function Gstr7Panel({ clientId, gstin, isPrimary, openPeriod }: { clientId: string; gstin: string; isPrimary: boolean; openPeriod?: string | null }) {
  const { can } = usePermissions();
  const mayWrite = can("gst", "compute");
  const running = monthsToOpen(todayIstISO());
  // The month a return is due for is the one that has just ended. A ledger entry opens its own.
  const [period, setPeriod] = useState(() => openPeriod ?? running[1] ?? running[0]);
  useEffect(() => { if (openPeriod) setPeriod(openPeriod); }, [openPeriod]);
  const months = running.includes(period) ? running : [...running, period];
  const [month, setMonth] = useState<Gstr7Month | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [choosing, setChoosing] = useState(false);
  const ticket = useRef(0);

  const load = useCallback(async () => {
    const mine = ++ticket.current;
    try {
      const res = await gstTdsApi.month(clientId, gstin, period);
      const got = res.success ? objectWithLists<Gstr7Month>(res.data, "choices", "reasons", "bills", "no_code", "not_due", "deductions", "correctable", "not_filed_before") : null;
      if (mine !== ticket.current) return;
      if (!got) throw new Error(res.error ?? NOT_READ);
      setMonth(got);
    } catch (e) {
      if (mine === ticket.current) setProblem(failureSentence(e, NOT_READ, "read"));
    }
  }, [clientId, gstin, period]);
  useEffect(() => { setMonth(null); setProblem(null); setSaid(null); void load(); }, [load]);

  const onDone = useCallback(async (words: string, left?: string) => { setProblem(null); setSaid(words || null); await load(); if (left) setProblem(left); }, [load]);
  const onProblem = useCallback<Dispatch<SetStateAction<string | null>>>((words) => { setSaid(null); setProblem(words); }, []);

  const part: Gstr7Part | null = month && { clientId, month, mayWrite, onDone, onProblem };
  const from = (month?.choices ?? []).find((c) => c.value === month?.deducts_on);
  return (
    <section aria-label={`GSTR-7 of ${gstin}`} className="space-y-4 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-ps-ink">GSTR-7: GST deducted from suppliers</h3>
          <p className="mt-1 font-mono text-xs text-ps-body">{gstin}</p>
          <p className="mt-1 max-w-prose text-xs text-ps-label">Say for each bill whether tax is due, deduct it, then key the return on the GST portal and record it here.</p>
        </div>
        <Field label="Month" size="sm" className="w-44">
          <Select size="sm" value={period} onChange={(e) => setPeriod(e.target.value)}>{months.map((p) => <option key={p} value={p}>{gstPeriodLabel(p)}</option>)}</Select>
        </Field>
      </div>
      {month?.filed && <Callout tone="note">The GSTR-7 of {month.month} is recorded as filed on {formatDate(month.filed.filed_on)}{month.filed.arn ? `, ARN ${month.filed.arn}` : ""}.</Callout>}
      {said && <Callout tone="note">{said}</Callout>}
      {problem && <Callout tone="problem">{problem} {!month && <Button variant="link" size="sm" onClick={() => { setProblem(null); void load(); }}>Try again</Button>}</Callout>}
      {!month && !problem && <LoadingRegion label="Reading the month"><SkeletonText lines={5} /></LoadingRegion>}
      {part && (part.month.deducts_on === null || choosing) && <WhatItDeductsFrom part={part} onClose={choosing ? () => setChoosing(false) : null} />}
      {part && from && !choosing && (
        <>
          <p className="max-w-prose text-xs text-ps-body">
            {from.label}. {mayWrite && !isPrimary && <Button variant="plain" size="none" className="text-xs text-link hover:underline" onClick={() => setChoosing(true)}>Change</Button>}
          </p>
          <Gstr7Bills {...part} />
          <Gstr7Deducted {...part} />
          <Gstr7Return {...part} mayFile={can("gst", "approve")} />
        </>
      )}
    </section>
  );
}

/** Which of the two a deductor is, asked before anything else because it decides which bills are in question. */
function WhatItDeductsFrom({ part, onClose }: { part: Gstr7Part; onClose: (() => void) | null }) {
  const { clientId, month, mayWrite, onDone, onProblem } = part;
  const [chosen, setChosen] = useState<DeductsOn | null>(month.deducts_on);
  const { flight } = useSingleFlight();

  async function save() {
    if (!chosen) return;
    onProblem(null);
    try {
      const res = await gstTdsApi.deductsOn({ client_id: clientId, gstin: month.gstin, deducts_on: chosen });
      if (!res.success) { onProblem(res.error ?? NOT_SAVED); return; }
      onClose?.();
      await onDone("Saved. The bills it reaches are below.");
    } catch (e) { onProblem(failureSentence(e, NOT_SAVED, "write")); }
  }

  if (!mayWrite) return <p className="text-xs text-ps-label">Nobody has said yet what this registration deducts from.</p>;
  return (
    <fieldset className="space-y-2 rounded-lg border border-ps-border bg-ps-bg p-3 text-xs">
      <legend className="float-left mb-1 w-full font-medium text-ps-ink">What does this registration deduct from?</legend>
      {month.choices.map((c) => (
        <label key={c.value} className="clear-both flex items-start gap-2 text-ps-body">
          <input type="radio" name={`deducts-on-${month.gstin}`} className="mt-0.5" checked={chosen === c.value} onChange={() => setChosen(c.value)} /> <span className="max-w-prose">{c.label}</span>
        </label>
      ))}
      <div className="flex gap-2">
        <Button size="sm" flight={flight} disabled={!chosen} onClick={save}>Save</Button>
        {onClose && <Button size="sm" variant="outline" onClick={onClose}>Cancel</Button>}
      </div>
    </fieldset>
  );
}

"use client";

/**
 * GRATUITY OWED AT THE YEAR END (POST-B-163). Three answers and no fourth: payroll's own figure, an actuary's, or none and why. The entry it asks for is prepared
 * among this year end's adjustments and posted there by a person; until then the year is not finalised. Every figure and every sentence about the law is the server's.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { yearEndApi, type GratuityBasis, type GratuityPosition, type GratuityWorking } from "@/lib/api/yearEnd";
import { objectOrNull, objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { Button } from "@/components/ui/button";
import { Callout, GapList } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

const HOW: Record<GratuityBasis, string> = {
  formula: "Payroll's own figure",
  actuary: "An actuary's figure",
  not_provided: "None, and why",
};

export function GratuityProvision({ engagementId, onRecorded }: { engagementId: string; onRecorded?: () => void }) {
  const { can } = usePermissions();
  const mayRecord = can("year_end", "write");
  const maySeePay = can("payroll", "read");
  const [at, setAt] = useState<GratuityPosition | null>(null);
  const [working, setWorking] = useState<GratuityWorking | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [basis, setBasis] = useState<GratuityBasis | "">("");   // asked, never started on one of the three
  const [figure, setFigure] = useState("");
  const [fund, setFund] = useState("");
  const [by, setBy] = useState("");
  const [on, setOn] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();
  const dates = useDateProblems();
  const asked = useRef(0);

  const load = useCallback(async () => {
    const mine = ++asked.current;
    try {
      const res = await yearEndApi.gratuity.get(engagementId);
      if (asked.current !== mine) return;
      const read = objectOrNull<GratuityPosition>(res.data);
      if (!res.success || !read) { setProblem(res.error ?? "Where gratuity stands for this year could not be read."); return; }
      setAt(read);
      setProblem(null);
    } catch (e) {
      if (asked.current === mine) setProblem(e instanceof Error ? e.message : "Where gratuity stands for this year could not be read.");
    }
  }, [engagementId]);
  useEffect(() => { void load(); }, [load]);

  async function workItOut() {
    setBusy(true);
    setProblem(null);
    try {
      const res = await yearEndApi.gratuity.working(engagementId);
      const read = objectWithLists<GratuityWorking>(res.data, "rows", "gaps");
      if (!res.success || !read) { setProblem(res.error ?? "Payroll's figure could not be worked out."); return; }
      setWorking(read);
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "Payroll's figure could not be worked out.");
    } finally {
      setBusy(false);
    }
  }

  async function record() {
    if (basis === "") { setProblem("Choose what this year's accounts carry for gratuity."); return; }
    const obligation = basis === "actuary" ? paiseFromRupeeInput(figure) : null;
    if (basis === "actuary" && obligation === null) { setProblem("Type the actuary's figure as an amount in rupees."); return; }
    const held = basis === "not_provided" || !fund.trim() ? 0 : paiseFromRupeeInput(fund);
    if (held === null) { setProblem("What the gratuity fund holds is not an amount."); return; }
    if (basis === "actuary" && dates.first) { dates.refuseWith(setProblem); return; }
    setBusy(true);
    setProblem(null);
    try {
      const res = await yearEndApi.gratuity.record(engagementId, {
        basis, obligation_paise: obligation, fund_paise: held, valued_by: basis === "actuary" ? by.trim() || null : null,
        valued_on: basis === "actuary" ? on || null : null, reason: basis === "not_provided" ? reason.trim() || null : null,
      });
      if (!res.success) { setProblem(res.error ?? "That was not recorded."); return; }
      setOpen(false);
      setWorking(null);
      await load();
      onRecorded?.();
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "That was not recorded.");
    } finally {
      setBusy(false);
    }
  }

  if (!at && !problem) return <LoadingRegion label="Loading where gratuity stands"><SkeletonText lines={2} /></LoadingRegion>;
  if (at?.state === "nobody") return null;
  const answer = at?.answer ?? null;
  const asks = at?.state === "open" || at?.state === "prepared";
  const notes = at?.notes;
  return (
    <section aria-label="Gratuity owed to the staff" className="bg-white rounded-xl border border-ps-border p-4 shadow-sm space-y-3">
      <div className="flex items-start justify-between gap-3 max-sm:flex-col">
        <h2 className="text-xs font-semibold text-ps-ink">Gratuity owed to the staff</h2>
        {mayRecord && at && !open ? (
          <Button type="button" size="sm" variant={at.state === "open" ? "default" : "outline"} onClick={() => { setOpen(true); setBasis(""); }}>
            {answer ? "Record it again" : "Answer it"}
          </Button>
        ) : null}
      </div>
      {at?.said ? <Callout tone={asks ? "problem" : "note"}>{at.said}</Callout> : null}
      {problem ? <Callout tone="problem">{problem}</Callout> : null}
      {answer && answer.basis !== "not_provided" ? (
        <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-2xs max-sm:grid-cols-1">
          <Pair label={answer.basis === "actuary" ? `Owed, as ${answer.valued_by} valued it on ${formatDate(answer.valued_on)}` : `Earned by ${answer.people} on the payroll that day`} paise={answer.obligation_paise} />
          {answer.basis === "formula" ? <Pair label="Of it, payable if they had all left that day" paise={answer.payable_now_paise} /> : null}
          {answer.fund_paise ? <Pair label="Held by the gratuity fund or insurer" paise={answer.fund_paise} /> : null}
          <Pair label="In the books when this was recorded" paise={answer.ledger_paise} />
          <Pair label="The entry it asks for" paise={answer.entry_paise} />
        </dl>
      ) : null}

      {open ? (
        <div className="rounded-xl border border-ps-border p-3 space-y-3">
          <Field label="What this year's accounts carry">
            <Select size="sm" value={basis} onChange={(e) => { setBasis(e.target.value as GratuityBasis | ""); setProblem(null); }}>
              <option value="">Choose</option>
              {(Object.keys(HOW) as GratuityBasis[]).filter((k) => k !== "formula" || maySeePay).map((k) => <option key={k} value={k}>{HOW[k]}</option>)}
            </Select>
          </Field>
          {basis === "formula" ? (
            <>
              <p className="text-2xs text-ps-label">{notes?.formula}</p>
              {working ? <WorkingTable working={working} /> : (
                <Button type="button" size="sm" variant="outline" flight={flight} disabled={busy} onClick={() => workItOut()}>{busy ? "Working it out…" : "Work it out"}</Button>
              )}
            </>
          ) : null}
          {basis === "actuary" ? (
            <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
              <Field label="Gratuity owed at the year end (₹)"><Input size="sm" inputMode="decimal" value={figure} onChange={(e) => setFigure(e.target.value)} /></Field>
              <Field label="Valued by"><Input size="sm" value={by} maxLength={200} onChange={(e) => setBy(e.target.value)} /></Field>
              <div>
                <label htmlFor="gratuity-valued-on" className="block text-xs text-ps-label mb-1">Date of the valuation</label>
                <DateInput className="py-1.5 w-auto" id="gratuity-valued-on" aria-label="Date of the valuation" value={on} onChange={setOn} disabled={busy} notAfter={todayIstISO()}
                  onStateChange={dates.watch("gratuity-valued-on", "Date of the valuation", { afterMax: true })} />
              </div>
            </div>
          ) : null}
          {basis === "" ? null : basis !== "not_provided" ? (
            <Field label="Held by a gratuity fund or insurer towards it (₹), if any"><Input size="sm" inputMode="decimal" value={fund} onChange={(e) => setFund(e.target.value)} /></Field>
          ) : (
            <Field label="Why none is provided"><Input size="sm" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></Field>
          )}
          {basis !== "" && basis !== "actuary" && notes?.company ? <p className="text-2xs text-ps-label">{notes.company}</p> : null}
          <div className="flex justify-end gap-2">
            <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => { setOpen(false); setProblem(null); }}>Cancel</Button>
            <Button type="button" size="sm" flight={flight} disabled={busy || basis === "" || (basis === "formula" && !working)} onClick={() => record()}>
              {busy ? "Working…" : basis === "not_provided" ? "Record that none is provided" : "Record it and prepare the entry"}
            </Button>
          </div>
        </div>
      ) : null}

      {notes && answer?.basis !== "not_provided" ? (
        <ul className="list-disc space-y-1 pl-4 text-2xs text-ps-label">
          <li>{notes.tax}</li>
          <li>{notes.short_term}</li>
        </ul>
      ) : null}
      {at?.ledger_gap ? <p className="text-2xs text-state-attention">{at.ledger_gap}</p> : null}
    </section>
  );
}

function Pair({ label, paise }: { label: string; paise: number | null }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-ps-label">{label}</dt>
      <dd className="font-mono text-ps-ink">{paise === null ? "—" : formatPaise(paise)}</dd>
    </div>
  );
}

function WorkingTable({ working }: { working: GratuityWorking }) {
  const list = useList(working.rows, {
    employee: (r) => r.name,
    years: (r) => Number(r.years),
    wages: (r) => r.wages_paise,
    earned: (r) => r.earned_paise,
    payable: (r) => r.payable_now_paise,
  });
  return (
    <div className="space-y-2">
      <ListSearch list={list} label="Search the employees with gratuity earned" of="this page's client" />
      <div className="overflow-x-auto">
        <table className="w-full text-2xs">
          <thead>
            <tr className="bg-ps-bg text-left text-ps-label">
              <SortTh list={list} by="employee" className="px-2 py-1.5 font-medium">Employee</SortTh>
              <SortTh list={list} by="years" className="px-2 py-1.5 font-medium text-right">Years completed</SortTh>
              <SortTh list={list} by="wages" className="px-2 py-1.5 font-medium text-right">Month&apos;s wages</SortTh>
              <SortTh list={list} by="earned" className="px-2 py-1.5 font-medium text-right">Earned so far</SortTh>
              <SortTh list={list} by="payable" className="px-2 py-1.5 font-medium text-right">Payable if they left that day</SortTh>
            </tr>
          </thead>
          <tbody>
            {list.rows.map((r) => (
              <tr key={r.employee_id} className="border-t border-ps-border">
                <td className="px-2 py-1.5 text-ps-ink">{r.name}</td>
                <td className="px-2 py-1.5 text-right">{r.years}</td>
                <td className="px-2 py-1.5 text-right font-mono">{formatPaise(r.wages_paise)}</td>
                <td className="px-2 py-1.5 text-right font-mono">{formatPaise(r.earned_paise)}</td>
                <td className="px-2 py-1.5 text-right font-mono">{formatPaise(r.payable_now_paise)}</td>
              </tr>
            ))}
            <tr className="border-t border-ps-border font-semibold">
              <td className="px-2 py-1.5" colSpan={3}>Total</td>
              <td className="px-2 py-1.5 text-right font-mono">{formatPaise(working.earned_paise)}</td>
              <td className="px-2 py-1.5 text-right font-mono">{formatPaise(working.payable_now_paise)}</td>
            </tr>

            <NoMatchRow list={list} span={5} />
          </tbody>
        </table>
      </div>
      {working.changed ? <Callout tone="attention">{working.changed}</Callout> : null}
      {working.gaps.length ? <GapList gaps={working.gaps} /> : null}
    </div>
  );
}

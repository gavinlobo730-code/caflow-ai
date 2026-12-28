"use client";

/**
 * A CONTRIBUTION RECORDED FROM A SALARY MONTH UNTIL IT IS STOPPED: a rate or a fixed amount a month, one record after another. The voluntary provident fund
 * (POST-A-806) and the employer's NPS contribution (POST-B-155) are both this. The doors and every sentence come from whoever uses it; nothing is worked out here.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { ContributionInput, ContributionRow } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useDirtyFields, useReportDirty } from "@/lib/forms/useDirtyFields";
import { formatPaise } from "@/lib/money/format";
import { bpsFromPercentInput, paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { monthLabel } from "@/lib/purchases/rentMonths";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";

const FIELD = "border border-ps-border rounded-lg px-2 py-1.5 text-xs outline-none focus:border-brand w-full mt-1";
const LABEL = "text-2xs text-ps-label block";

type Answer = { success: boolean; error?: string | null };
export type ContributionList = { rows: ContributionRow[]; from_month?: string; notes: { what: string } & Record<string, string> };

/** The four doors of one kind of contribution, and what it is called. `rateOn` completes "A rate on …"; `after` are the notes listed under the records. */
export interface ContributionKind {
  read: (clientId: string, employeeId: string) => Promise<Answer & { data?: ContributionList | null }>;
  record: (body: ContributionInput) => Promise<Answer>;
  stop: (clientId: string, id: string, lastMonth: string) => Promise<Answer>;
  remove: (clientId: string, id: string) => Promise<Answer>;
  rateOn: string;
  plural: string;
  emptyTitle: string;
  emptyDescription: string;
  after: readonly string[];
}

export function ContributionRecords({ kind: of, employeeId, clientId, onDirtyChange }: {
  kind: ContributionKind; employeeId: string; clientId: string; onDirtyChange: (dirty: boolean) => void;
}) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const [data, setData] = useState<ContributionList | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [kind, setKind] = useState<"rate" | "amount">("rate");
  const [value, setValue] = useState("");
  const [from, setFrom] = useState("");
  const [note, setNote] = useState("");
  const [stopping, setStopping] = useState<{ id: string; on: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();
  const { dirty, markSaved } = useDirtyFields({ value, from, note });
  useReportDirty(onDirtyChange, dirty);
  const asked = useRef(0);

  const load = useCallback(async () => {
    const mine = ++asked.current;
    setLoading(true);
    try {
      const res = await of.read(clientId, employeeId);
      if (asked.current !== mine) return;
      if (!res.success || !res.data) { setErr(res.error ?? `Couldn't read the ${of.plural}.`); return; }
      setData(objectWithLists<ContributionList>(res.data, "rows"));
    } catch (e) {
      if (asked.current === mine) setErr(e instanceof Error ? e.message : `Couldn't read the ${of.plural}.`);
    } finally {
      if (asked.current === mine) setLoading(false);
    }
  }, [of, clientId, employeeId]);
  useEffect(() => { void load(); }, [load]);

  async function write(send: () => Promise<Answer>, done: () => void) {
    setBusy(true);
    setErr(null);
    try {
      const res = await send();
      if (!res.success) { setErr(res.error ?? "That did not save."); return; }
      done();
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "That did not save.");
    } finally {
      setBusy(false);
    }
  }

  async function record() {
    const bps = kind === "rate" ? bpsFromPercentInput(value) : null;
    const paise = kind === "amount" ? paiseFromRupeeInput(value) : null;
    if (!from) { setErr("Choose the first salary month it applies to."); return; }
    if (kind === "rate" ? bps === null : paise === null) { setErr(kind === "rate" ? "The rate is not a percentage." : "The amount is not an amount."); return; }
    await write(() => of.record({
      client_id: clientId, employee_id: employeeId, first_month: from, rate_bps: bps, amount_paise: paise, note: note.trim() || null,
    }), () => { setValue(""); setFrom(""); setNote(""); markSaved(); });
  }

  async function remove(r: ContributionRow) {
    const sure = await confirmDialog({ title: "Remove this contribution?", message: "Use this only for one recorded by mistake. To end one, stop it instead.", confirmLabel: "Remove" });
    if (sure) await write(() => of.remove(clientId, r.id), () => setStopping(null));
  }

  const rows = data?.rows ?? [];
  const notes = data?.notes;
  return (
    <div className="space-y-4">
      {notes ? <p className="text-2xs text-ps-label">{notes.what}</p> : null}
      {err ? <Callout tone="problem">{err}</Callout> : null}

      {mayWrite && data ? (
        <div className="rounded-xl border border-ps-border p-3">
          <p className="text-2xs font-semibold text-ps-ink">Record a contribution</p>
          <div className="grid grid-cols-2 gap-3 mt-3 max-sm:grid-cols-1">
            <label className={LABEL}>How it is set
              <select value={kind} onChange={(e) => { setKind(e.target.value === "amount" ? "amount" : "rate"); setValue(""); }} className={FIELD}>
                <option value="rate">A rate on {of.rateOn}</option>
                <option value="amount">A fixed amount a month</option>
              </select>
            </label>
            <label className={LABEL}>{kind === "rate" ? "Rate %" : "Amount a month (₹)"}
              <input type="text" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} className={FIELD} />
            </label>
            <label className={LABEL}>First salary month
              <input type="month" value={from} min={data.from_month} onChange={(e) => setFrom(e.target.value)} className={FIELD} />
            </label>
            <label className={LABEL}>Note (optional)
              <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} className={FIELD} />
            </label>
          </div>
          <div className="mt-3 flex justify-end">
            <Button variant="plain" size="none" flight={flight} onClick={() => record()} disabled={busy || !value.trim() || !from}
              className="px-3 py-1.5 text-xs rounded-lg bg-brand-dark text-white disabled:opacity-40">{busy ? "Saving…" : "Record"}</Button>
          </div>
        </div>
      ) : null}

      {loading && !data ? <LoadingRegion label={`Loading the ${of.plural}`}><SkeletonText lines={2} /></LoadingRegion>
        : data && rows.length === 0 ? <EmptyState className="py-4" title={of.emptyTitle} description={of.emptyDescription} />
          : rows.map((r) => (
            <div key={r.id} className="rounded-xl border border-ps-border p-3 text-xs text-ps-body">
              <p className="font-medium text-ps-ink">{r.rate_bps != null ? `${r.rate_bps / 100}% of ${of.rateOn}` : `${formatPaise(r.amount_paise ?? 0)} a month`}</p>
              <p className="text-2xs text-ps-label mt-0.5">
                From {monthLabel(r.first_month)}{r.last_month ? `, last in ${monthLabel(r.last_month)}` : ", until it is stopped"}
                {r.note ? `. ${r.note}` : ""}
              </p>
              {mayWrite && stopping?.id !== r.id ? (
                <div className="mt-2 flex gap-3 text-2xs">
                  {!r.last_month ? <button type="button" disabled={busy} onClick={() => setStopping({ id: r.id, on: "" })} className="text-link hover:underline">Stop it…</button> : null}
                  <Button variant="plain" size="none" flight={flight} onClick={() => remove(r)} disabled={busy} className="text-state-problem hover:underline">Remove</Button>
                </div>
              ) : null}
              {mayWrite && stopping?.id === r.id ? (
                <div className="mt-2 flex items-end gap-2">
                  <label className={LABEL}>Last salary month it applies to
                    <input type="month" value={stopping.on} min={r.first_month.slice(0, 7)} onChange={(e) => setStopping({ id: r.id, on: e.target.value })} className={FIELD} />
                  </label>
                  <Button variant="plain" size="none" flight={flight} disabled={busy || !stopping.on}
                    onClick={() => write(() => of.stop(clientId, r.id, stopping.on), () => setStopping(null))}
                    className="px-2.5 py-1.5 text-2xs rounded-lg bg-brand-dark text-white disabled:opacity-40">Stop it</Button>
                  <button type="button" onClick={() => setStopping(null)} className="px-2 py-1.5 text-2xs text-ps-body hover:underline">Keep it</button>
                </div>
              ) : null}
            </div>
          ))}

      {notes ? <ul className="list-disc space-y-1 pl-4 text-2xs text-ps-label">{of.after.map((k) => <li key={k}>{notes[k]}</li>)}</ul> : null}
    </div>
  );
}

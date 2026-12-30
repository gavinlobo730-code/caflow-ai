"use client";

/**
 * WHAT CHOOSING A REGIME ACTUALLY REQUIRES, AND THE CLIENT'S OWN RECORD OF IT (POST-B-130).
 *
 * The new regime is the default, and opting out is not one rule with two variations. A client with income from business or profession makes the
 * option once: it carries into later years, may be withdrawn once, and after that the old regime is closed. A client without such income
 * chooses in each year's return. Neither failure is visible in the return, which computes cleanly either way.
 *
 * So the earlier years decide this year's answer, and they are RECORDED here once per client instead of being asked every time. Nothing
 * recorded is "not known", which the server never reads as "the option is open". An employee's intimation to an employer is a different thing
 * and never writes here.
 *
 * This panel computes NOTHING. The route, the form, the date, whether the option is still open, the years offered and every sentence are the
 * server's (`domain/income_tax/regime_election.py`).
 */
import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { api, type RegimeElectionAnswer, type RegimeElectionRecord } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import type { Answer } from "@/lib/api/contract";
const EMPTY = { year: "", action: "", filed: "", ack: "" };

export default function RegimeElectionPanel({
  clientId,
  financialYear,
  wantsOldRegime,
  hasBusinessIncome,
  isAudit,
}: {
  clientId: string;
  financialYear: string;
  wantsOldRegime: boolean;
  hasBusinessIncome: boolean;
  isAudit?: boolean;
}) {
  const [data, setData] = useState<RegimeElectionAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!financialYear || !clientId) return;
    try {
      const res = await api.incomeTax.regimeElection({
        client_id: clientId,
        wants_old_regime: wantsOldRegime,
        has_business_income: hasBusinessIncome,
        financial_year: financialYear,
        is_audit: isAudit,
      });
      if (res?.success && res.data) { setData(objectWithLists<RegimeElectionAnswer>(res.data, "reasons")); setError(null); }
      else { setData(null); setError(res?.error ?? "What this regime requires could not be read."); }
    } catch (e) {
      setData(null);
      setError(failureSentence(e, "What this regime requires could not be read."));
    }
  }, [clientId, financialYear, wantsOldRegime, hasBusinessIncome, isAudit]);

  useEffect(() => { load(); }, [load]);

  if (error) {
    return <p className="text-2xs text-state-problem bg-state-problem-surface border border-state-problem-border rounded-lg p-2.5">{error}</p>;
  }
  if (!data) return null;

  const tone = !data.election_is_available
    ? "bg-state-problem-surface border-state-problem-border text-ps-ink"
    : data.history_unknown || data.form_10iea_required
      ? "bg-state-attention-surface border-state-attention-border text-ps-ink"
      : "bg-ps-bg border-ps-border text-ps-label";

  return (
    <div className={`rounded-lg border p-2.5 space-y-1.5 ${tone}`} data-testid="regime-election">
      <p className="text-2xs font-semibold">{data.headline}{data.due_date ? `, on or before ${formatDate(data.due_date)}` : ""}</p>
      {data.reasons.map((r, i) => (
        <p key={i} className="text-2xs leading-snug">{r}</p>
      ))}
      {/* A choice made in each year's return leaves nothing to carry, so there is no record to keep for it. */}
      {data.route !== "in_the_return" && Array.isArray(data.recorded) && Array.isArray(data.years) && Array.isArray(data.actions) && (
        <RecordedYears clientId={clientId} record={{ recorded: data.recorded, years: data.years, actions: data.actions }} onChanged={load} />
      )}
    </div>
  );
}

function RecordedYears({ clientId, record, onChanged }: { clientId: string; record: RegimeElectionRecord; onChanged: () => Promise<void> }) {
  const mayWrite = usePermissions().can("income_tax", "write");
  const [adding, setAdding] = useState(false);
  const [form, setFormNow] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const dates = useDateProblems();
  /** What the last attempt was refused for is no longer about what is in the boxes. */
  const setForm = (next: typeof EMPTY | ((f: typeof EMPTY) => typeof EMPTY)) => { setProblem(null); setFormNow(next); };
  const formUsed = form.action !== "none_before" && record.years.find((y) => y.financial_year === form.year)?.form_10iea === true;

  const write = async (send: () => Promise<{ success: boolean; error: string | null }>) => {
    setBusy(true); setProblem(null);
    try {
      const res = await send();
      if (!res.success) throw new Error(res.error ?? "It was not recorded.");
      setAdding(false); setForm(EMPTY);
      await onChanged();
    } catch (e) {
      setProblem(failureSentence(e, "It was not recorded."));
    } finally {
      setBusy(false);
    }
  };

  const save = () => {
    if (!form.year || !form.action) { setProblem("Choose the year and what happened in it."); return undefined; }
    if (formUsed && dates.first) { dates.refuseWith(setProblem); return undefined; }
    return write(() => api.incomeTax.recordRegimeElection({
      client_id: clientId, financial_year: form.year, action: form.action as Answer<"PUT /api/income-tax/regime-election", "action">,
      form_10iea_filed_on: formUsed && form.filed ? form.filed : null, form_10iea_acknowledgement: formUsed && form.ack.trim() ? form.ack.trim() : null,
    }));
  };

  return (
    <div className="pt-1.5 mt-1 border-t border-ps-border space-y-1.5 text-ps-ink">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-2xs font-semibold">Recorded for this client</p>
        {mayWrite && (
          <button type="button" onClick={() => { setAdding((a) => !a); setProblem(null); setForm(EMPTY); }} disabled={busy}
            className="text-2xs px-2 py-0.5 rounded border border-ps-border bg-white text-ps-body disabled:opacity-50">
            {adding ? "Cancel" : "Record a year"}
          </button>
        )}
      </div>
      {record.recorded.length === 0
        ? <p className="text-2xs text-ps-label">Nothing yet. If the client never opted out, record that too.</p>
        : (
          <ul className="space-y-1">
            {record.recorded.map((r) => (
              <li key={r.id} className="flex flex-wrap items-baseline gap-x-2 text-2xs">
                <span className="tabular-nums">FY {r.financial_year}</span>
                <span>{r.words}</span>
                {r.form_10iea_filed_on && (
                  <span className="text-ps-label">Form 10-IEA of {formatDate(r.form_10iea_filed_on)}{r.form_10iea_acknowledgement ? `, ${r.form_10iea_acknowledgement}` : ""}</span>
                )}
                {mayWrite && (
                  <Button variant="plain" size="none" type="button" disabled={busy} aria-label={`Take FY ${r.financial_year} off the record`}
                    onClick={() => write(() => api.incomeTax.removeRegimeElection(clientId, r.financial_year))}
                    className="text-2xs underline text-ps-label disabled:opacity-50">
                    Take off
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      {adding && (
        <div className="rounded border border-ps-border bg-white p-2 space-y-2">
          <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
            <label className="text-2xs text-ps-label">Financial year
              <Select value={form.year} onChange={(e) => setForm((f) => ({ ...f, year: e.target.value }))} size="sm" className="mt-0.5 pl-2 py-1">
                <option value="">Select…</option>
                {record.years.map((y) => <option key={y.financial_year} value={y.financial_year}>{y.financial_year}</option>)}
              </Select>
            </label>
            <label className="text-2xs text-ps-label">What happened
              <Select value={form.action} onChange={(e) => setForm((f) => ({ ...f, action: e.target.value }))} size="sm" className="mt-0.5 pl-2 py-1">
                <option value="">Select…</option>
                {record.actions.map((a) => <option key={a.code} value={a.code}>{a.label}</option>)}
              </Select>
            </label>
            {formUsed && form.action !== "" && (
              <>
                <label className="text-2xs text-ps-label">Form 10-IEA filed on
                  <DateInput size="sm" className="mt-0.5 px-2 py-1" value={form.filed} onChange={(v) => setForm((f) => ({ ...f, filed: v }))}
                    onStateChange={dates.watch("filed", "Form 10-IEA filed on")} />
                </label>
                <label className="text-2xs text-ps-label">Acknowledgement number
                  <Input value={form.ack} maxLength={60} onChange={(e) => setForm((f) => ({ ...f, ack: e.target.value }))} size="sm" className="mt-0.5 px-2 py-1" />
                </label>
              </>
            )}
          </div>
          <div className="flex justify-end">
            <Button variant="plain" size="none" type="button" onClick={save} disabled={busy}
              className="px-2.5 py-1 rounded bg-brand-dark text-white text-2xs font-medium disabled:opacity-40">
              {busy ? "Recording…" : "Record"}
            </Button>
          </div>
        </div>
      )}
      {problem && <p role="alert" className="text-2xs text-state-problem">{problem}</p>}
    </div>
  );
}

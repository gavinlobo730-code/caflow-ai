"use client";

/**
 * The foot of a company's profit and loss statement: earnings per equity share, basic and diluted, with what each was divided from
 * (Companies Act 2013, Schedule III, Division I, Part II; Accounting Standard 20). The number of shares is a fact the CA records here;
 * without it the statement says so and shows no figure. Every figure, note and refusal is the server's.
 */

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatPaise } from "@/lib/services/formatting";
import { factsFrom, formOf, type EarningsPerShareBlock, type EquitySharesForm, type EquitySharesView, type PotentialShares } from "@/lib/accounting/earningsPerShare";

const FIELD = "w-full px-3 py-1.5 text-sm border border-ps-border rounded-md bg-white focus:outline-none focus:ring-2 focus:ring-brand";
const perShare = (paise: number | null) => (paise === null ? "Not worked out" : paise < 0 ? `(${formatPaise(-paise)})` : formatPaise(paise));

function Box({ id, label, value, onChange, hint }: { id: string; label: string; value: string; onChange: (v: string) => void; hint?: string }) {
  return (
    <div>
      <label htmlFor={id} className="block text-xs text-ps-label mb-1">{label}</label>
      <input id={id} value={value} onChange={(e) => onChange(e.target.value)} inputMode="decimal" className={FIELD}
        aria-describedby={hint ? `${id}-hint` : undefined} />
      {hint && <p id={`${id}-hint`} className="mt-1 text-2xs text-ps-hint">{hint}</p>}
    </div>
  );
}

function SharesForm({ clientId, fy, onDone, onCancel }: { clientId: string; fy: string; onDone: () => void; onCancel: () => void }) {
  const [view, setView] = useState<EquitySharesView | null>(null);
  const [form, setForm] = useState<EquitySharesForm | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let gone = false;
    api.accounting.equityShares(clientId, fy)
      .then((res) => {
        if (gone) return;
        if (!res.success || !res.data) throw new Error(res.error ?? "The company's shares could not be read.");
        setView(res.data);
        setForm(formOf(res.data.facts));
      })
      .catch((e: unknown) => { if (!gone) setProblem(failureSentence(e, "The company's shares could not be read, so nothing can be recorded yet.")); });
    return () => { gone = true; };
  }, [clientId, fy]);
  const put = (change: Partial<EquitySharesForm>) => setForm((f) => (f ? { ...f, ...change } : f));

  const send = async (facts: Parameters<typeof api.accounting.recordEquityShares>[0]["facts"]) => {
    setBusy(true);
    setProblem(null);
    try {
      const res = await api.accounting.recordEquityShares({ client_id: clientId, fy, facts });
      if (!res.success) throw new Error(res.error ?? "The shares were not recorded.");
      onDone();
    } catch (e) {
      setProblem(failureSentence(e, "The shares were not recorded."));
    } finally {
      setBusy(false);
    }
  };
  const save = async () => {
    if (!form) return;
    const read = factsFrom(form);
    if (!read.ok) { setProblem(read.error); return; }
    await send(read.facts);
  };

  return (
    <div className="mt-3 border-t border-ps-border pt-3 space-y-3">
      {!form && !problem && <LoadingRegion label="Loading what is recorded"><SkeletonText lines={3} /></LoadingRegion>}
      {form && (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Box id="eps-shares" label="Weighted average number of equity shares" value={form.shares} onChange={(shares) => put({ shares })}
              hint="Shares issued or bought back in the year count for the days they were outstanding." />
            <Box id="eps-nominal" label="Nominal value of one share (₹)" value={form.nominal} onChange={(nominal) => put({ nominal })} />
            <Box id="eps-preference" label="Preference dividend for the year, with any tax on it (₹)" value={form.preference}
              onChange={(preference) => put({ preference })} hint="0 where there is none." />
            <div>
              <label htmlFor="eps-potential" className="block text-xs text-ps-label mb-1">Convertible debentures, preference shares, options or warrants</label>
              <select id="eps-potential" value={form.potential} onChange={(e) => put({ potential: e.target.value as PotentialShares })} className={FIELD}>
                <option value="">Not stated</option>
                <option value="no">None</option>
                <option value="yes">Yes, there are some</option>
              </select>
            </div>
            {form.potential === "yes" && (
              <>
                <Box id="eps-potential-shares" label="Equity shares they would add (weighted average)" value={form.potentialShares}
                  onChange={(potentialShares) => put({ potentialShares })} hint="Only the issues that lower the figure." />
                <Box id="eps-potential-earnings" label="What conversion adds to the profit after tax (₹)" value={form.potentialEarnings}
                  onChange={(potentialEarnings) => put({ potentialEarnings })} hint="Interest or dividend saved, less the tax on it." />
              </>
            )}
            <Box id="eps-prior-shares" label="Last year's shares after this year's bonus issue or split" value={form.priorShares}
              onChange={(priorShares) => put({ priorShares })} hint="Also after a rights issue below fair value. Blank where none of these happened." />
            {form.potential === "yes" && (
              <Box id="eps-prior-potential" label="Last year's potential shares after it" value={form.priorPotential}
                onChange={(priorPotential) => put({ priorPotential })} />
            )}
            <div className="sm:col-span-2">
              <label htmlFor="eps-note" className="block text-xs text-ps-label mb-1">Note, printed under the figures</label>
              <input id="eps-note" value={form.note} maxLength={500} onChange={(e) => put({ note: e.target.value })} className={FIELD} />
            </div>
          </div>
          {view && !view.last_year && (
            <p className="text-2xs text-ps-label">Nothing is recorded for the year before, so its figure is not shown. Choose that year above to record it.</p>
          )}
        </>
      )}
      {problem && <p role="alert" className="text-xs text-state-problem">{problem}</p>}
      <div className="flex flex-wrap gap-2">
        {form && <Button size="sm" onClick={save} disabled={busy}>{busy ? "Saving…" : "Save"}</Button>}
        {view?.facts && <Button size="sm" variant="outline" onClick={() => send(null)} disabled={busy}>Remove what is recorded</Button>}
        <Button size="sm" variant="outline" onClick={onCancel} disabled={busy}>Cancel</Button>
      </div>
    </div>
  );
}

/** The rows, and for whoever may write the books the form behind them. `onSaved` left out draws a statement taken earlier, as it was taken. */
export function EarningsPerShare({ clientId, block, showPrior, onSaved }: {
  clientId?: string; block: EarningsPerShareBlock; showPrior: boolean; onSaved?: () => void;
}) {
  const mayWrite = usePermissions().can("accounting", "write");
  const [open, setOpen] = useState(false);
  const editable = !!onSaved && !!clientId && mayWrite;
  return (
    <div className="mx-4 mb-4 border border-ps-border rounded-lg px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-semibold text-ps-ink">{block.heading}</p>
        {editable && !open && (
          <button onClick={() => setOpen(true)}
            className="print:hidden rounded-lg border border-ps-border bg-white px-3 py-1.5 text-sm text-ps-body hover:bg-ps-hover transition-colors">
            {block.gap ? "Record the shares" : "Change the shares"}
          </button>
        )}
      </div>
      {block.rows.map((r) => (
        <div key={r.label} className="flex items-baseline justify-end py-1.5 border-b border-ps-border last:border-b-0">
          <span className="flex-1 text-sm text-ps-body">{r.label}</span>
          <span className="w-28 sm:w-36 text-right text-sm tabular-nums font-medium text-ps-ink">{perShare(r.paise)}</span>
          {showPrior && <span className="w-28 sm:w-36 text-right text-sm tabular-nums text-ps-label">{perShare(r.prior_paise)}</span>}
        </div>
      ))}
      {block.gap && <p className="mt-1 text-xs text-ps-label">{block.gap}</p>}
      {block.notes.map((n) => <p key={n} className="mt-1 text-2xs text-ps-label">{n}</p>)}
      {editable && open && (
        <SharesForm clientId={clientId} fy={block.financial_year} onCancel={() => setOpen(false)}
          onDone={() => { setOpen(false); onSaved(); }} />
      )}
    </div>
  );
}

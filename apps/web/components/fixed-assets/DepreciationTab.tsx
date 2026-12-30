"use client";

/**
 * The Depreciation tab of a client's Fixed Assets (POST-A-133): the month's charge, its posting and reversal, and each asset's remaining life. Loaded when opened.
 */
import { formatPaise } from "@/lib/money/format";
import { request } from "@/lib/api";
import { Fragment, useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight, TrendingDown } from "lucide-react";
import { TableSkeleton } from "@/components/ui/skeleton";
import { formatDateTime, formatMonthYear } from "@/lib/dates/format";
import { AmortisationReclassification } from "@/components/fixed-assets/AmortisationReclassification";
import { ExtraShiftDays } from "@/components/fixed-assets/ExtraShiftDays";
import { EXTRA_SHIFT_CATEGORY } from "@/lib/fixedAssets/extraShift";
import type { LifeState, RemainingLife } from "@/lib/fixedAssets/depreciationShapes";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { istToday } from "@/lib/dateMath";
import { usePermissions } from "@/lib/auth/AuthContext";
import type { ApiEnvelope, DepreciationRun, RunAssetResult, ScheduleRow } from "@/components/fixed-assets/fixedAssetsShared";
import { fmt, refusalMessage } from "@/components/fixed-assets/fixedAssetsShared";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import type { Body } from "@/lib/api/contract";

// ── Depreciation Tab ────────────────────────────────────────────────────────

/** An opened row: the projection once read, the server's refusal in its words, or a note that it is being read. */
function RemainingLifePanel({ state }: { state: LifeState | undefined }) {
  if (state?.state === "ok") return <RemainingLifeTable life={state.life} />;
  if (state?.state === "failed") return <p className="text-3xs text-state-problem" role="alert">{state.message}</p>;
  return <p className="text-3xs text-ps-hint" role="status">Working out the remaining life…</p>;
}

/** One asset's remaining-life projection, as the server worked it out: what the postings will charge each financial year until the
 *  asset is fully depreciated, where it starts and why it ends. Every figure is served; the total is the server's. */
function RemainingLifeTable({ life }: { life: RemainingLife }) {
  return (
    <div className="space-y-2">
      {life.start_note && <p className="text-3xs text-state-attention">{life.start_note}</p>}
      {life.years.length > 0 && (
        <div className="ps-table-scroll"><table className="w-full text-3xs">
          <caption className="text-left text-3xs text-ps-hint pb-1">
            What the monthly postings will charge from {formatMonthYear(life.starts_at)}, by financial year
          </caption>
          <thead className="text-left text-ps-label">
            <tr className="bg-ps-bg">
              <th scope="col" className="py-1 pr-3 font-semibold">Year</th>
              <th scope="col" className="py-1 pr-3 font-semibold">Months</th>
              <th scope="col" className="py-1 pr-3 text-right font-semibold">WDV before</th>
              <th scope="col" className="py-1 pr-3 text-right font-semibold">Depreciation</th>
              <th scope="col" className="py-1 text-right font-semibold">WDV after</th>
            </tr>
          </thead>
          <tbody>
            {life.years.map((y) => (
              <tr key={y.financial_year} className="border-t border-ps-border">
                <td className="py-1 pr-3 text-ps-ink">FY {y.financial_year}</td>
                <td className="py-1 pr-3 text-ps-label">
                  {y.months} ({formatMonthYear(y.first_month)} to {formatMonthYear(y.last_month)})
                </td>
                <td className="py-1 pr-3 text-right font-mono">{formatPaise(y.opening_wdv_paise)}</td>
                <td className="py-1 pr-3 text-right font-mono text-state-attention">{formatPaise(y.charge_paise)}</td>
                <td className="py-1 text-right font-mono">{formatPaise(y.closing_wdv_paise)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t border-ps-border font-semibold">
              <td className="py-1 pr-3" colSpan={3}>Charged in these years</td>
              <td className="py-1 pr-3 text-right font-mono text-state-attention">{formatPaise(life.total_paise)}</td>
              <td />
            </tr>
          </tfoot>
        </table></div>
      )}
      {life.end_note && <p className="text-3xs text-ps-label">{life.end_note}</p>}
    </div>
  );
}

export function DepreciationTab({ clientId }: { clientId: string }) {
  // Every write on this register (add, import the opening register, correct, delete, post or reverse depreciation, dispose) asks
  // `accounting` `write`, a Manager's or a Partner's; the controls were drawn to an Executive, whose `accounting` is read only,
  // and came back refused (POST-A-455).
  const mayWriteBooks = usePermissions().can("accounting", "write");
  const [rows, setRows] = useState<ScheduleRow[]>([]);
  const [loading, setLoading] = useState(true);
  // True when the LAST load failed (error/timeout / success:false) rather than
  // genuinely finding no assets — otherwise the charge tiles read ₹0 as if
  // there were simply nothing to depreciate (M17).
  const [loadFailed, setLoadFailed] = useState(false);
  const [posting, setPosting] = useState<string | null>(null);
  // Per-asset refusals, keyed by asset id. These used to be swallowed by an
  // empty catch, which is how a skipped month showed as nothing happening.
  const [errors, setErrors] = useState<Record<string, string>>({});
  /** FA-04. A WARNING, not a refusal: a first posting that starts later than
   *  the purchase month forecloses every month in between, and that is right
   *  for an asset brought over part-depreciated and wrong if it was acquired
   *  here. The server says which months and what to do; this is where the CA
   *  reads it, at the moment the choice has just been made. */
  const [notices, setNotices] = useState<Record<string, string>>({});
  // The asset whose remaining-life projection is open (POST-A-115), and what was read for it; one at a time keeps the table
  // readable, and a projection is asked for only when its row is opened.
  const [lifeOpen, setLifeOpen] = useState<string | null>(null);
  const [lives, setLives] = useState<Record<string, LifeState>>({});

  async function toggleLife(assetId: string) {
    if (lifeOpen === assetId) { setLifeOpen(null); return; }
    setLifeOpen(assetId);
    await readLife(assetId);
  }

  async function readLife(assetId: string) {
    setLives((m) => ({ ...m, [assetId]: { state: "loading" } }));
    try {
      const j = await request<ApiEnvelope<RemainingLife>>(`/api/fixed-assets/${assetId}/remaining-life`);
      if (!j.success || !j.data) throw new Error(refusalMessage(j, "The projection could not be read."));
      const life = j.data;
      setLives((m) => ({ ...m, [assetId]: { state: "ok", life } }));
    } catch (e) {
      const message = e instanceof Error && e.message ? e.message : "The projection could not be read.";
      setLives((m) => ({ ...m, [assetId]: { state: "failed", message } }));
    }
  }
  const [period, setPeriod] = useState(() => {
    const now = istToday();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  });
  // The range's other end. Defaults to the same month, so the familiar
  // "post this month for everything" is one click and one request.
  const [toPeriod, setToPeriod] = useState(period);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [runResult, setRunResult] = useState<{ months_posted: number; assets: RunAssetResult[] } | null>(null);

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") { setLoading(false); return; }
    setLoading(true);
    try {
      // The SCHEDULE endpoint, not the plain asset list: the annual and
      // monthly charge are computed there, on the financial year's OPENING
      // written-down value (task #232). This tab used to recompute them in the
      // browser from the live, already-reduced accumulated depreciation — its
      // own copy of the rule, giving a different answer from the one the Post
      // button was about to write. Disposed assets are excluded server-side.
      const j = await request<ApiEnvelope<ScheduleRow[]>>(`/api/fixed-assets/depreciation-schedule?client_id=${clientId}`);
      if (!j.success) throw new Error(refusalMessage(j, "Failed to load"));
      setRows(j.data ?? []);
      setLoadFailed(false);
    } catch {
      setRows([]); setLoadFailed(true);
    } finally {
      // In a finally rather than after the catch: a throw from inside the catch
      // (or a `return` added inside the try later) would skip a trailing call
      // and leave this tab as a permanent skeleton.
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function postDepreciation(assetId: string) {
    setPosting(assetId);
    // Clear the previous refusal for this row before retrying, so a stale
    // sentence never sits under a request that has since succeeded.
    setErrors(e => Object.fromEntries(Object.entries(e).filter(([id]) => id !== assetId)));
    try {
      const j = await request<ApiEnvelope<{ foreclosure_notice?: string }>>(
        `/api/fixed-assets/${assetId}/depreciate`, {
          method: "POST",
          body: JSON.stringify({ period } satisfies Body<"POST /api/fixed-assets/{asset_id}/depreciate">),
        });
      if (!j.success) throw new Error(refusalMessage(j, "Failed to post depreciation."));
      const notice = j.data?.foreclosure_notice ?? "";
      setNotices(prev => {
        const next = { ...prev };
        if (notice) next[assetId] = notice; else delete next[assetId];
        return next;
      });
      await load();
    } catch (e: unknown) {
      // A refusal here NAMES what is wrong — a month skipped, a period locked,
      // an asset with no statutory rate. Showing it is the whole point.
      setErrors(prev => ({ ...prev, [assetId]: e instanceof Error ? e.message : "Failed to post depreciation." }));
    } finally {
      setPosting(null);
    }
  }

  async function reverseLastMonth(assetId: string, month: string) {
    // FA-10. The last month only, and the server enforces that — months come
    // off in the order they went on, because post_depreciation refuses any
    // month at or below the posted-through mark and a hole would be permanent.
    setPosting(assetId);
    setErrors(e => Object.fromEntries(Object.entries(e).filter(([id]) => id !== assetId)));
    try {
      const j = await request<ApiEnvelope>(
        `/api/fixed-assets/${assetId}/depreciation/${month}/reverse`, { method: "POST" });
      if (!j.success) throw new Error(refusalMessage(j, "Failed to reverse depreciation."));
      await load();
    } catch (e: unknown) {
      setErrors(prev => ({ ...prev, [assetId]: e instanceof Error ? e.message : "Failed to reverse depreciation." }));
    } finally {
      setPosting(null);
    }
  }

  async function runDepreciation() {
    // FA-04. This used to be a loop in the browser: one request per asset for
    // ONE month, so closing a year on a 200-asset register was 2,400 requests
    // from a tab. It is now one server-side run over a RANGE, which walks each
    // asset's unposted months in order and reports what it did — a whole year
    // in one call rather than a click per asset per month.
    //
    // Chunked and resumed here rather than sent as one enormous request:
    // `lib/api` aborts at 45 seconds and never retries, so the server stops at
    // its cap and says how many months are left.
    if (toPeriod < period) { setRunError("The last month cannot come before the first."); return; }
    setRunning(true); setRunError(null); setRunResult(null); setErrors({});
    const posted: RunAssetResult[] = [];
    let months = 0;
    try {
      for (let call = 0; call < 40; call++) {
        const j = await request<ApiEnvelope<DepreciationRun>>("/api/fixed-assets/run-depreciation", {
          method: "POST",
          body: JSON.stringify({ client_id: clientId, from_period: period, to_period: toPeriod } satisfies Body<"POST /api/fixed-assets/run-depreciation">),
        });
        if (!j.success || !j.data) throw new Error(refusalMessage(j, "Could not run depreciation."));
        months += j.data.months_posted;
        for (const a of j.data.assets) {
          const seen = posted.find(p => p.asset_id === a.asset_id);
          if (seen) {
            seen.months_posted += a.months_posted;
            seen.depreciation_paise += a.depreciation_paise;
            seen.stopped_at = a.stopped_at; seen.reason = a.reason;
          } else { posted.push({ ...a }); }
        }
        // Nothing left, or nothing moving — stop either way. A run that posts
        // zero months and still reports work remaining would loop for ever.
        if (j.data.remaining_months === 0 || j.data.months_posted === 0) break;
      }
      setRunResult({ months_posted: months, assets: posted });
      await load();
    } catch (e: unknown) {
      setRunError(e instanceof Error ? e.message : "Could not run depreciation.");
    } finally {
      setRunning(false);
    }
  }

  const totalAnnual = rows.reduce((s, r) => s + r.annual_depreciation_paise, 0);
  // The sum of the server's monthly figures, not the total annual divided by
  // twelve: each asset's month takes its own share of its own year's figure,
  // in whole paise, so Σannual/12 is not what will actually be posted.
  const totalMonthly = rows.reduce((s, r) => s + r.monthly_depreciation_paise, 0);

  const list = useList(rows, {
    asset: (r) => r.asset_name,
    method: (r) => r.depreciation_method,
    opening: (r) => r.current_wdv_paise,
    year: (r) => r.annual_depreciation_paise,
    month: (r) => r.monthly_depreciation_paise,
  });
  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {/* POST-A-345. Hides itself when there is no intangible asset to move and none already moved. */}
      <AmortisationReclassification key={clientId} clientId={clientId} onChanged={load} />
      {/* Period + Post All, a write as a whole (not shown where it cannot post, nor in Reports); on a phone it wraps */}
      {mayWriteBooks && (
      <div className="bg-white rounded-xl border border-ps-border px-5 py-4 flex items-center justify-between shadow-sm max-sm:flex-col max-sm:items-stretch max-sm:gap-3">
        <div className="space-y-1">
          <p className="text-xs font-semibold text-ps-ink">Post Depreciation</p>
          <p className="text-2xs text-ps-hint">Posts journal entry: Dr Depreciation Expense / Cr Accumulated Depreciation (an intangible asset on its own ledger: Cr Accumulated Amortisation). Idempotent per period.</p>
        </div>
        <div className="flex items-center gap-3 max-sm:flex-wrap">
          <Input aria-label="Depreciate from month" type="month"
            size="sm" className="w-auto"
            value={period}
            onChange={e => setPeriod(e.target.value)}
          />
          <span className="text-2xs text-ps-hint">to</span>
          <Input aria-label="Depreciate up to month" type="month"
            size="sm" className="w-auto"
            value={toPeriod}
            onChange={e => setToPeriod(e.target.value)}
          />
          <Button variant="plain" size="none"
            onClick={runDepreciation}
            disabled={running}
            className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover disabled:opacity-50"
          >
            <TrendingDown size={12} /> {running ? "Running…" : "Run depreciation"}
          </Button>
        </div>
      </div>
      )}

      {runError && <Callout tone="problem">{runError}</Callout>}
      {runResult && (
        /* What the run DID, per asset. The browser loop reported nothing at
           all; a batch that says only "done" is the same defect with a nicer
           face, because the CA cannot tell which asset stopped and why. */
        <div className="bg-white rounded-xl border border-ps-border px-5 py-4 space-y-2 shadow-sm">
          <p className="text-xs font-semibold text-ps-ink">
            {runResult.months_posted === 0
              ? "Nothing left to post in that range."
              : `${runResult.months_posted} month${runResult.months_posted === 1 ? "" : "s"} posted.`}
          </p>
          {runResult.assets.filter(a => a.reason).length > 0 && (
            <ul className="space-y-1">
              {runResult.assets.filter(a => a.reason).map(a => (
                <li key={a.asset_id} className="text-2xs text-state-attention">
                  <span className="font-medium">{a.asset_code ?? a.asset_name}</span>
                  {a.months_posted > 0 && <> — {a.months_posted} posted, then</>} stopped at {formatDateTime(a.stopped_at)}: {a.reason}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {/* Summary */}
      <div className="grid grid-cols-2 gap-4">
        <div className="bg-white rounded-xl border border-ps-border px-5 py-4 shadow-sm">
          <p className="text-2xs text-ps-hint">Total Annual Depreciation</p>
          <p className="text-lg font-bold text-ps-ink font-mono mt-1">{loadFailed ? "—" : fmt(totalAnnual)}</p>
        </div>
        <div className="bg-white rounded-xl border border-ps-border px-5 py-4 shadow-sm">
          <p className="text-2xs text-ps-hint">Monthly Charge</p>
          <p className="text-lg font-bold text-ps-ink font-mono mt-1">{loadFailed ? "—" : fmt(totalMonthly)}</p>
        </div>
      </div>

      {/* Table */}
      {loading ? (
        <TableSkeleton cols={6} rows={3} />
      ) : loadFailed ? (
        <div className="bg-white rounded-xl border border-ps-border text-center py-16 space-y-3 shadow-sm">
          <p className="text-sm text-state-problem font-medium">Couldn&apos;t load assets — the request failed or timed out.</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      ) : rows.length === 0 ? (
        // apex-bank-assets-inventory-12b. The sibling Asset Register tab
        // already says this when there is nothing to show; this table had no
        // such branch and rendered a bare header over an empty body instead.
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <p className="px-5 py-8 text-xs text-ps-hint text-center">
            No assets in the register for this client.
          </p>
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <ListSearch list={list} label="Search the assets" of={clientId} />
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                <SortTh list={list} by="asset" className="px-4 py-3 text-left font-semibold">Asset</SortTh>
                <SortTh list={list} by="method" className="px-3 py-3 text-left font-semibold">Method</SortTh>
                <SortTh list={list} by="opening" className="px-3 py-3 text-right font-semibold">Opening WDV</SortTh>
                <SortTh list={list} by="year" className="px-3 py-3 text-right font-semibold">Annual Depn</SortTh>
                <SortTh list={list} by="month" className="px-3 py-3 text-right font-semibold">Monthly Depn</SortTh>
                <th className="px-3 py-3 text-left font-semibold">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((r) => (
                <Fragment key={r.asset_id}>
                <tr className="hover:bg-ps-bg align-top">
                  <td className="px-4 py-2.5 font-medium text-ps-ink">
                    {r.asset_name}
                    {r.depreciation_posted_through && (
                      <span className="block text-3xs text-ps-hint font-normal">
                        posted through {r.depreciation_posted_through}
                      </span>
                    )}
                    <Button variant="plain" size="none"
                      onClick={() => toggleLife(r.asset_id)}
                      aria-expanded={lifeOpen === r.asset_id}
                      aria-controls={`remaining-life-${r.asset_id}`}
                      className="mt-1 inline-flex items-center gap-1 text-3xs font-normal text-link hover:underline"
                    >
                      {lifeOpen === r.asset_id ? <ChevronDown className="h-3 w-3" aria-hidden /> : <ChevronRight className="h-3 w-3" aria-hidden />}
                      {r.asset_category === EXTRA_SHIFT_CATEGORY ? "Remaining life and extra shifts" : "Remaining life"}
                    </Button>
                  </td>
                  <td className="px-3 py-2.5 text-ps-label">
                    {r.depreciation_method === "WDV" ? `WDV ${r.wdv_rate_percent ?? "—"}%` : `SL ${r.useful_life_years ?? "—"}yr`}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(r.current_wdv_paise)}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-state-attention">{fmt(r.annual_depreciation_paise)}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-ps-label">{fmt(r.monthly_depreciation_paise)}</td>
                  <td className="px-3 py-2.5">
                    {r.statutory_gap ? (
                      // A zero with a reason beside it is not the same number
                      // as a zero: this asset has no statutory basis for a
                      // charge, so nothing is posted until a CA records one.
                      <span className="text-3xs text-state-attention">{r.statutory_gap}</span>
                    ) : r.annual_depreciation_paise > 0 && mayWriteBooks ? (
                      <>
                        <Button variant="plain" size="none"
                          onClick={() => postDepreciation(r.asset_id)}
                          disabled={posting === r.asset_id}
                          className="text-xs text-link hover:underline disabled:opacity-50"
                        >
                          {posting === r.asset_id ? "Posting…" : `Post ${period}`}
                        </Button>
                        {notices[r.asset_id] && (
                          <span className="block text-3xs text-state-attention mt-1 max-w-xs">{notices[r.asset_id]}</span>
                        )}
                        {errors[r.asset_id] && (
                          <span className="block text-3xs text-state-problem mt-1 max-w-xs">{errors[r.asset_id]}</span>
                        )}
                      </>
                    ) : r.annual_depreciation_paise > 0 ? null : (
                      <span className="text-3xs text-ps-hint">Fully depreciated</span>
                    )}
                    {r.unfinished_reversal ? (
                      // POST-A-349: a reversal claimed the register and did not
                      // finish, so its month's journal may still be on the
                      // ledger. The server says so and when it can be finished;
                      // the ordinary Reverse would be refused until it is.
                      <span className="block mt-1 max-w-xs" data-testid={`unfinished-reversal-${r.asset_id}`}>
                        <span className="block text-3xs text-state-attention">{r.unfinished_reversal.sentence}</span>
                        {r.unfinished_reversal.can_finish_now && mayWriteBooks && (
                          <Button variant="plain" size="none"
                            onClick={() => reverseLastMonth(r.asset_id, r.unfinished_reversal!.month)}
                            disabled={posting === r.asset_id}
                            className="block text-3xs text-state-problem hover:underline disabled:opacity-50 mt-1"
                          >
                            Finish reversing {r.unfinished_reversal.month}
                          </Button>
                        )}
                      </span>
                    ) : r.depreciation_posted_through && mayWriteBooks && (
                      // FA-10: a month posted on a wrong cost or a wrong rate
                      // had no way back. The refusal that names it — "reverse
                      // it a month at a time" — is only actionable because of
                      // this control.
                      <Button variant="plain" size="none"
                        onClick={() => reverseLastMonth(r.asset_id, r.depreciation_posted_through!)}
                        disabled={posting === r.asset_id}
                        className="block text-3xs text-state-problem hover:underline disabled:opacity-50 mt-1"
                      >
                        Reverse {r.depreciation_posted_through}
                      </Button>
                    )}
                  </td>
                </tr>
                {lifeOpen === r.asset_id && (
                  <tr className="bg-ps-bg/40">
                    <td colSpan={6} className="p-0" id={`remaining-life-${r.asset_id}`} data-testid={`remaining-life-${r.asset_id}`}>
                      {/* The table is wider than a phone and scrolls in its box; what is opened in it stays as wide as the box shows. */}
                      <div className="px-4 py-3 max-lg:sticky max-lg:left-0 max-lg:w-[100cqw] max-lg:bg-ps-bg">
                        <RemainingLifePanel state={lives[r.asset_id]} />
                        {r.asset_category === EXTRA_SHIFT_CATEGORY && <ExtraShiftDays key={r.depreciation_posted_through ?? ""} assetId={r.asset_id} onChanged={() => { void readLife(r.asset_id); }} />}
                      </div>
                    </td>
                  </tr>
                )}
                </Fragment>
              ))}

              <NoMatchRow list={list} span={6} />
            </tbody>
          </table>
        </div>
      )}

      <div className="bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3">
        <p className="text-xs font-semibold text-state-attention">CA Review Required</p>
        <p className="text-2xs text-state-attention mt-1">
          Depreciation journals are posted to the ledger after CA review. Rates follow <strong>Companies Act 2013, Schedule II</strong>.
          WDV rates are applied to the Written Down Value; SL rates to the original cost less salvage.
        </p>
      </div>
    </div>
  );
}

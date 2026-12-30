"use client";

/**
 * The Reports tab of a client's Fixed Assets (POST-A-133): the year's movement of each block and what the register and the ledger disagree on. Loaded when opened.
 */
import { request } from "@/lib/api";
import { useCallback, useEffect, useState } from "react";
import { AlertCircle } from "lucide-react";
import { LoadingRegion, SkeletonText, TableSkeleton } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/dates/format";
import { fyRangeFor } from "@/lib/dates/periods";
import { RegisterLedgerTieOut } from "@/components/fixed-assets/RegisterLedgerTieOut";
import { withComponentsUnderTheirAsset } from "@/components/fixed-assets/AssetComponents";
import { ValueMovement, type ValueMoved } from "@/components/fixed-assets/ValueMovement";
import { GapList } from "@/components/ui/callout";
import { objectWithLists } from "@/lib/api/shape";
import type { ApiEnvelope, Asset } from "@/components/fixed-assets/fixedAssetsShared";
import { assetLifecycle, fmt } from "@/components/fixed-assets/fixedAssetsShared";

// ── Reports Tab ─────────────────────────────────────────────────────────────
//
// THE FINANCIAL YEAR USED TO BE DECORATION (FA-15).
//     This tab takes a `financialYear` and, until now, used it in two string
//     literals: a tile subtitle and a table heading. Its only fetch was
//     `/api/fixed-assets/?include_disposed=true` — no year, and no route in
//     routers/fixed_assets.py accepted one — so "Assets by Category — FY
//     2025-26" was every asset the client had ever owned and "No disposals this
//     year." was printed over every disposal ever recorded. It then re-derived
//     the gross block and accumulated depreciation IN THE BROWSER from the
//     asset list, which is the frontend computing a Schedule III figure.
//
// WHAT IT SHOWS NOW
//     The MOVEMENT — opening, additions, deductions, closing — from
//     GET /api/fixed-assets/movement, which is the same
//     domain/reporting/fixed_asset_movement.py the year-end note reads
//     (FA-05). Schedule III Division I asks for a movement rather than a
//     snapshot precisely so this year's opening ties to last year's closing,
//     and a tab showing four closing figures cannot be checked against
//     anything.
//
// AND THE CAVEATS COME WITH IT
//     `statutory_gaps` is rendered, not dropped. Where the ledger's
//     depreciation for the year differs from what the register accounts for,
//     the server states the difference; showing the figures without the
//     sentence is how a CA comes to trust a number the note itself qualifies.

type MovementRow = {
  asset_class: string;
  opening_gross_paise: number; additions_paise: number; deductions_paise: number;
  closing_gross_paise: number; opening_accum_paise: number; charge_paise: number;
  accum_on_deductions_paise: number; closing_accum_paise: number;
  opening_net_paise: number; closing_net_paise: number;
} & ValueMoved;

type MovementResponse = {
  financial_year: string | null;
  classes: MovementRow[];
  totals: Omit<MovementRow, "asset_class">;
  posted_depreciation_paise: number | null;
  /** What the notes say of a revaluation or an impairment (POST-B-222); empty for nearly every client. */
  disclosures?: string[];
  statutory_gaps: string[];
};

export function AssetMovementTab({ clientId, financialYear }: { clientId: string; financialYear: string }) {
  const [assets, setAssets] = useState<Asset[]>([]);
  const [movement, setMovement] = useState<MovementResponse | null>(null);
  const [loading, setLoading] = useState(true);
  // True when the LAST load failed rather than genuinely finding no assets —
  // without it every figure here (Gross/Net Block, counts) reads ₹0 / 0 on a
  // failed load, indistinguishable from a client that holds no assets (M17).
  const [loadFailed, setLoadFailed] = useState(false);

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") { setLoading(false); return; }
    setLoading(true);
    try {
      // Two reads, and they answer different questions. The MOVEMENT is the
      // year's figures and is computed on the server; the asset LIST is what
      // names the individual disposed and fully-depreciated assets, which a
      // per-class movement cannot.
      const [mv, list] = await Promise.all([
        request<ApiEnvelope<MovementResponse>>(
          `/api/fixed-assets/movement?client_id=${clientId}&financial_year=${encodeURIComponent(financialYear)}`),
        request<ApiEnvelope<Omit<Asset, "lifecycle">[]>>(
          `/api/fixed-assets?client_id=${clientId}&include_disposed=true`),
      ]);
      if (!mv.success) throw new Error(mv.error ?? "Failed to load the movement");
      if (!list.success) throw new Error(list.error ?? "Failed to load");
      setMovement(objectWithLists<MovementResponse>(mv.data, "classes") ?? null);
      const rows = ((list.data ?? []) as Omit<Asset, "lifecycle">[]).map((a) => ({ ...a, lifecycle: assetLifecycle(a) }));
      setAssets(withComponentsUnderTheirAsset(rows));
      setLoadFailed(false);
    } catch {
      setAssets([]); setMovement(null); setLoadFailed(true);
    } finally {
      // In a finally rather than after the catch: a throw from inside the catch
      // (or a `return` added inside the try later) would skip a trailing call
      // and leave this tab as a permanent skeleton.
      setLoading(false);
    }
  }, [clientId, financialYear]);

  useEffect(() => { load(); }, [load]);

  // The year's window, used ONLY to decide which disposals belong to the year
  // being reported. Every rupee figure on this tab comes from the server.
  const { start: fyStart, end: fyEnd } = fyRangeFor(financialYear);
  const disposedThisYear = assets.filter(
    a => a.lifecycle === "disposed" && a.disposal_date
         && a.disposal_date >= fyStart && a.disposal_date <= fyEnd);
  const fullyDep = assets.filter(a => a.lifecycle === "fully_depreciated");
  const heldAtClose = assets.filter(
    a => a.lifecycle !== "disposed" || (a.disposal_date ?? "") > fyEnd);

  const totals = movement?.totals;

  // Failed load: one banner in place of every zeroed tile/table below, so the
  // report is never mistaken for a client that genuinely holds no assets (M17).
  if (loadFailed) {
    return (
      <div className="space-y-5 max-w-ps-data mx-auto">
        <div className="bg-white rounded-xl border border-ps-border text-center py-16 space-y-3 shadow-sm">
          <p className="text-sm text-state-problem font-medium">Couldn&apos;t load the fixed-asset report — the request failed or timed out.</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5 max-w-ps-data mx-auto">
      {/* Summary — as at the CLOSE of the year being reported, not "now". */}
      <div className="grid grid-cols-4 gap-4 max-lg:grid-cols-2 max-sm:gap-2">
        {[
          { label: "Assets Held",    value: String(heldAtClose.length), sub: `at ${formatDate(fyEnd)}` },
          { label: "Gross Block",    value: fmt(totals?.closing_gross_paise ?? 0), sub: `at ${formatDate(fyEnd)}` },
          { label: "Accumulated Depn", value: fmt(totals?.closing_accum_paise ?? 0), sub: `at ${formatDate(fyEnd)}` },
          { label: "Net Block",      value: fmt(totals?.closing_net_paise ?? 0), sub: `FY ${financialYear}` },
        ].map(c => (
          <div key={c.label} className="bg-white rounded-xl border border-ps-border px-4 py-4 shadow-sm">
            <p className="text-2xs text-ps-hint">{c.label}</p>
            <p className="text-base max-sm:text-sm font-bold text-ps-ink mt-1 font-mono">{loading ? "…" : c.value}</p>
            {c.sub && <p className="text-3xs text-ps-hint mt-0.5">{c.sub}</p>}
          </div>
        ))}
      </div>

      {/* What the server could not vouch for. Above the table deliberately. */}
      <GapList gaps={movement?.statutory_gaps ?? []} tone="withheld"
               title="What this movement does not account for" />

      {/* The Schedule III movement */}
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-3 border-b border-ps-border">
          <p className="text-xs font-semibold text-ps-body">
            Movement in Fixed Assets — FY {movement?.financial_year ?? financialYear}
          </p>
          <p className="text-3xs text-ps-hint mt-0.5">
            Schedule III, Division I — gross block and depreciation, opening to closing.
          </p>
        </div>
        {loading ? (
          <TableSkeleton cols={7} rows={4} bare />
        ) : (movement?.classes?.length ?? 0) === 0 ? (
          <p className="px-5 py-8 text-xs text-ps-hint text-center">
            No assets in the register for this client.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead><tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                <th className="px-5 py-2.5 text-left font-semibold">Class</th>
                <th className="px-3 py-2.5 text-right font-semibold">Opening Gross</th>
                <th className="px-3 py-2.5 text-right font-semibold">Additions</th>
                <th className="px-3 py-2.5 text-right font-semibold">Deductions</th>
                <th className="px-3 py-2.5 text-right font-semibold">Closing Gross</th>
                <th className="px-3 py-2.5 text-right font-semibold">Charge</th>
                <th className="px-3 py-2.5 text-right font-semibold">Closing Depn</th>
                <th className="px-5 py-2.5 text-right font-semibold">Closing Net</th>
              </tr></thead>
              <tbody className="divide-y divide-ps-border">
                {(movement?.classes ?? []).map(c => (
                  <tr key={c.asset_class} className="hover:bg-ps-bg">
                    <td className="px-5 py-2.5 font-medium text-ps-ink whitespace-nowrap">{c.asset_class}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-label">{fmt(c.opening_gross_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-state-ready">{c.additions_paise ? fmt(c.additions_paise) : "—"}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-state-problem">{c.deductions_paise ? fmt(c.deductions_paise) : "—"}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(c.closing_gross_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-state-attention">{c.charge_paise ? fmt(c.charge_paise) : "—"}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-state-attention">{fmt(c.closing_accum_paise)}</td>
                    <td className="px-5 py-2.5 text-right font-mono font-semibold text-ps-ink">{fmt(c.closing_net_paise)}</td>
                  </tr>
                ))}
                {totals && (
                  <tr className="bg-ps-bg font-semibold">
                    <td className="px-5 py-2.5 text-ps-ink">Total</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.opening_gross_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.additions_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.deductions_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.closing_gross_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.charge_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.closing_accum_paise)}</td>
                    <td className="px-5 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.closing_net_paise)}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
        {movement?.posted_depreciation_paise != null && (
          <div className="px-5 py-2.5 border-t border-ps-border flex justify-between text-2xs">
            <span className="text-ps-hint">Depreciation posted to the ledger this year</span>
            <span className="font-mono text-ps-ink">{fmt(movement.posted_depreciation_paise)}</span>
          </div>
        )}
      </div>

      {totals && <ValueMovement classes={movement?.classes ?? []} totals={totals} disclosures={movement?.disclosures} />}

      {/* Disposed in the year + fully depreciated */}
      <div className="grid grid-cols-2 gap-4">
        <div className="bg-white rounded-xl border border-ps-border px-5 py-4 shadow-sm">
          <p className="text-xs font-semibold text-ps-body mb-2">Disposed in FY {financialYear} ({disposedThisYear.length})</p>
          {disposedThisYear.length === 0 ? <p className="text-xs text-ps-hint">No disposals in this financial year.</p> : (
            <ul className="space-y-1">{disposedThisYear.slice(0, 5).map(a => (
              <li key={a.id} className="text-xs text-ps-label">{a.asset_name}<span className="text-ps-hint"> · {formatDate(a.disposal_date)}</span></li>
            ))}</ul>
          )}
        </div>
        <div className="bg-white rounded-xl border border-ps-border px-5 py-4 shadow-sm">
          <p className="text-xs font-semibold text-ps-body mb-2">Fully Depreciated ({fullyDep.length})</p>
          {fullyDep.length === 0 ? <p className="text-xs text-ps-hint">None fully depreciated.</p> : (
            <ul className="space-y-1">{fullyDep.slice(0, 5).map(a => <li key={a.id} className="text-xs text-ps-label">{a.asset_name}</li>)}</ul>
          )}
        </div>
      </div>

      <RegisterLedgerTieOut clientId={clientId} />
      <RegisterIntegrity clientId={clientId} />
    </div>
  );
}

// ── where the register disagrees with the ledger, or with Schedule II ────────
//
// GET /api/fixed-assets/register-integrity has existed and NO SCREEN CALLED IT.
// It is the whole of FA-02's remedy and three-quarters of FA-07's, and a
// finding the server computes and nothing displays is not a fixed defect —
// which is the rule CLAUDE.md states and the reason this panel exists.
//
// WHY IT REPORTS AND DOES NOT OFFER A FIX BUTTON
//     Every remedy here is a judgement. Repost the acquisition, delete the
//     duplicate, re-link the bill, correct the rate or disclose it — which one
//     is right depends on facts the ledger does not hold, and the endpoint
//     itself repairs nothing for the same reason.
//
// THE SCHEDULE II ONE IS NOT AN ERROR REPORT
//     Part A expressly permits a company to use a different useful life or
//     residual value, provided it is DISCLOSED in the accounts and justified.
//     So a rate off Part C's table may be somebody's judgement, and the copy
//     says "correct it or disclose it" rather than calling it wrong. The rows
//     that ARE wrong are the Income-tax Act block rates — Furniture at 10%
//     where Part C gives 25.89% — which under-depreciate for the asset's life.

type IntegrityFinding = {
  kind: string;
  asset_code?: string | null;
  asset_name?: string | null;
  asset_codes?: (string | null)[];
  asset_category?: string | null;
  field?: string;
  stored?: number;
  schedule_ii_prescribes?: number[];
  amount_paise?: number;
  // The ledger-side findings (a disposal with no entry, an entry with no asset) name the entry rather than the asset.
  reference_no?: string | null;
  entry_date?: string | null;
  what_it_means: string;
};

const FINDING_TITLE: Record<string, string> = {
  no_acquisition_journal: "No acquisition entry",
  bill_capitalised_more_than_once: "One bill capitalised twice",
  capitalised_from_a_bill_that_is_gone: "The bill behind this asset is gone",
  depreciation_basis_departs_from_schedule_ii: "Depreciation basis is off Schedule II",
  wdv_asset_has_no_stopping_point: "Depreciation here never stops",
  disposed_asset_has_no_disposal_journal: "Disposed, but no disposal entry",
  acquisition_journal_has_no_asset: "An acquisition entry with no asset behind it",
  intangible_amortisation_in_the_shared_ledger: "Amortisation is on the tangible line",
  accumulated_amortisation_ledger_disagrees_with_register: "The amortisation ledger is off the register",
};

function RegisterIntegrity({ clientId }: { clientId: string }) {
  const [state, setState] = useState<
    // `phase`, not `status`: this is where the FETCH has got to, not the state
    // of any record. Spelling it `status` made the guard above read "loading",
    // "error" and "ok" as database status values, which is exactly the
    // confusion it exists to catch.
    { phase: "loading" } |
    { phase: "error"; message: string } |
    { phase: "ok"; checked: number; findings: IntegrityFinding[]; notChecked: string[] }
  >({ phase: "loading" });

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setState({ phase: "loading" });
    try {
      const j = await request<ApiEnvelope<{ checked: number; findings: IntegrityFinding[]; not_checked?: string[] }>>(
        `/api/fixed-assets/register-integrity?client_id=${clientId}`);
      if (!j.success) throw new Error(j.error ?? "Failed to load");
      const d = j.data ?? { checked: 0, findings: [], not_checked: [] };
      setState({ phase: "ok", checked: d.checked ?? 0, findings: d.findings ?? [],
                 notChecked: Array.isArray(d.not_checked) ? d.not_checked : [] });
    } catch (e) {
      // An "all clear" and a failed load must not look the same. The endpoint
      // returns `checked` for exactly this reason — "no findings" over nothing
      // checked is a different statement — and a swallowed error here would
      // undo that on the screen.
      setState({ phase: "error", message: e instanceof Error ? e.message : "Could not check the register." });
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  return (
    <div className="bg-white rounded-xl border border-ps-border px-5 py-4 space-y-3 shadow-sm">
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="text-xs font-semibold text-ps-body">Register integrity</p>
          <p className="text-2xs text-ps-hint">
            Where the register disagrees with the ledger, or with Schedule II Part C
          </p>
        </div>
        <button type="button" onClick={load}
          className="text-2xs text-ps-label hover:text-ps-ink underline underline-offset-2">
          Re-check
        </button>
      </div>

      {state.phase === "loading" && (
        <LoadingRegion label="Checking the register against the ledger"><SkeletonText lines={3} /></LoadingRegion>
      )}

      {state.phase === "error" && (
        <p className="text-xs text-state-problem bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2">
          {state.message} — this is a failed check, not a clean register.
        </p>
      )}

      {state.phase === "ok" && state.findings.length === 0 && state.notChecked.length === 0 && (
        <p className="text-xs text-state-ready bg-state-ready-surface border border-state-ready-border rounded-lg px-3 py-2">
          {state.checked} asset{state.checked === 1 ? "" : "s"} checked, nothing to report.
        </p>
      )}

      {state.phase === "ok" && state.notChecked.length > 0 && (
        <p className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2">
          {state.findings.length === 0 ? `${state.checked} asset${state.checked === 1 ? "" : "s"} checked, nothing to report, but: ` : ""}
          {state.notChecked.join(" ")}
        </p>
      )}

      {state.phase === "ok" && state.findings.length > 0 && (
        <>
          <p className="text-2xs text-ps-label">
            {state.findings.length} to look at, of {state.checked} asset
            {state.checked === 1 ? "" : "s"} checked. Nothing here has been changed —
            each one is a judgement only you can make.
          </p>
          <ul className="space-y-2">
            {state.findings.map((f, i) => (
              <li key={`${f.kind}-${f.asset_code ?? f.asset_codes?.join(",") ?? f.reference_no ?? i}-${i}`}
                  className="rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2">
                <div className="flex items-start gap-2">
                  <AlertCircle size={12} className="text-state-attention mt-0.5 shrink-0" />
                  <div className="min-w-0">
                    <p className="text-2xs font-semibold text-state-attention">
                      {FINDING_TITLE[f.kind] ?? f.kind}
                      {f.asset_code ? ` — ${f.asset_code}` : ""}
                      {f.asset_codes?.length ? ` — ${f.asset_codes.filter(Boolean).join(", ")}` : ""}
                      {f.reference_no ? ` — ${f.reference_no}` : ""}
                    </p>
                    {f.asset_name && (
                      <p className="text-2xs text-state-attention">{f.asset_name}</p>
                    )}
                    {/* The sentence is composed on the SERVER, next to the rule
                        it states. Rendered, never rebuilt here. */}
                    <p className="text-2xs text-state-attention mt-0.5">{f.what_it_means}</p>
                    {f.field === "wdv_rate_percent" && f.schedule_ii_prescribes?.length ? (
                      <p className="text-3xs text-state-attention mt-0.5">
                        Stored {f.stored}% · Schedule II Part C prescribes{" "}
                        {f.schedule_ii_prescribes.join("%, ")}% for {f.asset_category}
                      </p>
                    ) : null}
                    {f.field === "useful_life_years" && f.schedule_ii_prescribes?.length ? (
                      <p className="text-3xs text-state-attention mt-0.5">
                        Stored {f.stored} years · Schedule II Part C prescribes{" "}
                        {f.schedule_ii_prescribes.join(", ")} for {f.asset_category}
                      </p>
                    ) : null}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

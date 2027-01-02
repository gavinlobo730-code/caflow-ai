"use client";

/**
 * IT Act §32 — depreciation on a BLOCK OF ASSETS.
 *
 * WHY THIS SCREEN EXISTS
 *
 * Depreciation is charged twice in every Indian business's books, on two
 * systems that are not two rates for one calculation:
 *
 *     Companies Act 2013, Schedule II — per ASSET, over its useful LIFE. That
 *     is the fixed-asset register, and it is what the accounts carry.
 *
 *     IT Act 1961, §32 — per BLOCK, at the block's RATE, on the block's
 *     written-down value. Assets lose their identity inside the block.
 *
 * The difference between them is usually the largest single line in the
 * book-to-tax bridge. Until migration 357 there was no §32 computation in this
 * product at all, and the bridge marked itself incomplete for every client.
 *
 * NOTHING IS COMPUTED HERE. Every figure comes from GET /api/income-tax/
 * section-32, which runs domain/income_tax/section_32.py — CLAUDE.md, "zero
 * business logic in the frontend". What this page does is collect the facts
 * only a CA holds, and show what is still missing.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
 */

import { useState, useEffect, useCallback } from "react";
import { Plus, Info } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { TableSkeleton } from "@/components/ui/skeleton";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/services/formatting";
import { request } from "@/lib/api";
import { getClients } from "@/lib/data/clients";
import type { Client } from "@/lib/types";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { Callout, GapList, StatutoryNotes } from "@/components/ui/callout";
import { AskYesNo } from "@/components/ui/ask-yes-no";
import { SellingCostAnswer } from "@/components/tax/SellingCost";
import { Input, Select } from "@/components/ui/field";
import { YearPicker } from "@/components/ui/year-picker";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/lib/auth/AuthContext";
import { actWords } from "@/lib/incomeTax/actWords";
import type { Body } from "@/lib/api/contract";

// FROM THE CLOCK, NOT A LITERAL. This list ended at a year that is now in the
// past, so the current financial year could not be selected at all — broken on
// 1 April with nothing saying so. `financialYearChoicesAround` is the one
// helper (lib/dates/periods.ts); see
// scripts/a-financial-year-choice-comes-from-the-clock.test.ts.
const FY_OPTIONS = financialYearChoicesAround(null);

/** A figure, or a dash where a block's question is open. */
const orDash = (paise: number | null) => (paise === null ? "—" : formatPaise(paise));

interface ApiEnvelope<T = unknown> { success: boolean; data?: T; error?: string | null }

/** One block as the engine reports it. Every figure is server-computed. */
interface BlockRow {
  block_key: string;
  rate_percent: number;
  opening_wdv_paise: number;
  additions_full_rate_paise: number;
  additions_half_rate_paise: number;
  additions_not_put_to_use_paise: number;
  deletions_paise: number;
  wdv_before_depreciation_paise: number;
  /** An asset left the block and nobody has said whether any remains (§50): every figure that turns on it is null until it is answered. */
  waits?: boolean;
  /** An asset left the block this year, and what is recorded on whether any remains. */
  asset_left?: boolean;
  assets_remain?: boolean | null;
  /** What selling the assets that left this year cost: null where nobody has said, 0 where none left. */
  transfer_expense_paise?: number | null;
  depreciation_paise: number | null;
  additional_depreciation_paise: number | null;
  /** POST-A-114, the third proviso to §32(1): last year's balance allowed this year, and this year's balance carried to next year. */
  additional_brought_forward_paise?: number | null;
  additional_carried_forward_paise?: number | null;
  closing_wdv_paise: number | null;
  /** §50: positive is a short-term capital GAIN, negative a LOSS. */
  short_term_capital_gain_paise: number | null;
  /** POST-A-070. The row of the return's Schedule DPM / DOA this block is declared on (the Department's own key), and its words.
   *  Null until a CA says: the block's name and rate do not give its nature, and Part A of the return needs it. */
  itr_schedule_row: string | null;
  itr_schedule_row_caption: string | null;
  gaps: string[];
}

/** A row of the return's depreciation schedules, as the server offers it. The screen holds no list and no rate of its own. */
interface ItrRow { key: string; schedule: string; caption: string; rate_percent: number | null }

interface Section32Answer {
  financial_year: string;
  period_start: string;
  period_end: string;
  blocks: BlockRow[];
  /** A total is null while a block waits for its answer. */
  depreciation_paise: number | null;
  additional_depreciation_paise: number | null;
  /** POST-A-114: the third proviso's balance, carried in from last year (in the allowance) and out to next year. */
  additional_brought_forward_paise?: number | null;
  additional_carried_forward_paise?: number | null;
  /** Tax year 2026-27 only: a balance from FY 2025-26 that rests on the 2025 Act's savings, shown and NOT in the allowance. */
  additional_brought_forward_transition?: {
    from_financial_year: string; balance_paise: number; by_block: Record<string, number>; sentence: string;
    /** The allowance worked with the balance taken in: the server's figure for the other reading. */
    allowance_with_balance_paise: number | null;
  } | null;
  allowance_paise: number | null;
  short_term_capital_gain_paise: number | null;
  unclassified_assets: {
    asset_id: string; asset_code: string | null; asset_name: string | null;
    asset_category: string | null; purchase_cost_paise: number;
  }[];
  blocks_without_opening_wdv: string[];
  /** IT-09. Whether §32(1)(iia) reaches this assessee, and what nobody has
   *  recorded. `reaches_the_assessee: false` is TWO different answers — the
   *  section does not apply, or nobody has said — told apart by whether
   *  `gaps` carries a sentence. Before migration 406 the additional
   *  depreciation row was a structural ₹0 with no account of itself at all. */
  additional_depreciation: {
    reaches_the_assessee: boolean;
    gaps: string[];
    caveats: string[];
    verified: boolean;
  };
  statutory_gaps: string[];
  /** The field to read before using the figure in a return. */
  is_complete: boolean;
}

/** The §32 computation for one client: the firm page passes nothing and picks a client; a client's Tax and its Reports
 *  pass the client, and the picker and the page's own heading are not drawn. Every write asks `income_tax` `compute`, the
 *  permission its route asks, so inside Reports (ReadOnlyView) the blocks are shown as recorded. */
export default function Section32Depreciation({ clientId: fixedClientId }: { clientId?: string }) {
  const [clients, setClients] = useState<Client[]>([]);
  const [pickedClientId, setClientId] = useState("");
  const clientId = fixedClientId ?? pickedClientId;
  const mayCompute = usePermissions().can("income_tax", "compute");
  const [fy, setFy] = useState(FY_OPTIONS[0]);
  const say = actWords(fy);
  const [answer, setAnswer] = useState<Section32Answer | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showAdd, setShowAdd] = useState(false);
  // IT-09 — recording whether the client is within §32(1)(iia). One write per
  // client, not per year: the section's opening words are about the business.
  const [savingBusiness, setSavingBusiness] = useState(false);
  // POST-A-070 — the rows of the return a block can be declared on, served by the server, and the block whose row is being saved.
  const [itrRows, setItrRows] = useState<ItrRow[]>([]);
  const [savingRow, setSavingRow] = useState<string | null>(null);
  // One write at a time: the §32(1)(iia) buttons and the row selects wait for whichever is running, so two requests never change the
  // same answer together.
  const busy = savingBusiness || savingRow !== null;

  useEffect(() => {
    request<ApiEnvelope<{ rows: ItrRow[] }>>("/api/income-tax/section-32/itr-rows")
      .then(j => setItrRows(arrayOrEmpty<ItrRow>(j.success ? j.data?.rows : [])))
      .catch(() => setItrRows([]));
  }, []);

  useEffect(() => {
    if (fixedClientId) return;
    getClients().then(c => {
      setClients(c);
      // sweep-income-tax-hub-04: preselect from ?client_id= when arriving
      // from a client's own workspace. This page already starts on "Select
      // a client…" otherwise, and that stays unchanged.
      const presetId = new URLSearchParams(window.location.search).get("client_id");
      if (presetId && c.some(x => x.id === presetId)) setClientId(presetId);
    }).catch(() => setClients([]));
  }, [fixedClientId]);

  const load = useCallback(async () => {
    if (!clientId) { setAnswer(null); return; }
    setLoading(true); setError(null);
    try {
      const j = await request<ApiEnvelope<Section32Answer>>(
        `/api/income-tax/section-32?client_id=${encodeURIComponent(clientId)}&fy=${fy}`);
      if (!j.success || !j.data) throw new Error(j.error ?? say("Could not compute §32 depreciation."));
      setAnswer(objectWithLists<Section32Answer>(j.data, "blocks", "unclassified_assets"));
    } catch (e) {
      setAnswer(null);
      setError(e instanceof Error ? e.message : say("Could not compute §32 depreciation."));
    } finally {
      setLoading(false);
    }
  }, [clientId, fy, say]);

  useEffect(() => { load(); }, [load]);

  /** IT-09. The WHO half of §32(1)(iia), recorded on the client.
   *
   *  Reloads rather than patching local state: marking the business changes
   *  every addition's answer and the two totals with them, and the server is
   *  the one that ANDs the two facts. A local flip would show a figure this
   *  screen computed. */
  async function recordBusiness(within: boolean) {
    if (!clientId) return;
    setSavingBusiness(true); setError(null);
    try {
      const j = await request<ApiEnvelope>("/api/income-tax/section-32/business", {
        method: "PUT",
        body: JSON.stringify({ client_id: clientId, section_32_1_iia_business: within } satisfies Body<"PUT /api/income-tax/section-32/business">),
      });
      if (!j.success) throw new Error(j.error ?? "Could not record it.");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not record it.");
    } finally {
      setSavingBusiness(false);
    }
  }

  /** POST-A-070. Records which row of the return a block is declared on — that one column, through its own door, because the block's
   *  own save replaces the whole row and this screen does not hold the facts it would put back (assets remaining, notes). The server
   *  checks the row against the block's recorded rate and says so in a sentence; nothing is decided here. */
  /** §50's second limb: whether any asset of a block something left this year remains. The block's depreciation waits for it (POST-A-998). */
  async function recordRemains(blockKey: string, remains: boolean | null) {
    if (!clientId) return;
    setSavingRow(blockKey); setError(null);
    try {
      const j = await request<ApiEnvelope>("/api/income-tax/section-32/blocks/remains", {
        method: "PUT",
        body: JSON.stringify({ client_id: clientId, financial_year: fy, block_key: blockKey, assets_remain: remains } satisfies Body<"PUT /api/income-tax/section-32/blocks/remains">),
      });
      if (!j.success) throw new Error(j.error ?? "Could not record the answer.");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not record the answer.");
    } finally {
      setSavingRow(null);
    }
  }

  /** §50(1)(i): what selling the assets that left the block this year cost. The §50 gain or loss waits for it; the depreciation never does. */
  async function recordBlockSellingCost(blockKey: string, paise: number | null): Promise<string | null> {
    if (!clientId) return null;
    try {
      const j = await request<ApiEnvelope>("/api/income-tax/section-32/blocks/selling-cost", {
        method: "PUT",
        body: JSON.stringify({ client_id: clientId, financial_year: fy, block_key: blockKey, transfer_expense_paise: paise } satisfies Body<"PUT /api/income-tax/section-32/blocks/selling-cost">),
      });
      if (!j.success) return j.error ?? "Could not record what selling cost.";
    } catch (e) {
      return e instanceof Error ? e.message : "Could not record what selling cost.";
    }
    await load();
    return null;
  }

  async function recordRow(blockKey: string, row: string | null) {
    if (!clientId) return;
    setSavingRow(blockKey); setError(null);
    try {
      const j = await request<ApiEnvelope>("/api/income-tax/section-32/blocks/row", {
        method: "PUT",
        body: JSON.stringify({ client_id: clientId, financial_year: fy, block_key: blockKey, itr_schedule_row: row } satisfies Body<"PUT /api/income-tax/section-32/blocks/row">),
      });
      if (!j.success) throw new Error(j.error ?? "Could not record the row.");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not record the row.");
    } finally {
      setSavingRow(null);
    }
  }

  const addBlock = (
    <Button size="sm" onClick={() => setShowAdd(true)} disabled={!clientId}>
      <Plus size={14} className="mr-1" /> Add block
    </Button>
  );

  return (
    <div className={fixedClientId ? "space-y-6" : "p-4 sm:p-6 max-w-ps-data mx-auto space-y-6"}>
      {!fixedClientId && (
      <PageHeader
        back={{ href: "/income-tax", label: "Income Tax" }}
        title={say("Depreciation under §32")}
        subtitle={say("IT Act §32 — per block of assets, at the block's rate. Separate from the Companies Act Schedule II charge the accounts carry.")}
        actions={mayCompute ? addBlock : undefined}
      />
      )}

      <div className="flex flex-wrap gap-3 items-end">
        {!fixedClientId && (
        <div>
          <label className="text-xs text-ps-label">Client</label>
          <div className="mt-1 min-w-[220px]">
            <ClientLookup clients={clients} value={clientId} onChange={setClientId}
                          ariaLabel="Client" placeholder="Select client…" />
          </div>
        </div>
        )}
        <div>
          <label className="block text-xs text-ps-label">Previous year</label>
          <YearPicker value={fy} onChange={setFy} className="mt-1 w-auto" />
        </div>
        {fixedClientId && mayCompute && <div className="ml-auto">{addBlock}</div>}
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      {!clientId ? (
        <div className="bg-white rounded-xl border border-ps-border text-center py-16 shadow-sm">
          <p className="text-sm text-ps-hint">Select a client to see its blocks.</p>
        </div>
      ) : loading ? (
        <TableSkeleton cols={7} rows={3} />
      ) : answer ? (
        <>
          {/* WHETHER THE FIGURE IS SAFE TO USE comes first, not last. An
              incomplete §32 computation looks exactly like a complete one if
              the total is all you show. */}
          {!answer.is_complete && (
            <GapList gaps={answer.statutory_gaps} tone="attention" bulleted
                     title="This computation is not complete." />
          )}

          {/* IT-09 — WHY the additional-depreciation row is what it is.
              Rendered ABOVE the totals rather than beside them, because a
              structural ₹0 with no account of itself is exactly what this
              closes: a CA reading "Additional u/s 32(1)(iia) — ₹0" has no way
              to tell a section that does not apply from a fact nobody
              recorded. Every sentence is the server's. */}
          <div className="bg-ps-surface border border-ps-border rounded-xl px-5 py-4 space-y-2">
            <div className="flex items-start justify-between gap-4 flex-wrap">
              <div>
                <p className="text-sm font-medium text-ps-ink">
                  {say("Additional depreciation under §32(1)(iia)")}
                </p>
                <p className="text-xs text-ps-label mt-0.5">
                  20% of the actual cost of NEW plant and machinery — but only
                  for an assessee engaged in manufacture or production, or in
                  the generation, transmission or distribution of power.
                </p>
              </div>
              {mayCompute && (
              <div className="flex gap-2 shrink-0">
                <Button size="sm" variant="outline" disabled={busy}
                        onClick={() => recordBusiness(true)}>
                  This client is
                </Button>
                <Button size="sm" variant="outline" disabled={busy}
                        onClick={() => recordBusiness(false)}>
                  This client is not
                </Button>
              </div>
              )}
            </div>
            <StatutoryNotes gaps={answer.additional_depreciation.gaps}
                            caveats={answer.additional_depreciation.caveats} />
            {answer.additional_depreciation.reaches_the_assessee
              && answer.additional_depreciation.gaps.length === 0 && (
              <p className="text-xs text-ps-label">
                Mark each eligible addition on the asset register — the section
                reaches an asset only where it also reaches the assessee, and
                both have to be recorded.
              </p>
            )}
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {[
              { label: say("Depreciation under §32"), value: orDash(answer.depreciation_paise), red: false },
              { label: say("Additional under §32(1)(iia)"), value: orDash(answer.additional_depreciation_paise), red: false },
              { label: "Allowable in the bridge", value: orDash(answer.allowance_paise), red: false },
              { label: say("Short-term capital gain under §50"),
                value: orDash(answer.short_term_capital_gain_paise),
                red: !!answer.short_term_capital_gain_paise },
            ].map(s => (
              <Card key={s.label}>
                <CardContent className="pt-4 pb-3">
                  <p className={`text-lg font-bold tabular-nums ${s.red ? "text-state-attention" : "text-ps-ink"}`}>{s.value}</p>
                  <p className="text-xs text-ps-label mt-0.5">{s.label}</p>
                </CardContent>
              </Card>
            ))}
          </div>

          {/* The third proviso to §32(1) (POST-A-114): what the allowance took from last year, what goes to next year, and in tax year
              2026-27 a balance from FY 2025-26 that is a reading, shown both ways and added to nothing. */}
          {((answer.additional_brought_forward_paise ?? 0) > 0 || (answer.additional_carried_forward_paise ?? 0) > 0) && (
            <p className="text-xs text-ps-body">
              {(answer.additional_brought_forward_paise ?? 0) > 0 && (
                <>The allowance includes {formatPaise(answer.additional_brought_forward_paise ?? 0)}{say(" of additional depreciation carried from last year on machines put to use for less than 180 days (third proviso to §32(1)). ")}</>
              )}
              {(answer.additional_carried_forward_paise ?? 0) > 0 && (
                <>{formatPaise(answer.additional_carried_forward_paise ?? 0)}, the other half of this year&apos;s, is carried to next
                  year.</>
              )}
            </p>
          )}
          {answer.additional_brought_forward_transition && (
            <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3 text-xs text-state-attention space-y-1">
              <p className="font-semibold">
                Balance from FY {answer.additional_brought_forward_transition.from_financial_year}:{" "}
                {formatPaise(answer.additional_brought_forward_transition.balance_paise)}, not in the allowance
              </p>
              <p>{answer.additional_brought_forward_transition.sentence}</p>
              <p>
                Without it: {orDash(answer.allowance_paise)}. With it:{" "}
                {orDash(answer.additional_brought_forward_transition.allowance_with_balance_paise)}.
              </p>
            </div>
          )}

          {/* §50 is NOT netted into the allowance, and the screen says so —
              it belongs in the capital-gains schedule, and §74 does not let a
              capital loss relieve business income anyway. */}
          {!!answer.short_term_capital_gain_paise && (
            <p className="text-xs text-ps-label flex items-start gap-1.5">
              <Info size={13} className="shrink-0 mt-0.5" />
              {say("The §50 figure is not part of the depreciation allowance. It is a capital gain or loss and belongs in the capital-gains schedule.")}
            </p>
          )}

          <div className="bg-white rounded-xl border border-ps-border overflow-x-auto shadow-sm">
            <table className="w-full text-xs">
              <thead className="bg-ps-bg text-ps-label">
                <tr>
                  <th className="px-4 py-3 text-left font-semibold">Block</th>
                  <th className="px-3 py-3 text-right font-semibold">Rate</th>
                  <th className="px-3 py-3 text-right font-semibold">Opening WDV</th>
                  <th className="px-3 py-3 text-right font-semibold">Additions (full)</th>
                  <th className="px-3 py-3 text-right font-semibold">Additions (half)</th>
                  <th className="px-3 py-3 text-right font-semibold">Moneys payable</th>
                  <th className="px-3 py-3 text-right font-semibold">Depreciation</th>
                  <th className="px-4 py-3 text-right font-semibold">Closing WDV</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {answer.blocks.length === 0 ? (
                  <tr><td colSpan={8} className="px-4 py-10 text-center text-ps-hint"><div>
                    No blocks recorded for FY {fy}. Add one with its opening written-down
                    value from last year&apos;s return.
                  </div></td></tr>
                ) : answer.blocks.map(b => (
                  <tr key={b.block_key} className="align-top">
                    <td className="px-4 py-3">
                      <p className="font-medium text-ps-ink">{b.block_key}</p>
                      {b.gaps.map((g, i) => (
                        <p key={i} className="text-3xs text-state-attention mt-0.5">{g}</p>
                      ))}
                      {b.asset_left && mayCompute && (
                        <div className="mt-1.5 max-w-[16rem]">
                          <AskYesNo label="Does any asset of this block remain at the year end?" value={b.assets_remain ?? null} disabled={busy}
                            no="No, every asset has gone" onChange={v => recordRemains(b.block_key, v)} />
                          <div className="mt-1.5">
                            <SellingCostAnswer label={`Cost of selling what left ${b.block_key} (₹)`} disabled={busy}
                              recorded={b.transfer_expense_paise ?? null} onSave={paise => recordBlockSellingCost(b.block_key, paise)} />
                          </div>
                        </div>
                      )}
                      {!!b.short_term_capital_gain_paise && (
                        <p className="text-3xs text-state-attention mt-0.5">
                          {say("§50: ")}{b.short_term_capital_gain_paise > 0 ? "short-term capital gain" : "short-term capital loss"}{" "}
                          {formatPaise(Math.abs(b.short_term_capital_gain_paise))} — no depreciation this year.
                        </p>
                      )}
                      {/* POST-A-070. Part A of ITR-3, ITR-5 and ITR-6 (Schedules DPM, DOA and DEP) places a block on a ROW of the
                          return, a nature at a rate, and the block's name and rate do not say which nature. The rows are the
                          server's, read from the Department's schema. A recorded row the form no longer has is kept as an option so
                          the screen never silently drops what a CA recorded. */}
                      {!mayCompute ? (
                        <p className="mt-1.5 text-3xs text-ps-label">
                          Row on the return: {b.itr_schedule_row ? (b.itr_schedule_row_caption ?? b.itr_schedule_row) : "not recorded"}
                        </p>
                      ) : (
                      <label className="block mt-1.5 text-3xs text-ps-label">
                        Row on the return
                        <Select
                          size="sm" className="block mt-0.5 max-w-[16rem] pl-2 py-1 text-3xs w-auto"
                          aria-label={`Row on the return for ${b.block_key}`}
                          value={b.itr_schedule_row ?? ""}
                          disabled={busy}
                          onChange={e => recordRow(b.block_key, e.target.value || null)}
                        >
                          <option value="">Not recorded</option>
                          {b.itr_schedule_row && !itrRows.some(r => r.key === b.itr_schedule_row) && (
                            <option value={b.itr_schedule_row}>{b.itr_schedule_row_caption ?? b.itr_schedule_row}</option>
                          )}
                          {itrRows.map(r => <option key={r.key} value={r.key}>{r.caption}</option>)}
                        </Select>
                      </label>
                      )}
                      {!b.itr_schedule_row && (
                        <p className="text-3xs text-state-attention mt-0.5">
                          Part A of the return cannot place this block until a row is recorded, though its depreciation is in the allowance.
                        </p>
                      )}
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">{b.rate_percent}%</td>
                    <td className="px-3 py-3 text-right tabular-nums">{formatPaise(b.opening_wdv_paise)}</td>
                    <td className="px-3 py-3 text-right tabular-nums">{formatPaise(b.additions_full_rate_paise)}</td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      {formatPaise(b.additions_half_rate_paise)}
                      {b.additions_not_put_to_use_paise > 0 && (
                        <span className="block text-3xs text-ps-hint">
                          {formatPaise(b.additions_not_put_to_use_paise)} not yet put to use
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">{formatPaise(b.deletions_paise)}</td>
                    <td className="px-3 py-3 text-right tabular-nums font-medium">
                      {orDash(b.depreciation_paise)}
                      {(b.additional_depreciation_paise ?? 0) > 0 && (
                        <span className="block text-3xs text-ps-hint">
                          + {formatPaise(b.additional_depreciation_paise ?? 0)}{say(" under §32(1)(iia)")}
                        </span>
                      )}
                      {(b.additional_brought_forward_paise ?? 0) > 0 && (
                        <span className="block text-3xs text-ps-hint">
                          + {formatPaise(b.additional_brought_forward_paise ?? 0)} carried from last year
                        </span>
                      )}
                      {(b.additional_carried_forward_paise ?? 0) > 0 && (
                        <span className="block text-3xs text-ps-hint">
                          {formatPaise(b.additional_carried_forward_paise ?? 0)} carried to next year
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums font-medium">{orDash(b.closing_wdv_paise)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {answer.unclassified_assets.length > 0 && (
            /* Named, not placed. There is no safe default: the wrong block
               charges the wrong rate on the wrong base for the life of the
               asset, and no block silently drops its cost. */
            <div className="bg-white rounded-xl border border-state-attention-border px-5 py-4 space-y-2">
              <p className="text-sm font-medium text-ps-ink">
                {say("Assets not assigned to a §32 block")}
              </p>
              <p className="text-xs text-ps-label">
                {say("§2(11) groups by nature ")}<em>and</em> rate, so the Schedule II category does
                not decide it. Set the block on each asset in the fixed-asset register.
              </p>
              <ul className="space-y-1">
                {answer.unclassified_assets.map(a => (
                  <li key={a.asset_id} className="text-xs text-ps-label">
                    <span className="font-medium">{a.asset_code ?? a.asset_name}</span>
                    {a.asset_category ? ` · ${a.asset_category}` : ""} · {formatPaise(a.purchase_cost_paise)}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      ) : null}

      {showAdd && mayCompute && (
        <AddBlockDialog clientId={clientId} fy={fy} itrRows={itrRows}
                        onClose={() => setShowAdd(false)}
                        onSaved={() => { setShowAdd(false); load(); }} />
      )}
    </div>
  );
}

/** An item of Appendix I, the name its block is recorded under and the row of the return it is declared on. Several items are one block:
 *  computers and books are both plant and machinery at 40 per cent (§2(11)). */
interface AppendixItem { item: string; block: string; rate_percent: number; block_key: string; itr_schedule_row: string }

/** The facts only a CA holds. Everything else about a block — its additions and
 *  its deletions — is derived from the fixed-asset register. */
function AddBlockDialog({ clientId, fy, itrRows, onClose, onSaved }: {
  clientId: string; fy: string; itrRows: ItrRow[]; onClose: () => void; onSaved: () => void;
}) {
  const say = actWords(fy);
  const [blockKey, setBlockKey] = useState("");
  // No rate is assumed (POST-A-634): the CA types it, or picks an Appendix I block below, which fills it to be confirmed.
  const [rate, setRate] = useState("");
  const [appendix, setAppendix] = useState<AppendixItem[] | null>(null);
  const [appendixFailed, setAppendixFailed] = useState(false);
  useEffect(() => {
    let live = true;
    request<ApiEnvelope>("/api/income-tax/section-32/appendix-i")
      .then((j) => {
        const blocks = (j?.success ? (j.data as { blocks?: unknown })?.blocks : null);
        if (live) {
          if (Array.isArray(blocks)) setAppendix(blocks as AppendixItem[]);
          else setAppendixFailed(true);
        }
      })
      .catch(() => { if (live) setAppendixFailed(true); }); // said beside the choice; the block can still be typed
    return () => { live = false; };
  }, []);
  const [openingRs, setOpeningRs] = useState("");
  // Not answered until the CA answers it. It decides the figure only in a year an asset left the block (POST-A-998).
  const [assetsRemain, setAssetsRemain] = useState<"yes" | "no" | "unknown">("unknown");
  const [notes, setNotes] = useState("");
  // POST-A-070. Optional: left unchosen, the field is NOT sent, so adding a block again under a name already recorded keeps the row
  // somebody chose for it.
  const [itrRow, setItrRow] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    if (!blockKey.trim()) { setError("Give the block its class and rate, e.g. Plant and machinery 15%."); return; }
    // A blank is not a nil: a nil opening value allows no depreciation at all, so it is typed (POST-A-998).
    if (!openingRs.trim()) { setError("Enter the opening written-down value from last year's return. Type 0 if the block started this year."); return; }
    const opening = paiseFromRupeeInput(openingRs);
    if (opening === null) {
      setError("Enter the opening written-down value in rupees, e.g. 1250000 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    const ratePercent = Number(rate);
    if (!rate.trim() || !Number.isInteger(ratePercent) || ratePercent < 0 || ratePercent > 100) {
      setError("The rate is a whole per cent from Appendix I — 15 for plant and machinery, 40 for computers.");
      return;
    }
    setSaving(true); setError("");
    try {
      const j = await request<ApiEnvelope>("/api/income-tax/section-32/blocks", {
        method: "PUT",
        body: JSON.stringify({
          client_id: clientId, financial_year: fy, block_key: blockKey.trim(),
          rate_percent: ratePercent, opening_wdv_paise: opening,
          assets_remain: assetsRemain === "unknown" ? null : assetsRemain === "yes",
          notes: notes.trim() || null,
          ...(itrRow ? { itr_schedule_row: itrRow } : {}),
        } satisfies Body<"PUT /api/income-tax/section-32/blocks">),
      });
      if (!j.success) throw new Error(j.error ?? "Could not save the block.");
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save the block.");
    } finally {
      setSaving(false);
    }
  }


  return (
    // The shared dialog (POST-A-130). Its close (Escape, a click beside it, its ×) is held while the block is being saved.
    <Modal title={`${say("Add a §32 block")} — FY ${fy}`} maxWidthClass="max-w-lg" onClose={() => { if (!saving) onClose(); }}
      note={<>
        {say("A block is a group of assets of the same nature carrying the same rate (§2(11)), so its name and its rate are one decision. Its opening written-down value comes off last year's return.")}
      </>}
      footer={<>
        <button disabled={saving} onClick={onClose} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
        <Button size="sm" onClick={save} disabled={saving}>{saving ? "Saving…" : "Save block"}</Button>
      </>}>

        <label className="block text-xs font-medium text-ps-label">
          From Appendix I (optional)
          <Select className="mt-1" value="" disabled={!appendix}
                  onChange={e => {
                    const b = appendix?.[Number(e.target.value)];
                    if (b) { setBlockKey(b.block_key); setRate(String(b.rate_percent)); setItrRow(itrRows.some(r => r.key === b.itr_schedule_row) ? b.itr_schedule_row : ""); }
                  }}>
            <option value="">{appendix ? "Choose an item to fill its block" : appendixFailed ? "The list could not be read; type the block" : "Loading the list…"}</option>
            {(appendix ?? []).map((b, i) => <option key={b.item} value={i}>{b.item}: {b.block} ({b.rate_percent}%)</option>)}
          </Select>
          <span className="block text-3xs text-ps-hint mt-1">
            Fills the block&apos;s name, its rate and its row on the return for you to confirm. Which block an asset belongs to is your
            decision; one the list does not show is typed as its class and rate, like Plant and machinery 45%.
          </span>
        </label>

        <label className="block text-xs font-medium text-ps-label">
          Block
          <Input className="mt-1" value={blockKey} onChange={e => setBlockKey(e.target.value)}
                 placeholder="Plant and machinery 15%" />
        </label>

        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <label className="block text-xs font-medium text-ps-label">
            Rate (%)
            <Input className="mt-1" type="number" min={0} max={100} step={1}
                   value={rate} onChange={e => setRate(e.target.value)} />
            <span className="block text-3xs text-ps-hint mt-1">
              From Appendix I to the Income-tax Rules.
            </span>
          </label>
          <label className="block text-xs font-medium text-ps-label">
            Opening WDV (₹)
            <Input className="mt-1" value={openingRs} onChange={e => setOpeningRs(e.target.value)}
                   placeholder="1250000" />
            <span className="block text-3xs text-ps-hint mt-1">
              Off last year&apos;s return. A zero allows no depreciation at all.
            </span>
          </label>
        </div>

        <label className="block text-xs font-medium text-ps-label">
          Does any asset of this block remain at 31 March?
          <Select className="mt-1" value={assetsRemain}
                  onChange={e => setAssetsRemain(e.target.value as "yes" | "no" | "unknown")}>
            <option value="unknown">Not stated</option>
            <option value="yes">Yes</option>
            <option value="no">No — every asset has gone</option>
          </Select>
          <span className="block text-3xs text-ps-hint mt-1">
            {say("§50 turns an emptied block into a short-term capital loss and allows no depreciation on it. It is asked only in a year an asset of the block was sold.")}
          </span>
        </label>

        <label className="block text-xs font-medium text-ps-label">
          Row on the return (optional)
          <Select className="mt-1" value={itrRow} onChange={e => setItrRow(e.target.value)}>
            <option value="">Not yet</option>
            {itrRows.map(r => <option key={r.key} value={r.key}>{r.caption}</option>)}
          </Select>
          <span className="block text-3xs text-ps-hint mt-1">
            Part A of ITR-3, ITR-5 and ITR-6 places a block on a row of Schedule DPM or DOA, a nature at a rate. The row&apos;s rate must be
            this block&apos;s.
          </span>
        </label>

        <label className="block text-xs font-medium text-ps-label">
          Notes
          <Input className="mt-1" value={notes} onChange={e => setNotes(e.target.value)}
                 placeholder="Optional" />
        </label>

        {error && <Callout tone="problem">{error}</Callout>}
    </Modal>
  );
}

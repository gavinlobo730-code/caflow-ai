"use client";

/**
 * The Disposal tab of a client's Fixed Assets (POST-A-133): a sale or a scrapping, its GST and its profit or loss. Loaded when opened.
 */
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { request } from "@/lib/api";
import { useCallback, useEffect, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import { TableSkeleton } from "@/components/ui/skeleton";
import { todayIstISO } from "@/lib/dates/format";
import { DisposalFigures } from "@/components/fixed-assets/DisposalFigures";
import { DisposalReviewNotice, RecordedDisposals } from "@/components/fixed-assets/RecordedDisposals";
import { days, whyNotYet } from "@/lib/fixedAssets/disposal";
import type { DepreciationToTheSale, DisposalPreview } from "@/lib/fixedAssets/disposal";
import { Callout } from "@/components/ui/callout";
import { objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { usePermissions } from "@/lib/auth/AuthContext";
import type { ApiEnvelope, Asset } from "@/components/fixed-assets/fixedAssetsShared";
import { fmt, grossOf, standsAt } from "@/components/fixed-assets/fixedAssetsShared";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import type { Body } from "@/lib/api/contract";
import { WhichGst } from "@/components/gst/WhichGst";

// ── Disposal Tab ────────────────────────────────────────────────────────────

const RULE_LABEL: Record<string, string> = {
  rule_40_2: "Rule 40(2) — five points a quarter",
  rule_44_6: "Rule 44(6) — pro-rata over sixty months",
  transaction_value_only: "s.18(6) not reached",
};

export function DisposalTab({ clientId }: { clientId: string }) {
  // Every write on this register (add, import the opening register, correct, delete, post or reverse depreciation, dispose) asks
  // `accounting` `write`, a Manager's or a Partner's; the controls were drawn to an Executive, whose `accounting` is read only,
  // and came back refused (POST-A-455).
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayWriteBooks = canDo("accounting", "write");
  const [assets, setAssets] = useState<Asset[]>([]);
  const [loading, setLoading] = useState(true);
  const [disposed, setDisposed] = useState<Asset[]>([]);
  // True when the LAST load failed rather than genuinely finding no disposable
  // assets — otherwise a failed load reads as "No active assets" (M17).
  const [loadFailed, setLoadFailed] = useState(false);
  const [selected, setSelected] = useState<Asset | null>(null);
  const [proceeds, setProceeds] = useState("");
  // How it left is on no record: a scrapped asset was stored as sold because nothing asked (POST-A-998).
  const [how, setHow] = useState("");
  // One parse, shared by the gain/loss shown on screen and the payload sent —
  // so the figure the CA reads before confirming is the one that is posted.
  const proceedsPaise = paiseFromRupeeInput(proceeds || "0");
  const [disposalDate, setDisposalDate] = useState(todayIstISO());
  const [disposing, setDisposing] = useState(false);
  const [error, setError] = useState("");
  // Text that is not a date reads as blank to the form (frontend_ux-19).
  const dates = useDateProblems();
  // Whether the day of the sale is charged depreciation: Schedule II Part C Note 2 runs it "up to the date" of the sale and does not say whether
  // that day is one of the days, so the CA does, where it changes the figure. A new asset or a new date is a new question.
  const [dayCounted, setDayCounted] = useState<boolean | null>(null);
  useEffect(() => { setDayCounted(null); }, [selected, disposalDate]);
  // What the disposal charged for the month of the sale, or took back, said once it is posted.
  const [lastDisposal, setLastDisposal] = useState<{ asset: string; gainLoss: number; toTheSale: DepreciationToTheSale | null } | null>(null);
  // THE GST TREATMENT, WHICH THE CA STATES (FA-08b). A sale of a capital asset
  // is a supply and the disposal journal posted no tax line at all, so the tax
  // was never declared and nothing prompted the CA to raise a separate
  // invoice. None of these three is inferred: whether a disposal is a supply
  // turns on facts no ledger holds (a scrapping for nothing, a transfer whose
  // treatment turns on Schedule I), the rate on the sale is not necessarily
  // the rate the asset was bought at, and an asset bought locally may be sold
  // across a state border.
  const [isSupply, setIsSupply] = useState<"" | "yes" | "no">("");
  const [gstRateBps, setGstRateBps] = useState("");
  const [interstate, setInterstate] = useState<boolean | null>(null);
  // What the server says this disposal would cost, BEFORE confirming — the
  // s.18(6) working included. Fetched rather than derived: the reduced-credit
  // limb is a statutory calculation and CLAUDE.md keeps those in apps/api.
  const [preview, setPreview] = useState<DisposalPreview | null>(null);
  const [previewFailed, setPreviewFailed] = useState(false);

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") { setLoading(false); return; }
    setLoading(true);
    try {
      // The whole register, split here: what can be sold, and the sales on record that can be taken back.
      const j = await request<ApiEnvelope<Asset[]>>(`/api/fixed-assets?client_id=${clientId}&include_disposed=true`);
      if (!j.success) throw new Error(j.error ?? "Failed to load");
      setAssets((j.data ?? []).filter((a) => !a.is_disposed));
      setDisposed((j.data ?? []).filter((a) => a.is_disposed));
      setLoadFailed(false);
    } catch {
      setAssets([]); setDisposed([]); setLoadFailed(true);
    } finally {
      // In a finally rather than after the catch: a throw from inside the catch
      // (or a `return` added inside the try later) would skip a trailing call
      // and leave this tab as a permanent skeleton.
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  // The most recently FIRED preview request (incremented once the debounce
  // below has actually elapsed and a fetch is about to go out, not once per
  // keystroke). `clearTimeout` in the cleanup only cancels a timer that has
  // not fired YET — it cannot cancel a fetch already in flight, so typing
  // proceeds, then picking "yes" for is_supply, then picking a GST rate, each
  // more than 400ms apart, can leave the FIRST (GST-less) request still
  // pending when the LAST (GST-inclusive) one's response comes back. Network
  // timing is not FIFO, so the earlier, wrong answer can land after the
  // later, right one and silently overwrite it — the P&L panel showing a
  // no-GST loss when GST was in fact selected. Only the request that is
  // STILL the latest by the time it resolves may write `preview`.
  const latestPreviewRequest = useRef(0);

  // Debounced so typing an amount does not fire a request per keystroke. The
  // preview WRITES NOTHING — it is the same computation the disposal runs,
  // from the same module, so what is shown here is what gets posted.
  useEffect(() => {
    if (!selected) { setPreview(null); return; }
    const id = window.setTimeout(async () => {
      const requestId = ++latestPreviewRequest.current;
      const q = new URLSearchParams({
        proceeds_paise: String(proceedsPaise ?? 0),
        disposal_date: disposalDate,
        ...(interstate === null ? {} : { is_interstate: String(interstate) }),
      });
      if (gstRateBps) q.set("gst_rate_bps", gstRateBps);
      if (isSupply) q.set("is_supply", isSupply === "yes" ? "true" : "false");
      try {
        const j = await request<ApiEnvelope<DisposalPreview>>(
          `/api/fixed-assets/${selected.id}/disposal-preview?${q.toString()}`);
        // A newer request has since fired — this answer is for terms the
        // form no longer shows, and applying it would overwrite a preview
        // computed on what the CA actually has entered now.
        if (latestPreviewRequest.current !== requestId) return;
        const answer = j.success ? (objectWithLists<DisposalPreview>(j.data, "depreciation_months_outstanding") ?? null) : null;
        setPreview(answer);
        setPreviewFailed(answer === null);
      } catch {
        // A failed preview says so and shows no figure: the days up to the sale are the server's to work out, and it asks for the choice itself.
        if (latestPreviewRequest.current !== requestId) return;
        setPreview(null);
        setPreviewFailed(true);
      }
    }, 400);
    return () => window.clearTimeout(id);
  }, [selected, proceedsPaise, disposalDate, gstRateBps, interstate, isSupply]);

  async function dispose() {
    if (!selected) return;
    if (dates.first) { dates.refuseWith(setError, undefined, ""); return; }
    if (proceedsPaise === null) {
      setError("Sale proceeds must be an amount in rupees, e.g. 125000 or "
               + "125000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    if (!how) { setError("Say how the asset left: sold, scrapped or written off."); return; }
    const why = whyNotYet(preview, dayCounted);
    if (why) { setError(why); return; }
    setDisposing(true); setError("");
    try {
      // A refusal is a SENTENCE, and FastAPI puts it in `detail` — a 422 body
      // has no `error` key, so `j.error ?? "Failed"` showed the CA the word
      // "Failed" where the server had named the months of depreciation still
      // to post. `request` throws with errorMessage(res), which reads either
      // shape, so the non-2xx case is handled before this line.
      const j = await request<ApiEnvelope<{
        gain_loss_paise: number;
        depreciation_to_the_sale: DepreciationToTheSale | null;
      }>>(`/api/fixed-assets/${selected.id}/dispose`, {
        method: "PATCH",
        body: JSON.stringify({
          disposal_type:         how,
          disposal_date:         disposalDate,
          sale_proceeds_paise:   proceedsPaise as number,
          // Sent as null where the CA has not said, which the server names as
          // a gap. Defaulting either way would decide a statutory question by
          // omission.
          is_supply:             isSupply === "" ? null : isSupply === "yes",
          gst_rate_bps:          gstRateBps ? Number(gstRateBps) : null,
          is_interstate:         interstate ?? undefined,
          disposal_day_counted:  dayCounted,
        } satisfies Body<"PATCH /api/fixed-assets/{asset_id}/dispose">),
      });
      if (!j.success) throw new Error(j.error ?? "Failed");
      setLastDisposal({
        asset: `${selected.asset_code} ${selected.asset_name}`.trim(),
        gainLoss: Number(j.data?.gain_loss_paise ?? 0),
        toTheSale: j.data?.depreciation_to_the_sale ?? null,
      });
      setSelected(null); setProceeds(""); setHow(""); setGstRateBps(""); setIsSupply("");
      setInterstate(null); setPreview(null); await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to dispose asset");
    }
    setDisposing(false);
  }

  const list = useList(assets, {
    asset: (a) => a.asset_name,
    cost: grossOf,
    accumulated: (a) => grossOf(a) - standsAt(a),
    wdv: standsAt,
  });
  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {lastDisposal && (
        <div className="bg-white border border-ps-border rounded-xl px-4 py-3 space-y-1 shadow-sm">
          <p className="text-xs font-semibold text-ps-ink">
            {lastDisposal.asset} disposed —{" "}
            {lastDisposal.gainLoss >= 0 ? "gain" : "loss"}{" "}
            {fmt(Math.abs(lastDisposal.gainLoss))}
          </p>
          {lastDisposal.toTheSale && lastDisposal.toTheSale.adjustment_paise !== 0 && (
            <p className="text-2xs text-ps-label">
              {lastDisposal.toTheSale.adjustment_paise > 0
                ? `${fmt(lastDisposal.toTheSale.adjustment_paise)} of depreciation was charged for ${days(lastDisposal.toTheSale.days)} of the month up to the sale.`
                : `${fmt(-lastDisposal.toTheSale.adjustment_paise)} of depreciation charged for days after the sale was taken back.`}
            </p>
          )}
        </div>
      )}
      {permissionsRead && !mayWriteBooks && (
        <p className="text-xs text-ps-label">
          Recording a disposal needs write access to the books, so the Dispose button is not shown to you. The assets below are listed to read.
        </p>
      )}
      {mayWriteBooks && <DisposalReviewNotice />}

      {loading ? (
        <TableSkeleton cols={5} rows={3} />
      ) : loadFailed ? (
        <div className="bg-white rounded-xl border border-ps-border text-center py-12 space-y-3 shadow-sm">
          <p className="text-sm text-state-problem font-medium">Couldn&apos;t load assets — the request failed or timed out.</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      ) : assets.length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border text-center py-12 shadow-sm">
          <p className="text-sm text-ps-label">No active assets available for disposal.</p>
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <ListSearch list={list} label="Search the assets to dispose of" of={clientId} />
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                <SortTh list={list} by="asset" className="px-4 py-3 text-left font-semibold">Asset</SortTh>
                <SortTh list={list} by="cost" className="px-3 py-3 text-right font-semibold">Cost</SortTh>
                <SortTh list={list} by="accumulated" className="px-3 py-3 text-right font-semibold">Accum Depn</SortTh>
                <SortTh list={list} by="wdv" className="px-3 py-3 text-right font-semibold">WDV</SortTh>
                <th className="px-3 py-3 text-left font-semibold">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((a) => (
                <tr key={a.id} className={`hover:bg-ps-bg ${selected?.id === a.id ? "bg-state-problem-surface" : ""}`}>
                  <td className="px-4 py-2.5 font-medium text-ps-ink">{a.asset_name}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(grossOf(a))}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-state-attention">{fmt(grossOf(a) - standsAt(a))}</td>
                  <td className="px-3 py-2.5 text-right font-mono font-semibold text-ps-ink">
                    {fmt(standsAt(a))}
                  </td>
                  <td className="px-3 py-2.5">
                    {mayWriteBooks && (
                      <button
                        onClick={() => setSelected(selected?.id === a.id ? null : a)}
                        className="text-xs text-state-problem hover:underline flex items-center gap-1"
                      >
                        <Trash2 size={11} /> Dispose
                      </button>
                    )}
                  </td>
                </tr>
              ))}

              <NoMatchRow list={list} span={5} />
            </tbody>
          </table>
        </div>
      )}

      {selected && mayWriteBooks && (
        <div className="bg-white rounded-xl border border-state-problem-border px-5 py-5 space-y-4">
          <p className="text-xs font-semibold text-ps-ink">Dispose: {selected.asset_name}</p>
          {error && <Callout tone="problem">{error}</Callout>}
          <div className="grid grid-cols-2 gap-4 max-sm:grid-cols-1">
            <Field label="Disposal Date">
              <DateInput size="sm" value={disposalDate} onChange={setDisposalDate} onStateChange={dates.watch("disposalDate", "Disposal date")} aria-label="Disposal date" />
            </Field>
            <Field label="How it left">
              <Select value={how} onChange={(e) => setHow(e.target.value)}>
                <option value="">Choose</option>
                <option value="Sale">Sold</option><option value="Scrapped">Scrapped</option><option value="Written Off">Written off</option>
              </Select>
            </Field>
            <Field label="Sale Proceeds (₹)">
              <Input type="number" size="sm" value={proceeds} onChange={e => setProceeds(e.target.value)} placeholder="0" />
            </Field>
          </div>
          {/* THE GST TREATMENT. All three are STATED — see the state above for
              why none of them can be inferred from the register. */}
          <div className="grid grid-cols-3 gap-4 max-sm:grid-cols-1">
            <Field label="Is this a supply?">
              <Select size="sm" value={isSupply}
                      onChange={e => setIsSupply(e.target.value as "" | "yes" | "no")}>
                <option value="">Not stated</option>
                <option value="yes">Yes — sold for consideration</option>
                <option value="no">No — scrapped / written off</option>
              </Select>
            </Field>
            <Field label="GST on the sale">
              <Select size="sm" value={gstRateBps} disabled={isSupply === "no"}
                      onChange={e => setGstRateBps(e.target.value)}>
                <option value="">Not stated</option>
                <option value="0">No GST</option>
                {[["300", "3%"], ["500", "5%"], ["1200", "12%"], ["1800", "18%"], ["2800", "28%"], ["4000", "40%"]].map(([bps, label]) => <option key={bps} value={bps}>{label}</option>)}
              </Select>
            </Field>
            <Field label="Where the buyer is">
              <WhichGst label="Where the buyer is" value={interstate} disabled={!gstRateBps || gstRateBps === "0"} onChange={setInterstate} className="w-full"
                ask="Not stated" yes="Another State (IGST)" no="The same State (CGST and SGST)" />
            </Field>
          </div>
          <p className="text-2xs text-ps-hint -mt-2">
            Sale proceeds are the amount the buyer paid, GST included. The tax is
            worked out of it, so the P&amp;L below is measured on the value net of tax.
          </p>
          <DisposalFigures preview={preview} failed={previewFailed} proceedsPaise={proceedsPaise} dayCounted={dayCounted}
                           onChoose={(counted) => { setDayCounted(counted); setError(""); }} />

          {/* CGST Act s.18(6) — the HIGHER of the credit taken on the asset,
              reduced for the time it was held, and the tax on the transaction
              value. BOTH readings of the reduction rule are shown and neither
              is chosen: Rule 40(2) and Rule 44(6) give different figures,
              neither could be read against the Rules, and this is a sum the CA
              pays over. The server computes all of it; nothing here derives a
              rupee. */}
          {preview?.section_18_6?.applies && (
            <div className="rounded-lg border border-brand-light bg-brand-surface px-4 py-3 text-xs space-y-2">
              <p className="font-semibold text-ps-ink">
                CGST Act s.18(6) — the higher of the reduced credit and the tax on the sale
              </p>
              {preview.section_18_6.credit_taken.total_paise > 0 && (
                <div className="flex justify-between text-ps-ink">
                  <span>Input tax credit taken on this asset</span>
                  <span className="font-mono">{fmt(preview.section_18_6.credit_taken.total_paise)}</span>
                </div>
              )}
              <div className="ps-table-scroll"><table className="w-full text-2xs text-ps-ink">
                <tbody>
                  {preview.section_18_6.readings.map(r => (
                    <tr key={r.reading} className="align-top">
                      <td className="py-0.5 pr-2">{RULE_LABEL[r.reading] ?? r.reading}</td>
                      <td className="py-0.5 pr-2 text-brand">{r.working}</td>
                      <td className="py-0.5 text-right font-mono">
                        {fmt(r.amount_payable.total_paise)}
                        <span className="ml-1 text-brand">
                          ({r.basis === "reduced_credit" ? "reduced credit" : "tax on the sale"})
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
              {!preview.section_18_6.readings_agree && (
                <p className="text-2xs text-brand border-t border-brand-light pt-1">
                  The two readings differ. The disposal posts the tax on the
                  transaction value only; the excess under whichever reading you
                  follow is raised separately.
                </p>
              )}
              {preview.section_18_6.caveats.map((c, i) => (
                <p key={i} className="text-2xs text-brand">{c}</p>
              ))}
              {preview.section_18_6.gaps.map((g, i) => (
                <p key={i} className="text-2xs text-state-attention">{g}</p>
              ))}
            </div>
          )}
          <div className="flex gap-3">
            <button onClick={() => {
              setSelected(null); setProceeds(""); setHow(""); setGstRateBps("");
              setIsSupply(""); setInterstate(null); setPreview(null);
            }} className="flex-1 py-2 rounded-lg border border-ps-border text-xs text-ps-label">Cancel</button>
            <Button variant="plain" size="none" onClick={dispose} disabled={disposing} className="flex-1 py-2 rounded-lg bg-state-problem text-white text-xs font-medium hover:bg-state-problem/90 disabled:opacity-50">
              {disposing ? "Processing…" : "Confirm Disposal"}
            </Button>
          </div>
        </div>
      )}
      {!selected && <RecordedDisposals rows={disposed} mayWrite={mayWriteBooks} onTakenBack={load} />}
    </div>
  );
}

/** Its own copy, as CwipTab has one: the rule that every box has a name reads the label around the box in the file that draws it. */
function Field({ label, children, group }: { label: string; children: React.ReactNode; group?: boolean }) {
  const text = <span className="block text-2xs font-medium text-ps-label">{label}</span>;
  if (group) return <div role="group" aria-label={label} className="space-y-1">{text}{children}</div>;
  return <label className="block space-y-1">{text}{children}</label>;
}

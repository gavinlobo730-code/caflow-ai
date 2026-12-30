"use client";

/**
 * THE REFUND OF UNUSED CREDIT, ON THE GSTR-3B SCREEN (POST-C-039; CGST s.54(3), Rule 89(4) and (5)): for exports, for supplies to a SEZ, and for a
 * client whose inputs are taxed higher than its sales. The server works it out from the books and the saved returns; the boxes here are what only the CA
 * knows (the shipping bill's lower value, the credit on capital goods and on earlier services, which rates are inverted). Nothing is stored, posted or filed.
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/field";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import { api, type RefundAsk, type RefundWorking } from "@/lib/api";
import { formatPaise } from "@/lib/money/format";
import { formatDate } from "@/lib/dates/format";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { ratePercentText } from "@/lib/sales/lateInterest";

const HEADS = [["igst", "IGST"], ["cgst", "CGST"], ["sgst", "SGST/UTGST"], ["cess", "Cess"]] as const;
type Head = (typeof HEADS)[number][0];
const CLAIMS = [
  ["exports", "Exports made without paying tax"],
  ["sez", "Supplies to a SEZ made without paying tax"],
  ["inverted", "Inputs taxed at a higher rate than the sales"],
] as const;
const NOTHING_TYPED: Record<Head, string> = { igst: "", cgst: "", sgst: "", cess: "" };

export function RefundPanel({ clientId, month, gstin }: { clientId: string; month: string; gstin?: string }) {
  const [open, setOpen] = useState(false);
  const [claim, setClaim] = useState<RefundAsk["claim"]>("exports");
  const [from, setFrom] = useState(month);
  const [to, setTo] = useState(month);
  const [takeOff, setTakeOff] = useState("");
  const [notClaimed, setNotClaimed] = useState("");
  const [capital, setCapital] = useState(NOTHING_TYPED);
  const [services, setServices] = useState(NOTHING_TYPED);
  const [share, setShare] = useState(NOTHING_TYPED);
  // The server says whether the claim reaches a month the capital goods' share counts for; asked again when the months change.
  const [shareCounts, setShareCounts] = useState(false);
  const [rates, setRates] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // What was asked is kept with what came back, so the file is always the working on the screen.
  const [shown, setShown] = useState<{ ask: RefundAsk; working: RefundWorking } | null>(null);

  function monthsChanged(set: () => void) {
    changed(set);
    setShareCounts(false);
    setShare(NOTHING_TYPED);
  }

  /** The four boxes of one fieldset as paise, a blank one left out; or null, having said which one is not an amount. */
  function amounts(typed: Record<Head, string>, on: string): Partial<Record<Head, number>> | null {
    const figures: Partial<Record<Head, number>> = {};
    for (const [head, label] of HEADS) {
      if (!typed[head].trim()) continue;
      const paise = paiseFromRupeeInput(typed[head]);
      if (paise === null || paise < 0) { setError(`The ${label} on ${on} is not an amount.`); return null; }
      figures[head] = paise;
    }
    return figures;
  }

  function changed(set: () => void) {
    set();
    setShown(null);
    setError(null);
  }

  async function workOut(chosen: number[] = rates) {
    setError(null);
    const off = paiseFromRupeeInput(takeOff);
    if (off === null || off < 0) { setError("The amount to take off is not an amount."); return; }
    const out = paiseFromRupeeInput(notClaimed);
    if (out === null || out < 0) { setError("The value of goods not claimed for is not an amount."); return; }
    const onCapital = amounts(capital, "capital goods");
    const onServices = onCapital && (claim === "inverted" ? amounts(services, "services") : {});
    const theShare = onServices && (shareCounts ? amounts(share, "the part of capital goods that counts") : {});
    if (!onCapital || !onServices || !theShare) return;
    const ask: RefundAsk = {
      client_id: clientId, claim, from_month: from, to_month: to, gstin, take_off_goods_paise: claim === "exports" ? off : 0,
      not_claimed_goods_paise: claim === "inverted" ? 0 : out,
      capital_goods: onCapital, services: onServices, capital_share: theShare, rates_bps: claim === "inverted" ? chosen : [],
    };
    setBusy(true);
    try {
      const res = await api.gstRefund.working(ask);
      setShown({ ask, working: res.data });
      if (res.data?.result) setShareCounts(res.data.result.capital_goods_count);
    } catch (e) {
      setShown(null);
      setError(e instanceof Error ? e.message : "The refund could not be worked out.");
    } finally {
      setBusy(false);
    }
  }

  const result = shown?.working?.result ?? null;

  return (
    <section aria-label="Refund of unused credit" className="rounded-xl border border-ps-border bg-white shadow-sm p-4 space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm font-semibold text-ps-ink">Refund of unused credit</p>
          <p className="text-xs text-ps-label mt-0.5">
            For exports, supplies to a SEZ, and sales taxed lower than their inputs (section 54(3), Rule 89). It is a working for Form RFD-01, which you
            file on the portal.
          </p>
        </div>
        <Button size="sm" variant="outline" aria-expanded={open} onClick={() => setOpen((o) => !o)}>{open ? "Close" : "Work out a refund"}</Button>
      </div>
      {open && (
        <>
          <div className="grid gap-3 sm:grid-cols-3 text-xs text-ps-body">
            <label className="flex flex-col gap-1">What the refund is for
              <Select value={claim} className="pl-2 py-1.5" onChange={(e) => changed(() => { setClaim(e.target.value as RefundAsk["claim"]); setRates([]); })}>
                {CLAIMS.map(([value, words]) => <option key={value} value={value}>{words}</option>)}
              </Select>
            </label>
            <label className="flex flex-col gap-1">First month
              <Input type="month" value={from} className="px-2 py-1.5" onChange={(e) => monthsChanged(() => setFrom(e.target.value))} />
            </label>
            <label className="flex flex-col gap-1">Last month
              <Input type="month" value={to} className="px-2 py-1.5" onChange={(e) => monthsChanged(() => setTo(e.target.value))} />
            </label>
            {claim === "exports" && (
              <label className="flex flex-col gap-1">Take off the exported goods (₹)
                <Input inputMode="decimal" value={takeOff} className="text-right px-2 py-1.5" aria-describedby="refund-take-off"
                  onChange={(e) => changed(() => setTakeOff(e.target.value))} />
                <span id="refund-take-off" className="text-ps-label">Where the shipping bill&apos;s FOB value is lower than the invoice.</span>
              </label>
            )}
            {claim !== "inverted" && (
              <label className="flex flex-col gap-1">Goods not claimed for (₹)
                <Input inputMode="decimal" value={notClaimed} className="text-right px-2 py-1.5" aria-describedby="refund-not-claimed"
                  onChange={(e) => changed(() => setNotClaimed(e.target.value))} />
                <span id="refund-not-claimed" className="text-ps-label">Goods that bear export duty, or sent with drawback of central tax.</span>
              </label>
            )}
          </div>
          <HeadBoxes legend="Credit on capital goods in these months (₹). Leave all four blank to use what the bills say." on="capital goods" typed={capital}
            onType={(head, text) => changed(() => setCapital((c) => ({ ...c, [head]: text })))} />
          {claim === "inverted" && (
            <HeadBoxes legend="Credit on services from before 1 November 2026 (₹). It does not count in this claim. Leave all four blank to use what the bills say."
              on="services" typed={services} onType={(head, text) => changed(() => setServices((c) => ({ ...c, [head]: text })))} />
          )}
          {shareCounts && (
            <HeadBoxes legend="Part of the credit on capital goods that counts from April 2027 (₹). Leave all blank to use what the bills say."
              on="the part of capital goods that counts" typed={share} noCess onType={(head, text) => changed(() => setShare((c) => ({ ...c, [head]: text })))} />
          )}
          <Button onClick={() => void workOut()} disabled={busy || !from || !to}>{busy ? "Working…" : "Work it out"}</Button>
          {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
          {shown && claim === "inverted" && (
            <RateChoice working={shown.working} chosen={rates} busy={busy}
              onChange={(next) => { setRates(next); void workOut(next); }} />
          )}
          {shown && result && <Result working={shown.working} result={result} clientId={clientId} ask={shown.ask} />}
        </>
      )}
    </section>
  );
}

/** One figure for each tax. All of them left blank is "use what the bills say"; the server reads a blank one beside a typed one as nothing. */
function HeadBoxes({ legend, on, typed, noCess = false, onType }: {
  legend: string; on: string; typed: Record<Head, string>; noCess?: boolean; onType: (head: Head, text: string) => void;
}) {
  return (
    <fieldset className="text-xs text-ps-body">
      <legend className="mb-1">{legend}</legend>
      <div className="grid gap-3 sm:grid-cols-4">
        {HEADS.filter(([head]) => !(noCess && head === "cess")).map(([head, label]) => (
          <label key={head} className="flex flex-col gap-1">{label}
            <Input inputMode="decimal" value={typed[head]} aria-label={`${label} on ${on}`} className="text-right px-2 py-1.5" onChange={(e) => onType(head, e.target.value)} />
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** Which rates of sale are lower than the inputs' is the CA's to say; the books only list the rates sold at. */
function RateChoice({ working, chosen, busy, onChange }: {
  working: RefundWorking; chosen: number[]; busy: boolean; onChange: (rates: number[]) => void;
}) {
  if (working.rates.length === 0) return <p className="text-xs text-ps-label">The books hold no taxable sales in these months.</p>;
  return (
    <fieldset className="text-xs text-ps-body space-y-1" disabled={busy}>
      <legend className="font-medium text-ps-ink">Tick the rates that are lower than the rate on the inputs</legend>
      {working.rates.map((r) => (
        <label key={r.rate_bps} className="flex items-center gap-2">
          <input type="checkbox" checked={chosen.includes(r.rate_bps)}
            onChange={(e) => onChange(e.target.checked ? [...chosen, r.rate_bps] : chosen.filter((x) => x !== r.rate_bps))} />
          <span>{ratePercentText(r.rate_bps)}%: sales of {formatPaise(r.taxable_paise)}, tax {formatPaise(r.tax_paise)}</span>
        </label>
      ))}
    </fieldset>
  );
}

function Result({ working, result, clientId, ask }: {
  working: RefundWorking; result: NonNullable<RefundWorking["result"]>; clientId: string; ask: RefundAsk;
}) {
  const inverted = working.claim === "inverted";
  const lines: [string, number, boolean?][] = [
    ["Turnover claimed for", result.claimed_goods_paise + result.claimed_services_paise],
    ["Adjusted total turnover", result.adjusted_total_paise],
    ["Net credit that counts", result.net_itc_total_paise],
    ...(inverted ? [["Its share of the credit", result.before_tax_payable_paise ?? 0], ["Less: tax payable on those sales", -(result.tax_payable_paise ?? 0)]] as [string, number][] : []),
    ["The most that can be claimed", result.refund_paise, true],
  ];
  return (
    <div className="space-y-3 text-xs">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="text-sm text-ps-ink">
          For {working.period_words}: at most <span className="font-semibold tabular-nums">{formatPaise(result.refund_paise)}</span>
          {working.apply_by?.day && <>, to be applied for by {formatDate(working.apply_by.day)}</>}.
        </p>
        <ReportExportButtons clientId={clientId} formats={["pdf", "xlsx"]} noun="working" download={(format) => api.gstRefund.file(ask, format)} />
      </div>
      {working.apply_by?.why && <p className="text-ps-label">{working.apply_by.why}</p>}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="overflow-x-auto">
          <table className="w-full"><caption className="sr-only">How the refund is worked out</caption>
            <tbody>
              {lines.map(([words, paise, total]) => (
                <tr key={words} className={total ? "border-t border-ps-border font-semibold text-ps-ink" : "text-ps-body"}>
                  <th scope="row" className="py-1 pr-2 text-left font-[inherit]">{words}</th>
                  <td className="py-1 pl-2 text-right tabular-nums">{formatPaise(paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-[26rem] w-full">
            <thead className="bg-ps-bg"><tr className="text-ps-label"><th className="py-1 pr-2 text-left font-medium">Credit</th>
              {HEADS.map(([h, label]) => <th key={h} className="py-1 px-2 text-right font-medium">{label}</th>)}</tr></thead>
            <tbody>
              {([["Table 4(C) of the returns", result.credit_4c], ["Less: on capital goods", result.capital_goods],
                 ...(result.services_apply ? [["Less: on services before 1 Nov 2026", result.services]] : []),
                 ...(result.capital_goods_count ? [["Add: capital goods' part for these months", result.capital_share]] : []), ["Counts", result.net_itc],
                 ...(inverted ? [] : [["Refund", result.refund_by_head]])] as [string, Record<Head, number>][]).map(([words, of]) => (
                <tr key={words} className="text-ps-body">
                  <td className="py-1 pr-2">{words}</td>
                  {HEADS.map(([h]) => <td key={h} className="py-1 px-2 text-right tabular-nums">{formatPaise(of[h] ?? 0)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {!inverted && (
        <p className="text-ps-body">
          Rests on {working.goods.length} {working.goods.length === 1 ? "document" : "documents"} for goods and {working.payments.length}{" "}
          {working.payments.length === 1 ? "payment" : "payments"} for services. The PDF and the Excel file list each one.
        </p>
      )}
      <div>
        <p className="font-medium text-ps-ink">Check before you claim</p>
        <ul className="list-disc pl-4 text-ps-label space-y-0.5">{working.to_check.map((t) => <li key={t}>{t}</li>)}</ul>
      </div>
    </div>
  );
}

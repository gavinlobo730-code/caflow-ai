"use client";

/**
 * Goods that had arrived by a day and were not billed by it, and what the books hold for that day (POST-B-210).
 *
 * THE SCREEN DECIDES NOTHING. What arrived, what is unbilled, each value, where it goes and every sentence are the server's (`services/goods_accrual_service.py`).
 * What a person types here is only what no paper holds: the price of a delivery nobody ordered, a currency's rate that day, and the ledger of what is not stock.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AccountLookup } from "@/components/lookups/AccountLookup";
import { Button } from "@/components/ui/button";
import { Callout, GapList } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { TableSkeleton } from "@/components/ui/skeleton";
import { api, type NotBilledAsked, type NotBilledRead, type NotBilledRow } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { monthEndsPassed } from "@/lib/dates/periods";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

interface Typed { prices: Record<string, string>; accounts: Record<string, string>; rates: Record<string, string> }
const NOTHING: Typed = { prices: {}, accounts: {}, rates: {} };

/** What the server was told before, put back in the boxes it was typed into. */
function typedOf(read: NotBilledRead): Typed {
  return {
    prices: Object.fromEntries(read.rows.filter((r) => !r.ordered && r.rate_paise !== null).map((r) => [r.key, rupeeInputFromPaise(r.rate_paise ?? 0)])),
    accounts: Object.fromEntries(read.rows.flatMap((r) => r.parts.filter((p) => p.goes_to === "cost" && p.account_id).map((p) => [r.key, p.account_id ?? ""]))),
    rates: Object.fromEntries(read.rows.filter((r) => r.exchange_rate).map((r) => [r.currency, r.exchange_rate ?? ""])),
  };
}

/** `openRun` is the run an entry in the ledger names: its own day opens. */
export function GoodsNotBilled({ clientId, canRecord, openRun }: { clientId: string; canRecord: boolean; openRun: string | null }) {
  const [day, setDay] = useState(() => monthEndsPassed(1)[0] ?? "");
  const [asAt, setAsAt] = useState(day);
  const [read, setRead] = useState<NotBilledRead | null>(null);
  const [typed, setTyped] = useState<Typed>(NOTHING);
  const [stale, setStale] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const { flight, pending } = useSingleFlight();
  const dates = useDateProblems();

  const take = useCallback((data: unknown, error?: string | null) => {
    const got = objectWithLists<NotBilledRead>(data, "rows", "gaps", "notes", "currencies", "days", "ledgers");
    if (!got) throw new Error(error ?? "What had arrived could not be read.");
    setRead(got);
    setTyped(typedOf(got));
    setStale(false);
    return got;
  }, []);

  const open = useCallback(async (day: string) => {
    setRead(null);
    setProblem(null);
    setSaid(null);
    if (!day) return;
    try {
      const res = await api.purchaseCycle.notBilled(clientId, { as_at: day, answers: [], rates: {} });
      take(res.success ? res.data : null, res.error);
    } catch (e) {
      setProblem(failureSentence(e, "What had arrived could not be read.", "read"));
    }
  }, [clientId, take]);
  useEffect(() => { void open(asAt); }, [open, asAt]);

  const opened = useRef<string | null>(null);
  useEffect(() => {
    if (!openRun || !read || opened.current === openRun) return;
    opened.current = openRun;
    const its = read.days.find((d) => arrayOrEmpty<string>(d.runs).includes(openRun));
    if (its) { setDay(its.as_at); setAsAt(its.as_at); }
  }, [openRun, read]);

  /** A day that cannot be read leaves the last figure on the screen, with its own day beside it; recording is refused until the box is right. */
  function chooseDay(next: string) { setDay(next); if (next) setAsAt(next); }

  const asked = useMemo((): NotBilledAsked => ({
    as_at: asAt,
    answers: (read?.rows ?? []).flatMap((r) => {
      const price = (typed.prices[r.key] ?? "").trim() ? paiseFromRupeeInput(typed.prices[r.key]) : null;
      const account = typed.accounts[r.key] || null;
      return price === null && !account ? [] : [{ key: r.key, rate_paise: price, account_id: account }];
    }),
    rates: Object.fromEntries(Object.entries(typed.rates).map(([k, v]) => [k, v.trim()] as const).filter(([, v]) => v)),
  }), [asAt, read, typed]);

  function edit(part: Partial<Typed>) { setTyped((t) => ({ ...t, ...part })); setStale(true); setSaid(null); }

  async function send(ask: () => Promise<{ success: boolean; data?: NotBilledRead | null; error?: string | null }>, failed: string, doing: "read" | "write") {
    setProblem(null);
    setSaid(null);
    if (dates.first) { dates.refuseWith(setProblem); return; }
    if (!day) { setProblem("As at: give the day."); return; }
    const unread = unreadableBoxesSentence((read?.rows ?? []).filter((r) => !r.ordered).map((r): TypedBox => [`The price of ${r.description}`, typed.prices[r.key] ?? ""]));
    if (unread) { setProblem(unread); return; }
    const bad = Object.entries(asked.rates).find(([, v]) => !/^\d+(\.\d+)?$/.test(v));
    if (bad) { setProblem(`The rate of ${bad[0]} is not a number that can be read.`); return; }
    try {
      const res = await ask();
      const got = take(res.success ? res.data : null, res.error ?? failed);
      if (got.said) setSaid(got.said);
    } catch (e) {
      setProblem(failureSentence(e, failed, doing));
    }
  }

  async function takeBack() {
    if (!(await confirmDialog({ title: `Take back what is recorded for ${formatDate(asAt)}?`, message: "A correcting entry is posted. Nothing is deleted, and it can be recorded again.", confirmLabel: "Take it back" }))) return;
    await send(() => api.purchaseCycle.takeBackNotBilled(clientId, asAt), "It was not taken back.", "write");
  }

  const standing = read?.standing && (read.standing.total_paise !== 0 || !read.standing.finished) ? read.standing : null;
  const ledgers = read?.ledgers ?? [];
  const list = useList(read?.rows ?? [], {
    item: (r) => `${r.description ?? ""} ${r.vendor_name ?? ""} ${r.document_no ?? ""}`,
    arrived: (r) => Number(r.received),
    billed: (r) => Number(r.billed),
    left: (r) => Number(r.unbilled),
    owed: (r) => r.amount_paise,
  });
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm">
          <span className="mb-1 block text-ps-label">As at</span>
          <DateInput id="gnb-as-at" value={day} onChange={chooseDay} notAfter={todayIstISO()} onStateChange={dates.watch("as_at", "As at", { afterMax: true })}
            className="w-full rounded border border-ps-border px-2 py-1.5" />
        </label>
        {(read?.days ?? []).length > 0 && (
          <p className="text-xs text-ps-label">Recorded before:{" "}
            {(read?.days ?? []).map((d) => <Button key={d.as_at} variant="link" size="none" className="mr-2 text-xs" onClick={() => chooseDay(d.as_at)}>{formatDate(d.as_at)}</Button>)}
          </p>
        )}
      </div>

      {problem && <Callout tone="problem">{problem}</Callout>}
      {said && <p role="status" className="rounded bg-state-ready-surface p-2 text-sm text-state-ready">{said}</p>}
      {!read && !problem && asAt && <TableSkeleton cols={6} bare />}
      {read && (
        <>
          {standing && (
            <Callout tone={read.changed ? "attention" : "note"} title={`${formatPaise(standing.total_paise)} is recorded for ${formatDate(read.as_at)}`}>
              <p>{standing.finished ? `It is taken back on ${formatDate(read.taken_back_on)}.` : "It is not finished: press Record again to finish it."}{read.changed ? ` ${read.changed}` : ""}</p>
            </Callout>
          )}
          <GapList gaps={read.gaps} tone="attention" title="Not counted yet" />
          {read.currencies.length > 0 && (
            <div className="grid gap-3 sm:grid-cols-3">
              {read.currencies.map((c) => (
                <label key={c} className="text-sm">
                  <span className="mb-1 block text-ps-label">Rupees for one {c} on {formatDate(read.as_at)}</span>
                  <input aria-label={`Rupees for one ${c}`} inputMode="decimal" value={typed.rates[c] ?? ""} onChange={(e) => edit({ rates: { ...typed.rates, [c]: e.target.value } })}
                    className="w-full rounded border border-ps-border px-2 py-1.5" />
                </label>
              ))}
            </div>
          )}
          {read.rows.length === 0 ? <p className="text-sm text-ps-label">Everything that had arrived by {formatDate(read.as_at)} was billed by then.</p> : (
            <>
              <ListSearch list={list} label="Search the goods not billed" className="px-0 pt-0" />
            <div className="overflow-x-auto rounded border border-ps-border">
              <table className="w-full text-sm">
                <thead>
                  <tr className="bg-ps-bg text-left text-xs uppercase text-ps-label">
                    <SortTh list={list} by="item" className="px-3 py-2">Item</SortTh><SortTh list={list} by="arrived" className="px-3 py-2 text-right">Arrived</SortTh><SortTh list={list} by="billed" className="px-3 py-2 text-right">Billed</SortTh><SortTh list={list} by="left" className="px-3 py-2 text-right">Not billed</SortTh>
                    <th className="px-3 py-2 text-right">Price of one</th><th className="px-3 py-2">Where it goes</th><SortTh list={list} by="owed" className="px-3 py-2 text-right">Owed</SortTh>
                  </tr>
                </thead>
                <tbody>
                  {list.rows.map((r) => (
                    <Row key={r.key} row={r} price={typed.prices[r.key] ?? ""} account={typed.accounts[r.key] ?? ""} ledgers={ledgers}
                      onPrice={(v) => edit({ prices: { ...typed.prices, [r.key]: v } })} onAccount={(v) => edit({ accounts: { ...typed.accounts, [r.key]: v } })} />
                  ))}

                  <NoMatchRow list={list} span={7} />
                </tbody>
                <tfoot>
                  <tr className="border-t border-ps-border font-semibold"><td className="px-3 py-2" colSpan={6}>Owed on {formatDate(read.as_at)}</td><td className="px-3 py-2 text-right tabular-nums">{formatPaise(read.total_paise)}</td></tr>
                </tfoot>
              </table>
            </div>
            </>
          )}
          <div className="flex flex-wrap gap-2">
            {stale && (
              <Button variant="outline" size="sm" flight={flight} onClick={() => send(() => api.purchaseCycle.notBilled(clientId, asked), "It could not be worked out.", "read")}>Work it out again</Button>
            )}
            {canRecord && (read.total_paise > 0 || !!standing) && (
              <Button size="sm" flight={flight} disabled={stale || pending} onClick={() => send(() => api.purchaseCycle.recordNotBilled(clientId, asked), "It was not recorded.", "write")}>
                Record {formatPaise(read.total_paise)} for {formatDate(read.as_at)}
              </Button>
            )}
            {canRecord && standing && <Button variant="outline" size="sm" flight={flight} onClick={() => takeBack()}>Take it back</Button>}
          </div>
          {read.notes.map((n) => <p key={n} className="text-xs text-ps-label">{n}</p>)}
        </>
      )}
    </div>
  );
}

function Row({ row, price, account, ledgers, onPrice, onAccount }: {
  row: NotBilledRow; price: string; account: string; ledgers: NotBilledRead["ledgers"]; onPrice: (v: string) => void; onAccount: (v: string) => void;
}) {
  return (
    <tr className="border-t border-ps-border align-top">
      <td className="px-3 py-2"><span className="font-medium text-ps-ink">{row.description}</span>
        <span className="block text-xs text-ps-label">{[row.document_no, row.vendor_name, row.last_received_on && `arrived ${formatDate(row.last_received_on)}`].filter(Boolean).join(" · ")}</span></td>
      <td className="px-3 py-2 text-right tabular-nums">{row.received}</td>
      <td className="px-3 py-2 text-right tabular-nums">{row.billed}</td>
      <td className="px-3 py-2 text-right tabular-nums">{row.unbilled}{row.unit ? ` ${row.unit}` : ""}</td>
      <td className="px-3 py-2 text-right tabular-nums">
        {row.ordered ? <>{row.currency === "INR" ? formatPaise(row.rate_paise ?? 0) : `${row.currency} at the order's price`}</>
          : <input aria-label={`Price of one ${row.description}, before GST (₹)`} inputMode="decimal" value={price} placeholder="₹ before GST" onChange={(e) => onPrice(e.target.value)}
              className="w-28 rounded border border-ps-border px-2 py-1 text-right" />}
      </td>
      <td className="px-3 py-2">
        {row.parts.map((p) => (
          <div key={p.goes_to} className="mb-1 text-xs text-ps-body">{p.says}: {formatPaise(p.value_paise + p.blocked_tax_paise)}
            {p.blocked_tax_paise > 0 && <span className="text-ps-label"> (with {formatPaise(p.blocked_tax_paise)} of GST that is no credit)</span>}
            {p.goes_to === "cost" && <div className="mt-1 w-56 max-w-full"><AccountLookup accounts={ledgers} value={account} onChange={onAccount} size="sm" clearable ariaLabel={`Ledger for ${row.description}`} placeholder="Purchases" /></div>}
          </div>
        ))}
        {row.gap && <span className="text-xs text-state-attention">{row.gap}</span>}
      </td>
      <td className="px-3 py-2 text-right tabular-nums">{row.gap ? "—" : formatPaise(row.amount_paise)}</td>
    </tr>
  );
}

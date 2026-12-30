"use client";

/**
 * WHICH HEAD OF THE RETURN EACH ACCOUNT IS (POST-A-343). The trading, manufacturing and profit and loss accounts of ITR-3, ITR-5 and ITR-6 take
 * income and expenditure in some eighty boxes; the CA says once which one each account is, and it stays on the chart for every year.
 *
 * The list, the heads and any suggestion are the server's (`services/return_heads_service`). A suggestion is offered only where the account's own
 * name is the form's word, and is nothing until it is saved. The browser places no figure and adds nothing up.
 */
import { useMemo, useState } from "react";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/field";
import { formatPaiseBare } from "@/lib/money/format";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

export interface ReturnHeadAccount {
  account_id: string;
  code: string | null;
  name: string;
  account_type: string | null;
  amount_paise: number;
  line: string;
  line_label: string;
  head: string | null;
  suggested: string | null;
  /** On the firm's shared chart: its head is every client's. */
  shared: boolean;
}

export interface ReturnHeadChoice { key: string; label: string; row: string; side: "income" | "expense" | "either"; part: string; part_label: string }

export interface ReturnHeadsAnswer { accounts: ReturnHeadAccount[]; choices: ReturnHeadChoice[] }

const NONE = "";

function sideOf(accountType: string | null): "income" | "expense" {
  return /income|revenue/i.test(accountType ?? "") ? "income" : "expense";
}

export function ReturnHeads({ filingId, answer, mayChange, onSaved }: {
  filingId: string; answer: ReturnHeadsAnswer; mayChange: boolean; onSaved: () => void | Promise<void>;
}) {
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const words = useMemo(() => new Map(answer.choices.map(c => [c.key, c])), [answer.choices]);
  const without = answer.accounts.filter(a => !a.head).length;
  const suggestions = answer.accounts.filter(a => !a.head && a.suggested && chosen[a.account_id] === undefined);
  const waiting = Object.keys(chosen).length;

  async function save() {
    if (busy || waiting === 0) return;
    setBusy(true);
    setProblem(null);
    try {
      const heads = Object.fromEntries(Object.entries(chosen).map(([id, key]) => [id, key || null]));
      const res = await api.itrReturnHeads.save(filingId, heads);
      if (!res.success) { setProblem(res.error ?? "The heads could not be saved."); return; }
      setChosen({});
      await onSaved();
    } catch (e) {
      setProblem(failureSentence(e, "The heads could not be saved."));
    } finally {
      setBusy(false);
    }
  }

  const parts = (side: "income" | "expense") => {
    const out: { label: string; items: ReturnHeadChoice[] }[] = [];
    for (const c of answer.choices) {
      if (c.side !== side && c.side !== "either") continue;
      const last = out.find(p => p.label === c.part_label);
      if (last) last.items.push(c); else out.push({ label: c.part_label, items: [c] });
    }
    return out;
  };

  const list = useList(answer.accounts, {
    account: (a) => `${a.name} ${a.code ?? ""}`,
    more: (a) => a.line_label,
    year: (a) => a.amount_paise,
    head: (a) => words.get(chosen[a.account_id] ?? a.head ?? NONE)?.label ?? "Not chosen yet",
  });
  return (
    <div className="px-4 py-3 space-y-3 print:hidden">
      <p className="text-3xs text-ps-label">
        {without === 0 ? "Every account with a figure this year has a head of the return." : `${without} of ${answer.accounts.length} accounts with a figure this year have no head of the return yet.`}
        {" "}Say it once: it stays on the account for every year. An account with no head is listed below as not placed, or left in the total of its line.
      </p>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {!mayChange && <Callout tone="note">You can read these. Changing one needs permission to edit the books, which your access does not include.</Callout>}
      <ListSearch list={list} label="Search the accounts" of={filingId} className="px-0 pt-0" />
      <div className="overflow-x-auto">
        <table className="w-full text-2xs">
          <thead>
            <tr className="border-b border-ps-border bg-ps-bg">
              <SortTh list={list} by="account" className="px-3 py-2 text-left text-3xs font-semibold text-ps-label uppercase">Account</SortTh>
              <SortTh list={list} by="year" className="px-3 py-2 text-right text-3xs font-semibold text-ps-label uppercase">This year, ₹</SortTh>
              <SortTh list={list} by="head" className="px-3 py-2 text-left text-3xs font-semibold text-ps-label uppercase">Head of the return</SortTh>
            </tr>
          </thead>
          <tbody>
            {list.rows.map(a => {
              const value = chosen[a.account_id] ?? a.head ?? NONE;
              return (
                <tr key={a.account_id} className="border-b border-ps-border align-top">
                  <td className="px-3 py-2 min-w-[10rem]">
                    <p className="text-ps-ink">{a.name}</p>
                    <p className="text-3xs text-ps-hint">{[a.code, a.line_label, a.shared ? "shared by every client of the firm" : null].filter(Boolean).join(" · ")}</p>
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-ps-ink whitespace-nowrap">{formatPaiseBare(a.amount_paise)}</td>
                  <td className="px-3 py-2">
                    {mayChange ? (
                      <Select aria-label={`Head of the return for ${a.name}`} value={value} disabled={busy}
                        onChange={e => setChosen(c => ({ ...c, [a.account_id]: e.target.value }))}
                        size="sm" className="max-w-[26rem] pl-2 py-1 text-2xs">
                        <option value={NONE}>Not chosen yet</option>
                        {parts(sideOf(a.account_type)).map(p => (
                          <optgroup key={p.label} label={p.label}>
                            {p.items.map(c => <option key={c.key} value={c.key}>{`${c.row}. ${c.label}`}</option>)}
                          </optgroup>
                        ))}
                      </Select>
                    ) : (
                      <span className="text-ps-body">{words.get(value)?.label ?? "Not chosen yet"}</span>
                    )}
                    {mayChange && !a.head && a.suggested && chosen[a.account_id] === undefined && (
                      <button type="button" disabled={busy} className="block mt-1 text-3xs text-link hover:underline text-left"
                        onClick={() => setChosen(c => ({ ...c, [a.account_id]: a.suggested as string }))}>
                        Its name says: {words.get(a.suggested)?.label ?? a.suggested}. Choose it
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}

            <NoMatchRow list={list} span={3} />
          </tbody>
        </table>
      </div>
      {mayChange && (
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" onClick={save} loading={busy} disabled={waiting === 0}>{waiting === 1 ? "Save 1 head" : waiting ? `Save ${waiting} heads` : "Save"}</Button>
          {suggestions.length > 0 && (
            <Button size="sm" variant="outline" disabled={busy}
              onClick={() => setChosen(c => ({ ...c, ...Object.fromEntries(suggestions.map(a => [a.account_id, a.suggested as string])) }))}>
              Choose the {suggestions.length} their names say
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

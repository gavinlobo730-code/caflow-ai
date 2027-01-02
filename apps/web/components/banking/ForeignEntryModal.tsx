"use client";

/**
 * One transaction on a bank account held in a foreign currency (POST-A-617).
 *
 * A statement of such an account cannot be uploaded, because a statement line is posted in rupees. So a transaction is recorded here, with the
 * day's rate. Money moved to or from a rupee account asks for the rupees that moved, and the server books the difference from the day's rate as an exchange
 * gain or loss (AS 11, paragraphs 9 and 13). The entry is shown before it is recorded, by the same function that records it.
 */
import { useEffect, useState } from "react";
import { api, type ForeignBankEntry } from "@/lib/api";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatMoney } from "@/lib/services/formatting";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { currencyAmountHint, minorFromCurrencyInput } from "@/lib/money/currencyAmount";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { AccountLookup, type AccountLike } from "@/components/lookups/AccountLookup";
import type { BankAccount } from "@/components/banking/shared";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";

export function ForeignEntryModal({ account, banks, ledgers, onClose, onDone }: {
  account: BankAccount;
  /** Every bank account of the client: the ledger of a rupee one is what asks for the rupees that moved. */
  banks: BankAccount[];
  ledgers: AccountLike[];
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const [minorUnit, setMinorUnit] = useState<number | null>(null);
  const [day, setDay] = useState("");
  const [direction, setDirection] = useState<"" | "in" | "out">("");
  const [amount, setAmount] = useState("");
  const [rate, setRate] = useState("");
  const [ledger, setLedger] = useState("");
  const [rupees, setRupees] = useState("");
  const [words, setWords] = useState("");
  const [shown, setShown] = useState<ForeignBankEntry | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dates = useDateProblems();
  const ccy = account.currency;

  // How many decimals the currency has is the master's answer. Until it is read nothing can be typed at a scale, so the form waits for it.
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const res = (await api.currencies.list()) as { success: boolean; data: unknown };
        const row = arrayOrEmpty<{ code: string; minor_unit: number }>(res?.data).find((c) => c.code === ccy);
        if (!live) return;
        if (!row) throw new Error(`${ccy} is not in the currency list.`);
        setMinorUnit(row.minor_unit);
      } catch (e) {
        if (live) setError(failureSentence(e, `How ${ccy} is counted could not be read.`, "read"));
      }
    })();
    return () => { live = false; };
  }, [ccy]);

  const chosen = ledgers.find((l) => l.id === ledger);
  const itsBank = banks.find((b) => b.coa_account_id === ledger);
  const rupeeSide = itsBank ? itsBank.currency === "INR" : /\bcash\b/i.test(chosen?.account_subtype ?? "");
  const ownLedger = account.coa_account_id;

  /** The request, or the sentence that stops it. Any change to the form takes the shown entry away, so what is recorded is what was shown. */
  function body(): Parameters<typeof api.banking.foreignEntries.record>[1] | string {
    if (!day) return "Give the day it happened.";
    if (!direction) return "Say whether the money came in or went out.";
    const minor = minorUnit === null ? null : minorFromCurrencyInput(amount, minorUnit);
    if (minor === null || minor <= 0) return currencyAmountHint(ccy, minorUnit ?? 2);
    if (rate.trim() !== "" && !/^\d+(\.\d+)?$/.test(rate.trim())) return `The rate is the rupees for 1 ${ccy}, like 83.25.`;
    if (!ledger) return "Choose the other side of the entry.";
    const inRupees = rupeeSide ? paiseFromRupeeInput(rupees) : null;
    if (rupeeSide && (inRupees === null || inRupees <= 0)) return "Give the rupees that moved on the other account.";
    return { entry_date: day, direction, amount_minor: minor, exchange_rate: rate.trim() || null, counter_account_id: ledger,
             rupees_paise: inRupees, narration: words.trim() || null };
  }

  async function send(write: boolean) {
    if (dates.first) { dates.refuseWith(setError); return; }
    const data = body();
    if (typeof data === "string") { setError(data); return; }
    setBusy(true);
    setError(null);
    try {
      const res = write ? await api.banking.foreignEntries.record(account.id, data) : await api.banking.foreignEntries.preview(account.id, data);
      if (!res.success || !res.data) throw new Error(res.error || "The entry was not recorded.");
      if (write) onDone(`Recorded on ${account.bank_name}: ${formatMoney(res.data.amount_minor, ccy, res.data.minor_unit)}, ${formatPaise(res.data.base_paise)}.`);
      else setShown(objectWithLists<ForeignBankEntry>(res.data, "lines", "notes"));
    } catch (e) {
      setError(failureSentence(e, write ? "The entry was not recorded." : "The entry could not be worked out.", write ? "write" : "read"));
    } finally {
      setBusy(false);
    }
  }

  const change = <T,>(set: (v: T) => void) => (v: T) => { set(v); setShown(null); setError(null); };
  return (
    <Modal title="Record a transaction" note={`${account.bank_name} ····${account.account_no.slice(-4)} · held in ${ccy}`} maxWidthClass="max-w-lg"
      onClose={() => { if (!busy) onClose(); }}
      footer={
        <>
          <button type="button" onClick={onClose} disabled={busy} className="rounded-lg border border-ps-border px-3 py-1.5 text-xs text-ps-label hover:bg-ps-bg">Cancel</button>
          {shown
            ? <Button size="sm" onClick={() => send(true)} disabled={busy}>{busy ? "Recording…" : "Record it"}</Button>
            : <Button size="sm" onClick={() => send(false)} disabled={busy || minorUnit === null}>{busy ? "Working…" : "Show the entry"}</Button>}
        </>
      }>
      <div className="space-y-3">
        <p className="text-xs text-ps-label">
          For bank charges, interest and money moved between your accounts. A customer&apos;s receipt goes on Sales, Receipts and a supplier&apos;s payment on
          Purchases, Payments, which clear the invoice or bill.
        </p>
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <label className="text-2xs text-ps-label">
            Date
            <DateInput id="foreign-entry-date" value={day} onChange={change(setDay)} max={todayIstISO()}
              onStateChange={dates.watch("entryDate", "Date")} size="sm" className="mt-0.5 block" />
          </label>
          <label className="text-2xs text-ps-label">
            Money
            <Select value={direction} onChange={(e) => change(setDirection)(e.target.value === "out" ? "out" : e.target.value === "in" ? "in" : "")} size="sm" className="mt-0.5 block">
              <option value="">Choose</option>
              <option value="in">came into this account</option>
              <option value="out">went out of this account</option>
            </Select>
          </label>
          <label className="text-2xs text-ps-label">
            Amount ({ccy})
            <Input inputMode="decimal" value={amount} onChange={(e) => change(setAmount)(e.target.value)} size="sm" className="mt-0.5 block tabular-nums" />
          </label>
          <label className="text-2xs text-ps-label">
            Rate that day (₹ for 1 {ccy})
            <Input inputMode="decimal" value={rate} onChange={(e) => change(setRate)(e.target.value)} placeholder="The rate held for the day" size="sm" className="mt-0.5 block tabular-nums" />
          </label>
        </div>
        <div>
          <span className="text-2xs text-ps-label">{direction === "" ? "The other side" : direction === "in" ? "Where it came from, or what it was" : "What it was for, or where it went"}</span>
          <AccountLookup accounts={ledgers.filter((l) => l.id !== ownLedger)} value={ledger} onChange={change(setLedger)} size="sm" ariaLabel="Other side"
            placeholder="Choose a ledger…" />
        </div>
        {rupeeSide && (
          <label className="block text-2xs text-ps-label">
            Rupees that {direction === "in" ? "left" : "reached"} that account (₹)
            <Input inputMode="decimal" value={rupees} onChange={(e) => change(setRupees)(e.target.value)} size="sm" className="mt-0.5 block tabular-nums" />
            <span className="mt-1 block text-3xs text-ps-hint">As that account&apos;s statement shows it. The difference from the day&apos;s rate is booked as an exchange gain or loss.</span>
          </label>
        )}
        <label className="block text-2xs text-ps-label">
          Narration (optional)
          <Input value={words} maxLength={500} onChange={(e) => change(setWords)(e.target.value)} size="sm" className="mt-0.5 block" />
        </label>
        {shown && (
          <div className="space-y-1.5 rounded-lg border border-ps-border bg-ps-bg px-3 py-2">
            <p className="text-2xs text-ps-label">{formatMoney(shown.amount_minor, ccy, shown.minor_unit)} at {shown.rate} is {formatPaise(shown.base_paise)}. This is what will be posted:</p>
            <ul className="space-y-0.5 text-xs text-ps-body">
              {shown.lines.map((l, i) => (
                <li key={`${l.account_id}-${i}`} className="flex gap-2">
                  <span className="w-5 shrink-0 text-ps-hint">{l.debit_paise > 0 ? "Dr" : "Cr"}</span>
                  <span className="min-w-0 flex-1">{l.account_name ?? "Ledger"}</span>
                  <span className="font-mono tabular-nums">{formatPaise(l.debit_paise || l.credit_paise)}</span>
                </li>
              ))}
            </ul>
            {shown.notes.map((n) => <p key={n} className="text-3xs text-ps-hint">{n}</p>)}
          </div>
        )}
        {error && <p role="alert" className="text-2xs text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}

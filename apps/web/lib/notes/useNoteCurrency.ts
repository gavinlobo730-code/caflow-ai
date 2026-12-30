"use client";

/**
 * The currency of a credit or debit note, and the one question a note in a foreign currency asks (POST-A-585).
 *
 * A NOTE IS IN THE CURRENCY OF THE INVOICE OR BILL IT CORRECTS. Nobody chooses it: `currency` is the picked document's own, read with the list it is picked from, and
 * "INR" where the note names none. What the server is asked, and only for a document in another currency, is how many decimals that currency has, the rate it was booked at,
 * and how the books take the note (`GET /api/note-currency/{kind}`: Accounting Standard 11 leaves it open, so it is the person's answer and never this screen's).
 *
 * AN AMOUNT TYPED IN ONE CURRENCY IS NOT CARRIED INTO ANOTHER. Picking a document in another currency empties the rates that were typed and says so. Nor is the rate of one day
 * kept for another: a change of the note's date, or of its currency, empties the day's rate, and the one on record for the new day takes its place where there is one.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { request, type ApiResp } from "@/lib/api/index";
import { failureSentence } from "@/lib/api/failureSentence";
import type { Data } from "@/lib/api/contract";
import { formatPaise } from "@/lib/money/format";
import { formatMoney } from "@/lib/services/formatting";
import { rateParts } from "@/lib/services/currencyPreview";
import { linesAsHundredths, linesAsTyped, withoutAmounts } from "@/lib/invoices/linesInCurrency";

export type NoteKind = "credit_note" | "sales_debit_note" | "debit_note" | "purchase_credit_note";
export type NoteCurrencyQuestion = NonNullable<Data<"GET /api/note-currency/{kind}">>;
export type RateBasis = NoteCurrencyQuestion["choices"][number]["rate_basis"];

/** What a stored note says of its currency, as its row carries it. */
export interface StoredNoteCurrency {
  txn_currency?: string | null;
  rate_basis?: string | null;
  books_rate?: string | number | null;
  books_rate_source?: string | null;
  exchange_rate?: string | number | null;
  txn_taxable?: number | null;
  txn_total_gst?: number | null;
  txn_total?: number | null;
  /** What the server says beside the row: the number of the document it corrects, its currency's decimals, and what is left of it as the party's credit. */
  document_no?: string | null;
  minor_unit?: number | null;
  left_minor?: number;
  left_paise?: number;
}

type Amounts = { rate: string; cessPerUnit?: string };

const asBasis = (stored: string | null | undefined): RateBasis | null => (stored === "document_rate" || stored === "own_day_rate" ? stored : null);

export function useNoteCurrency<L extends Amounts>({ kind, clientId, documentId, currency: documentsCurrency, noteDate, stored, locked, lines, putLines }: {
  kind: NoteKind; clientId: string; documentId: string; currency: string; noteDate: string; stored: StoredNoteCurrency | null | undefined; locked: boolean; lines: L[];
  /** Change the lines; `opened` where it is the note as it was read and not something typed, so it is no unsaved change. */
  putLines: (change: (lines: L[]) => L[], opened: boolean) => void;
}) {
  // An issued note is in the currency it was issued in, whatever its document's is.
  const currency = locked ? stored?.txn_currency || "INR" : documentsCurrency;
  const foreign = currency !== "INR";
  const [question, setQuestion] = useState<NoteCurrencyQuestion | null>(null);
  const [unread, setUnread] = useState<string | null>(null);
  const [again, setAgain] = useState(0);
  const [basis, setBasis] = useState<RateBasis | null>(asBasis(stored?.rate_basis));
  const [rate, setRate] = useState(stored?.books_rate == null ? "" : String(stored.books_rate));
  const [notice, setNotice] = useState<string | null>(null);
  // The currency the typed amounts are in, and whether they are already in its own decimals (a stored note's come as hundredths).
  const amountsIn = useRef({ currency: stored?.txn_currency || "INR", typed: false });
  const asStored = useRef(new Set(stored ? lines.flatMap((l) => [l.rate, l.cessPerUnit ?? ""]) : []));
  // The day and the currency the day's rate in the box is of, and whether a person typed it.
  const rateOf = useRef({ day: noteDate, currency: stored?.txn_currency || "INR", typed: stored?.books_rate_source === "manual-override" });
  const put = useRef(putLines);
  put.current = putLines;
  const typedAny = useRef(false);
  typedAny.current = lines.some((l) => l.rate.trim() !== "");

  useEffect(() => {
    if (!foreign || !documentId || !clientId || !noteDate) { setQuestion(null); setUnread(null); return; }
    let live = true;
    setUnread(null);
    const at = new URLSearchParams({ client_id: clientId, document_id: documentId, note_date: noteDate });
    request<ApiResp<Data<"GET /api/note-currency/{kind}">>>(`/api/note-currency/${kind}?${at}`)
      .then((r) => { if (live) setQuestion(r.data ?? null); })
      .catch((e: unknown) => { if (live) { setQuestion(null); setUnread(failureSentence(e, "The currency of this document could not be read.", "read")); } });
    return () => { live = false; };
  }, [foreign, documentId, clientId, noteDate, kind, again]);

  const mine = foreign && question?.currency === currency ? question : null;
  /** How many decimals the amounts take: a stored note says so itself, and a new one waits for the server. Null until it is known. */
  const unit = foreign ? mine?.minor_unit ?? (stored?.txn_currency === currency ? stored.minor_unit ?? null : null) : 2;

  // Another currency: what was typed is not an amount in it.
  useEffect(() => {
    if (amountsIn.current.currency === currency) return;
    const had = typedAny.current;
    amountsIn.current = { currency, typed: true };
    if (!had) return;
    put.current((ls) => withoutAmounts(ls), false);
    setNotice(currency === "INR" ? "This note is in rupees now, so the rates typed in another currency were emptied. Type them in rupees."
      : `The document you chose is in ${currency}, so this note is too. The rates already typed were emptied: type them in ${currency}.`);
  }, [currency]);

  // A stored note's amounts, put into the currency's own decimals once it is known how many there are. One typed over since is already in them.
  useEffect(() => {
    if (unit === null || amountsIn.current.typed) return;
    amountsIn.current.typed = true;
    if (unit === 2) return;
    const untouched = (l: L) => asStored.current.has(l.rate) && asStored.current.has(l.cessPerUnit ?? "");
    put.current((ls) => ls.map((l) => (untouched(l) ? linesAsTyped([l], unit)[0] : l)), true);
  }, [unit]);

  // What this client answered last time is where an unanswered note starts; the rate on record is where the rate box does.
  const last = mine?.last_answer?.rate_basis ?? null;
  const onRecord = mine?.note_date === noteDate ? mine.rate_of_the_day?.rate ?? "" : "";
  useEffect(() => { if (!locked && last) setBasis((b) => b ?? last); }, [last, locked]);
  // Another day, or another currency: the rate in the box is not that day's. Declared before the refill, so a day whose rate is already known is filled at once.
  useEffect(() => {
    if (locked || !noteDate || (rateOf.current.day === noteDate && rateOf.current.currency === currency)) return;
    const { typed, currency: was } = rateOf.current;
    rateOf.current = { day: noteDate, currency, typed: false };
    setRate("");
    if (typed && was === currency) setNotice("The date changed, so the exchange rate you had typed for the old day was emptied. Check the rate of the new day.");
  }, [noteDate, currency, locked]);
  useEffect(() => { if (!locked && basis === "own_day_rate" && onRecord) setRate((r) => (r.trim() === "" ? onRecord : r)); }, [basis, onRecord, locked, noteDate, currency]);
  const typeRate = useCallback((text: string) => { rateOf.current.typed = text.trim() !== ""; setRate(text); }, []);

  const linesRead = useMemo(() => linesAsHundredths(lines, unit), [lines, unit]);
  const money = useCallback((minor: number) => (foreign ? formatMoney(minor, currency, unit) : formatPaise(minor)), [foreign, currency, unit]);

  /** Why the note cannot be saved yet, or null. An unanswered question does not stop a draft: the server asks for the answer at issue. */
  function problem(): string | null {
    if (!foreign) return null;
    if (unit === null) return unread ? `The currency of the document could not be read, so its amounts cannot be. ${unread}` : `Wait for the ${currency} details of the document to be read.`;
    if (basis === "own_day_rate" && !rateParts(rate)) return `Type the exchange rate of the note's own day, like 83.25 for 1 ${currency}.`;
    return null;
  }
  const answer = !foreign ? {} : { rate_basis: basis ?? undefined, books_rate: basis === "own_day_rate" ? rate.trim() : undefined };

  return {
    foreign, currency, unit, question: mine, unread, readAgain: () => setAgain((n) => n + 1), basis, setBasis, rate, setRate: typeRate, notice, linesRead, money, problem, answer,
    /** The unit a column heading names. */
    symbol: foreign ? currency : "₹",
  };
}

export type NoteCurrency = ReturnType<typeof useNoteCurrency<Amounts>>;

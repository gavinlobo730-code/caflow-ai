/**
 * What a payment to a supplier withholds as an advance, and what leaves the bank, asked of the server before the payment is saved (POST-B-136).
 *
 * A sum paid before any bill bears its TDS on the day it is paid, so the supplier is sent less than the amount typed. Which part of a payment is an
 * advance, which section charges it and at what rate are facts this screen does not hold, so nothing is worked out here: the answer is the one the save
 * will use, or the sentence it will refuse with. One request 400ms after the last edit, as the bill editor's preview does.
 */
import { useEffect, useRef, useState } from "react";
import { apiCall, getAuthToken } from "@/lib/invoices/shared";

export interface AdvanceTax {
  currency: string;
  minor_unit: number;
  /** In the payment's own currency, in its minor units: the part no bill has credited, what is held back of it, and what the supplier is sent. */
  advance: number;
  withheld: number;
  supplier_receives: number;
  leaves_bank_paise: number;
  tds_paise: number;
  tds_section: string | null;
  tds_rate_bps: number | null;
  why: string | null;
  /** The supplier is outside India and the payment is in a foreign currency, so the rate the law names for the tax may be recorded. */
  asks_for_the_tds_rate: boolean;
}

export interface AdvanceTaxState { data: AdvanceTax | null; loading: boolean; error: string | null }

const DEBOUNCE_MS = 400;
const NOTHING: AdvanceTaxState = { data: null, loading: false, error: null };

/** `body` is what the save would send, or null while the form is not ready to be asked about. */
export function useAdvanceTax(body: Record<string, unknown> | null): AdvanceTaxState {
  const [state, setState] = useState<AdvanceTaxState>(NOTHING);
  const seq = useRef(0);
  const key = body === null ? "" : JSON.stringify(body);

  useEffect(() => {
    // Every edit makes the answer on its way an answer to another question.
    const mine = ++seq.current;
    if (!key) { setState(NOTHING); return; }
    setState((s) => ({ ...s, loading: true, error: null }));
    const timer = setTimeout(async () => {
      let next: AdvanceTaxState;
      try {
        const res = await apiCall("/api/purchase-payments/tds-preview", "POST", JSON.parse(key), await getAuthToken());
        next = res.success ? { data: (res.data as AdvanceTax | null) ?? null, loading: false, error: null }
          : { data: null, loading: false, error: res.error ?? "The TDS on this payment could not be worked out." };
      } catch (e) {
        // A refusal is the useful answer: the save would refuse in the same words.
        next = { data: null, loading: false, error: e instanceof Error ? e.message : "The TDS on this payment could not be worked out." };
      }
      if (mine === seq.current) setState(next);
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [key]);

  return state;
}

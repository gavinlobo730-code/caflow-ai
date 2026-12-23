"use client";

/**
 * The currencies a document may be written in, for the invoice's and the bill's editors.
 *
 * A NEW document is offered the active ones where the client has the feature. A STORED foreign document has its currency already and needs one
 * fact about it, how many decimals it has, because its lines were loaded without it (POST-A-776): `onStoredUnit` is told once. A read that
 * fails leaves a new document in rupees only and a stored one unread, which the editor says instead of guessing two decimals.
 *
 * A COPY of a foreign document starts in that document's currency, and needs the same fact. Where the client cannot use the currency now
 * `onCopiedUnit` is told null, and the editor empties the amounts instead of showing dollars as rupees.
 */
import { useEffect, useRef, useState } from "react";
import type { CurrencyOption } from "./gst";

type Read = (path: string) => Promise<{ success: boolean; data?: unknown }>;

export function useDocumentCurrencies({ clientId, isEdit, storedCurrency, copiedCurrency, read, onStoredUnit, onCopiedUnit }: {
  clientId: string; isEdit: boolean; storedCurrency: string | null; copiedCurrency: string | null; read: Read;
  onStoredUnit: (minorUnit: number) => void; onCopiedUnit: (minorUnit: number | null) => void;
}): { mcActive: boolean; currencies: CurrencyOption[] } {
  const [mcActive, setMcActive] = useState(false);
  const [currencies, setCurrencies] = useState<CurrencyOption[]>([]);
  const latest = useRef({ read, onStoredUnit, onCopiedUnit });
  latest.current = { read, onStoredUnit, onCopiedUnit };

  useEffect(() => {
    if (!clientId || (isEdit && !storedCurrency)) return;
    let live = true;
    let copyAnswered = !copiedCurrency;
    const answerCopy = (offered: CurrencyOption[]) => {
      if (copyAnswered) return;
      copyAnswered = true;
      latest.current.onCopiedUnit(offered.find((c) => c.code === copiedCurrency)?.minor_unit ?? null);
    };
    const listOf = (r: { success: boolean; data?: unknown }) => (r.success && Array.isArray(r.data) ? (r.data as CurrencyOption[]) : []);
    (async () => {
      try {
        if (isEdit) {
          const all = listOf(await latest.current.read("/api/currencies"));
          const unit = all.find((c) => c.code === storedCurrency)?.minor_unit;
          if (!live || unit === undefined) return;
          setCurrencies(all);
          latest.current.onStoredUnit(unit);
          return;
        }
        const policy = await latest.current.read(`/api/currencies/policy?client_id=${clientId}`);
        const active = Boolean(policy.success && (policy.data as { active?: boolean } | null)?.active);
        if (!live) return;
        setMcActive(active);
        if (!active) { answerCopy([]); return; }
        const offered = listOf(await latest.current.read("/api/currencies?active_only=true"));
        if (!live) return;
        setCurrencies(offered);
        answerCopy(offered);
      } catch {
        // Best-effort: a new document stays in rupees, a stored one says its currency could not be read when it is saved.
        if (live && !isEdit) answerCopy([]);
      }
    })();
    return () => { live = false; };
  }, [clientId, isEdit, storedCurrency, copiedCurrency]);

  return { mcActive, currencies };
}

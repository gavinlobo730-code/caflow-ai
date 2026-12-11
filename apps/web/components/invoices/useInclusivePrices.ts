"use client";

/**
 * "AMOUNTS ARE: INCLUDING GST" FOR A WHOLE DOCUMENT (POST-A-587, the owner's request of 29-11-2026).
 *
 * The per-line helper (InclusivePriceDialog, POST-A-490) takes one price including GST at a time. With the document's switch on
 * "Including GST", every line's price box takes the price including GST, and this hook asks the server, line by line, which rate
 * before GST each one stands for: the invoice's route for an invoice, the bill's for a bill, the one rule behind the helper. The
 * line's rate box is then written with the server's answer, so everything downstream (the preview, the save, the returns) is the
 * ordinary line it always was: the document stores the rate before GST and the tax, separately.
 *
 * NO ARITHMETIC HAPPENS HERE. The question is built and the answer read by `lib/invoices/inclusivePrice.ts`; this only decides
 * WHEN to ask (after typing stops, and again when the line's quantity, GST rate, discount or cess changes, since each moves the
 * answer) and keeps what came back. A price that has not been worked back yet, or could not be, is listed by `unresolved`, and
 * the editor refuses to save while any is: a line saved at a rate nobody confirmed would be a guess on a tax invoice.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { inclusiveAnswer, inclusiveQuestion, rateBoxText, type InclusiveAnswer, type LineFacts } from "@/lib/invoices/inclusivePrice";

export type AmountsAre = "excluding" | "including";

export interface InclusiveLineState {
  pending: boolean;
  answer: InclusiveAnswer | null;
  problem: string | null;
}

interface KeyedLine extends LineFacts { _k: number }

/** How long typing must pause before the server is asked. */
const PAUSE_MS = 450;

function signature(text: string, line: LineFacts): string {
  return JSON.stringify([text.trim(), line.qty, line.gstRatePercent, line.discountPercent ?? "", line.cessPercent ?? "", line.cessPerUnit ?? ""]);
}

export function useInclusivePrices({ clientId, documentKind, active, lines, writeRate }: {
  clientId: string;
  /** Whose route works the price back: the invoice's, the bill's, or the sales cycle's (a quotation, order or challan,
   *  under the permission that writes those). A purchase order or goods receipt is the bill's, under the same permission. */
  documentKind: "invoice" | "bill" | "sales-cycle";
  /** The switch is on "Including GST" and the document may take it (not locked, not foreign, not reverse charge). */
  active: boolean;
  lines: KeyedLine[];
  /** Puts the server's rate before GST into the line with this key. */
  writeRate: (key: number, rate: string) => void;
}) {
  const [typed, setTyped] = useState<Record<number, string>>({});
  const [states, setStates] = useState<Record<number, InclusiveLineState>>({});
  const asked = useRef<Record<number, string>>({});
  const timers = useRef<Record<number, ReturnType<typeof setTimeout>>>({});
  const writeRef = useRef(writeRate);
  writeRef.current = writeRate;

  useEffect(() => {
    if (!active) return;
    for (const line of lines) {
      const text = typed[line._k] ?? "";
      if (!text.trim()) continue;
      const sig = signature(text, line);
      if (asked.current[line._k] === sig) continue;
      asked.current[line._k] = sig;
      clearTimeout(timers.current[line._k]);
      setStates((prev) => ({ ...prev, [line._k]: { pending: true, answer: null, problem: null } }));
      const facts: LineFacts = { qty: line.qty, gstRatePercent: line.gstRatePercent, discountPercent: line.discountPercent,
        cessPercent: line.cessPercent, cessPerUnit: line.cessPerUnit };
      timers.current[line._k] = setTimeout(async () => {
        const settle = (s: InclusiveLineState) => {
          if (asked.current[line._k] !== sig) return;             // a newer question has replaced this one
          setStates((prev) => ({ ...prev, [line._k]: s }));
        };
        const built = inclusiveQuestion(clientId, text, "unit", facts);
        if ("problem" in built) { settle({ pending: false, answer: null, problem: built.problem }); return; }
        try {
          const q = built.question;
          const got = inclusiveAnswer(documentKind === "bill"
            ? await api.purchaseBills.inclusiveRate({ client_id: q.client_id, inclusive_paise: q.inclusive_paise, basis: q.basis,
              quantity: q.quantity, gst_rate_bps: q.gst_rate_bps, has_cess: q.has_cess })
            : documentKind === "sales-cycle"
              ? await api.salesCycle.inclusiveRate({ client_id: q.client_id, inclusive_paise: q.inclusive_paise,
                quantity: q.quantity, gst_rate_bps: q.gst_rate_bps })
              : await api.salesInvoices.inclusiveRate(q));
          if (!got) throw new Error("The server's answer could not be read. Type the price again.");
          if (asked.current[line._k] !== sig) return;
          writeRef.current(line._k, rateBoxText(got));
          settle({ pending: false, answer: got, problem: null });
        } catch (e) {
          // Not quiet: the failure is kept for this line and shown under its price, in the server's words where it gave
          // some, and the save is refused while it stands (`unresolved`).
          settle({ pending: false, answer: null,
            problem: e instanceof Error && e.message ? e.message : "The rate could not be worked out. Type the price again." });
        }
      }, PAUSE_MS);
    }
  }, [active, lines, typed, clientId, documentKind]);

  useEffect(() => () => { for (const t of Object.values(timers.current)) clearTimeout(t); }, []);

  const type = useCallback((key: number, text: string) => {
    setTyped((prev) => ({ ...prev, [key]: text }));
    if (!text.trim()) {
      delete asked.current[key];
      clearTimeout(timers.current[key]);
      setStates((prev) => { const next = { ...prev }; delete next[key]; return next; });
    }
  }, []);

  /** The lines (numbered from 1) whose typed price has not been worked back, or could not be. */
  const unresolved = useCallback((): number[] => {
    if (!active) return [];
    return lines.flatMap((line, i) => {
      if (!(typed[line._k] ?? "").trim()) return [];
      const s = states[line._k];
      return s && s.answer && !s.pending ? [] : [i + 1];
    });
  }, [active, lines, typed, states]);

  return { typed, states, type, unresolved };
}

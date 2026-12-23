"use client";

/**
 * The fixed-asset register beside the ledger it is the breakup of (POST-B-227).
 *
 * The server compares and words the difference (`GET /api/fixed-assets/ledger-tie-out`); this draws it. It repairs nothing: which of the two
 * is wrong is the CA's to find. A comparison that could not be read says so, because "agrees" and "not checked" must not look alike.
 */
import { useCallback, useEffect, useState } from "react";
import { request, type ApiResp } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { formatPaise } from "@/lib/money/format";
import { failureSentence } from "@/lib/api/failureSentence";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

interface Side { register_paise: number; ledger_paise: number; difference_paise: number }
interface TieOut {
  assets: number;
  cost: Side;
  accumulated: Side;
  net: Side;
  agrees: boolean;
  ledgers: { account_code: string; account_name: string; holds_depreciation: boolean; amount_paise: number }[];
  sentences: string[];
}

type State = { phase: "loading" } | { phase: "failed"; message: string } | { phase: "ready"; answer: TieOut };

function useTieOut(clientId: string): [State, () => void] {
  const [state, setState] = useState<State>({ phase: "loading" });
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    let live = true;
    setState({ phase: "loading" });
    request<ApiResp<unknown>>(`/api/fixed-assets/ledger-tie-out?client_id=${encodeURIComponent(clientId)}`)
      .then((res) => {
        if (!res.success) throw new Error(res.error ?? "");
        const answer = objectWithLists<TieOut>(res.data, "ledgers", "sentences");
        if (!answer?.cost || !answer.accumulated || !answer.net) throw new Error("");
        if (live) setState({ phase: "ready", answer });
      })
      .catch((e: unknown) => { if (live) setState({ phase: "failed", message: failureSentence(e, "The ledger could not be read.") }); });
    return () => { live = false; };
  }, [clientId, asked]);
  return [state, useCallback(() => setAsked((n) => n + 1), [])];
}

const difference = (paise: number) => (paise === 0 ? "None" : `${paise > 0 ? "+" : "−"}${formatPaise(Math.abs(paise))}`);

function Figures({ state }: { state: State }) {
  if (state.phase === "loading") {
    return <LoadingRegion label="Comparing the register with the ledger"><SkeletonText lines={3} /></LoadingRegion>;
  }
  if (state.phase === "failed") {
    return (
      <p className="text-xs text-state-problem bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2">
        {state.message} The register has not been compared with it.
      </p>
    );
  }
  const { answer } = state;
  if (answer.assets === 0 && answer.ledgers.length === 0) {
    return <p className="text-xs text-ps-hint">No asset is on the register and no fixed-asset ledger has a balance.</p>;
  }
  const rows: [string, Side][] = [["Cost", answer.cost], ["Accumulated depreciation", answer.accumulated], ["Net block", answer.net]];
  return (
    <div className="space-y-3">
      <div className="ps-table-scroll">
        <table className="w-full text-xs">
          <thead>
            <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
              <th className="px-3 py-2 text-left font-semibold"><span className="sr-only">Figure</span></th>
              <th className="px-3 py-2 text-right font-semibold">Register</th>
              <th className="px-3 py-2 text-right font-semibold">Ledger</th>
              <th className="px-3 py-2 text-right font-semibold">Ledger is over (+) or under (−)</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, side]) => (
              <tr key={label} className="border-b border-ps-border last:border-0">
                <td className="px-3 py-1.5 text-ps-body">{label}</td>
                <td className="px-3 py-1.5 text-right font-mono whitespace-nowrap">{formatPaise(side.register_paise)}</td>
                <td className="px-3 py-1.5 text-right font-mono whitespace-nowrap">{formatPaise(side.ledger_paise)}</td>
                <td className={`px-3 py-1.5 text-right font-mono whitespace-nowrap ${side.difference_paise ? "text-state-attention font-semibold" : "text-ps-hint"}`}>
                  {difference(side.difference_paise)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {answer.agrees ? (
        <p className="text-xs text-state-ready bg-state-ready-surface border border-state-ready-border rounded-lg px-3 py-2">
          The register and the ledger agree.
        </p>
      ) : (
        <ul className="space-y-1 text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2">
          {answer.sentences.map((s) => <li key={s}>{s}</li>)}
        </ul>
      )}
      {answer.ledgers.length > 0 && (
        <p className="text-2xs text-ps-hint">
          Ledgers read: {answer.ledgers.map((l) => `${l.account_name} ${formatPaise(l.amount_paise)}`).join("; ")}.
        </p>
      )}
    </div>
  );
}

/** The comparison on its own, for the result of an import. */
export function RegisterLedgerFigures({ clientId }: { clientId: string }) {
  const [state] = useTieOut(clientId);
  return <Figures state={state} />;
}

/** The Reports tab's card. */
export function RegisterLedgerTieOut({ clientId }: { clientId: string }) {
  const [state, again] = useTieOut(clientId);
  return (
    <div className="bg-white rounded-xl border border-ps-border px-5 py-4 space-y-3 shadow-sm">
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="text-xs font-semibold text-ps-body">Register and ledger</p>
          <p className="text-2xs text-ps-hint">What the register&apos;s assets add up to beside the fixed-asset ledgers, as both stand now</p>
        </div>
        <button type="button" onClick={again} className="text-2xs text-ps-label hover:text-ps-ink underline underline-offset-2">Compare again</button>
      </div>
      <Figures state={state} />
    </div>
  );
}

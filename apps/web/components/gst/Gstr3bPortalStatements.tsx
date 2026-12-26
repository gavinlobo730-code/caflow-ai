"use client";

/**
 * The portal's two running statements a GSTR-3B is checked against (POST-C-031): the credit reclaim statement and the reverse-charge statement.
 *
 * THIS SCREEN DECIDES NOTHING. What each statement holds, whether that is known, and what the portal would say of this return are the server's
 * (`domain/gst/portal_statements.py`); a breach is already among the return's warnings, so here it is only the "short by" figures. A balance nobody
 * recorded is said to be not recorded and is drawn as dashes, never as nil.
 *
 * NOTHING IS FILED OR POSTED. A recorded balance changes no figure of the return.
 */
import { useState } from "react";
import { ScrollText } from "lucide-react";
import { api, type PortalStatementBlock, type PortalStatementFigures } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";

const HEADS = [
  { key: "igst_paise", label: "IGST" },
  { key: "cgst_paise", label: "CGST" },
  { key: "sgst_paise", label: "SGST" },
  { key: "cess_paise", label: "Cess" },
] as const;

type Head = (typeof HEADS)[number]["key"];
type Draft = Record<Head, string>;

const BLANK: Draft = { igst_paise: "", cgst_paise: "", sgst_paise: "", cess_paise: "" };

function draftFrom(f: PortalStatementFigures | null): Draft {
  if (!f) return BLANK;
  return {
    igst_paise: rupeeInputFromPaise(f.igst_paise), cgst_paise: rupeeInputFromPaise(f.cgst_paise),
    sgst_paise: rupeeInputFromPaise(f.sgst_paise), cess_paise: rupeeInputFromPaise(f.cess_paise),
  };
}

function Row({ label, figures, strong }: { label: string; figures: PortalStatementFigures | null; strong?: boolean }) {
  return (
    <tr className={`border-t border-ps-border ${strong ? "text-state-problem font-medium" : ""}`}>
      <th scope="row" className={`px-3 py-1.5 text-left ${strong ? "font-medium" : "font-normal text-ps-label"}`}>{label}</th>
      {HEADS.map((h) => (
        <td key={h.key} className="px-3 py-1.5 text-right font-mono">{figures ? formatPaise(figures[h.key]) : "—"}</td>
      ))}
    </tr>
  );
}

type Answer = { success: boolean; error?: string | null };

function Statement({
  clientId, period, gstin, statement, onChanged,
}: {
  clientId: string; period: string; gstin?: string; statement: PortalStatementBlock; onChanged: () => void;
}) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Recording and removing share one guard: both change what this return is checked against.
  const { flight } = useSingleFlight();
  const id = `portal-statement-${statement.statement}`;

  function open() {
    setDraft(draftFrom(statement.opening));
    setNote(statement.recorded_here ? statement.note ?? "" : "");
    setError(null);
  }

  async function write(send: () => Promise<Answer>, failed: string) {
    setBusy(true);
    setError(null);
    try {
      const res = await send();
      if (!res.success) { setError(res.error ?? failed); return; }
      setDraft(null);
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : failed);
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!draft) return;
    const read = {} as Record<Head, number>;
    for (const h of HEADS) {
      const paise = paiseFromRupeeInput(draft[h.key]);
      if (paise === null) { setError(`${h.label} is not an amount.`); return; }
      read[h.key] = paise;
    }
    await write(() => api.gstPortalStatements.record({
      client_id: clientId, period, ...(gstin ? { gstin } : {}), statement: statement.statement,
      igst_paise: read.igst_paise, cgst_paise: read.cgst_paise, sgst_paise: read.sgst_paise, cess_paise: read.cess_paise,
      ...(note.trim() ? { note: note.trim() } : {}),
    }), "Couldn't record the balance.");
  }

  async function remove() {
    await write(() => api.gstPortalStatements.forget(clientId, period, statement.statement, gstin), "Couldn't remove the recorded balance.");
  }

  return (
    <div className="space-y-2">
      <div className="flex items-start justify-between gap-3">
        <h5 className="text-xs font-medium text-ps-ink">{statement.name}</h5>
        {!draft && (
          <button type="button" onClick={open} className="shrink-0 text-xs text-link hover:underline">
            {statement.recorded_here ? "Change the recorded balance" : "Record the portal's balance"}
          </button>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="bg-ps-bg text-ps-label">
              <th className="px-3 py-1 text-left font-normal"><span className="sr-only">Movement</span></th>
              {HEADS.map((h) => <th key={h.key} scope="col" className="px-3 py-1 text-right font-normal">{h.label}</th>)}
            </tr>
          </thead>
          <tbody>
            <Row label={statement.known ? "Balance as the period opens" : "Balance as the period opens (not recorded)"} figures={statement.opening} />
            <Row label={`Add: ${statement.adds_label}`} figures={statement.adds} />
            <Row label={`Less: ${statement.uses_label}`} figures={statement.uses} />
            <Row label="Balance after this return" figures={statement.closing} />
            {statement.short_by && <Row label="Short by" figures={statement.short_by} strong />}
          </tbody>
        </table>
      </div>
      <Callout tone={statement.known && statement.provisional_periods.length === 0 ? "note" : "attention"}>{statement.sentence}</Callout>
      {draft && (
        <div className="space-y-2 rounded-md border border-ps-border bg-ps-bg p-3">
          <p className="text-xs text-ps-label">
            Enter the closing balance the portal shows for the period before this one, with a minus sign where it is negative. On the portal: {statement.where}.
          </p>
          <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1 sm:grid-cols-4">
            {HEADS.map((h) => (
              <div key={h.key}>
                <label htmlFor={`${id}-${h.key}`} className="block text-2xs text-ps-label">{h.label} (₹)</label>
                <input id={`${id}-${h.key}`} name={`${id}-${h.key}`} autoComplete="off" value={draft[h.key]}
                       onChange={(e) => setDraft({ ...draft, [h.key]: e.target.value })}
                       className="mt-0.5 w-full rounded border border-ps-border px-2 py-1 text-right font-mono text-sm" />
              </div>
            ))}
          </div>
          <div>
            <label htmlFor={`${id}-note`} className="block text-2xs text-ps-label">Where you read it (optional)</label>
            <input id={`${id}-note`} name={`${id}-note`} autoComplete="off" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)}
                   className="mt-0.5 w-full rounded border border-ps-border px-2 py-1 text-sm" />
          </div>
          {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="plain" size="none" spinner={false} flight={flight} type="button" onClick={() => save()} disabled={busy}
                    className="rounded bg-gold px-3 py-1.5 text-xs font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-50">
              {busy ? "Saving…" : "Save and compute again"}
            </Button>
            <button type="button" onClick={() => setDraft(null)} disabled={busy} className="text-xs text-ps-body hover:underline">Cancel</button>
            {statement.recorded_here && (
              <Button variant="plain" size="none" spinner={false} flight={flight} type="button" onClick={() => remove()} disabled={busy}
                      className="text-xs text-state-problem hover:underline disabled:opacity-50">
                Remove the recorded balance
              </Button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export function Gstr3bPortalStatements({
  clientId, period, gstin, statements, onChanged,
}: {
  clientId: string;
  /** The return's own period key, as the server resolved it. */
  period: string;
  gstin?: string;
  /** Absent from an older backend, which draws nothing rather than two statements nobody consulted. */
  statements?: PortalStatementBlock[] | null;
  /** Called after a balance is saved or removed: the caller computes again. */
  onChanged: () => void;
}) {
  if (!Array.isArray(statements) || statements.length === 0) return null;
  return (
    <section aria-label="The portal's reclaim and reverse-charge statements" className="space-y-4 rounded-lg border border-ps-border bg-white p-3">
      <div>
        <h4 className="flex items-center gap-1.5 text-sm font-semibold text-ps-ink">
          <ScrollText className="h-4 w-4" aria-hidden /> What the portal checks this return against
        </h4>
        <p className="text-2xs text-ps-label">
          The portal keeps these two statements for each GST number and warns when a GSTR-3B claims back more than they hold. It has said it will refuse
          such a return, without giving a date.
        </p>
      </div>
      {statements.map((s) => (
        <Statement key={s.statement} clientId={clientId} period={period} gstin={gstin} statement={s} onChanged={onChanged} />
      ))}
    </section>
  );
}

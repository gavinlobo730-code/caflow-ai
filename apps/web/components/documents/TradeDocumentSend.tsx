"use client";

/**
 * Print or send one quotation, proforma invoice or purchase order, and see who it went to (POST-B-204).
 *
 * ONE CLICK SENDS ONE DOCUMENT. The page, whether it may be made or sent today and why not, and what may be recorded about an offer are the server's
 * (`domain/sales/trade_document.py`). The address starts as the one on the customer's or supplier's record and is the person's to change.
 */
import { useCallback, useEffect, useId, useState } from "react";
import { Send } from "lucide-react";
import { PaperPdfButton } from "@/components/documents/PaperPdfButton";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { tradeDocumentsApi, type TradeMove, type TradeRecord, type TradeSend, type TradeSends } from "@/lib/api/tradeDocuments";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDateTime } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";

const HOW_IT_WENT: Record<TradeSend["status"], string> = {
  sending: "The send did not finish. Ask whether it arrived before sending it again.", sent: "Sent", failed: "Not sent", bounced: "The address refused it",
};

export function TradeDocumentSend({ clientId, record, id, version, canWrite, onSent, move }: {
  clientId: string; record: TradeRecord; id: string; canWrite: boolean; onSent: () => Promise<void> | void;
  /** Changes when the document does, so what stops it is read again. */
  version?: string;
  /** Records what the customer said. Absent on an order, whose own panel does that. */
  move?: (to: TradeMove) => Promise<string | null>;
}) {
  const boxId = useId();
  const [read, setRead] = useState<TradeSends | null>(null);
  const [address, setAddress] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const { flight } = useSingleFlight();

  const load = useCallback(async () => {
    try {
      const res = await tradeDocumentsApi.sends(record, id, clientId);
      const got = res.success ? objectWithLists<TradeSends>(res.data, "sends", "moves") : null;
      if (!got) throw new Error(res.error ?? "Whether this was sent could not be read.");
      setRead(got);
    } catch (e) {
      setProblem(failureSentence(e, "Whether this was sent could not be read.", "read"));
    }
  }, [clientId, id, record]);
  useEffect(() => { setAddress(null); setNote(null); setProblem(null); setRead(null); }, [id]);
  useEffect(() => { void load(); }, [load, version]);

  async function send() {
    setProblem(null); setNote(null);
    try {
      const res = await tradeDocumentsApi.send(record, id, clientId, address ?? read?.send_to ?? "");
      if (!res.success || !res.data) throw new Error(res.error ?? "It was not sent.");
      if (res.data.sent) setNote(`Sent to ${res.data.sent_to}.`);
      else setProblem(res.data.said ?? "It was not sent.");
      await load();
      await onSent();
    } catch (e) {
      setProblem(failureSentence(e, "It was not sent.", "write"));
    }
  }

  async function say(to: TradeMove) {
    setProblem(null); setNote(null);
    const refused = move ? await move(to) : null;
    if (refused) setProblem(refused);
    else await load();
  }

  if (!read && !problem) return <LoadingRegion label="Reading who this was sent to"><SkeletonText lines={2} /></LoadingRegion>;
  return (
    <div className="space-y-3">
      {problem && <Callout tone="problem">{problem}</Callout>}
      {note && <p role="status" className="text-sm text-state-ready">{note}</p>}
      {read && (
        <>
          <div className="flex flex-wrap items-end gap-2">
            {read.cannot_print ? <p className="text-sm text-ps-label">{read.cannot_print}</p> : <PaperPdfButton save={() => tradeDocumentsApi.pdf(record, id, clientId)} />}
            {canWrite && !read.cannot_send && (
              <>
                <div className="min-w-0 grow sm:max-w-xs">
                  <label htmlFor={boxId} className="mb-1 block text-xs text-ps-label">Send to</label>
                  <Input id={boxId} size="sm" type="email" value={address ?? read.send_to ?? ""} onChange={(e) => setAddress(e.target.value)} />
                </div>
                <Button size="sm" icon={<Send size={12} />} flight={flight} onClick={() => send()}>Send as a PDF</Button>
              </>
            )}
          </div>
          {canWrite && read.cannot_send && read.cannot_send !== read.cannot_print && <p className="text-sm text-ps-label">Not sent today. {read.cannot_send}</p>}
          {canWrite && move && read.moves.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {read.moves.map((m) => <Button key={m.status} size="sm" variant="outline" title={m.says} flight={flight} onClick={() => say(m)}>{m.label}</Button>)}
            </div>
          )}
          {read.sends.length > 0 && (
            <ul className="space-y-1 text-sm text-ps-body" aria-label="Who it was sent to">
              {read.sends.map((s) => (
                <li key={s.id}>
                  {formatDateTime(s.sent_at ?? s.created_at)}: {s.sent_to}, for {formatPaise(s.total_paise)}. {HOW_IT_WENT[s.status]}
                  {s.status === "sent" && s.differs_now ? ". It has changed since." : ""}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

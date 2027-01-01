"use client";

/**
 * IGST, or CGST with SGST, for a document being typed (POST-A-998).
 *
 * Each of these editors had a box that started unticked, and an unticked box was saved as "CGST and SGST" whatever the two States were. The server works it out
 * (`GET /api/tax-heads`, the function the document is saved by): from the invoice or bill a note corrects, or from the two States on record. The person may say
 * otherwise, for a supply that is not where the customer is, and only what a person said is sent for a new document. Where a State is missing it is not known, the
 * screen says whose to record, and nothing is picked for them.
 */
import { useEffect, useState } from "react";
import { request, type ApiResp } from "@/lib/api/index";
import { failureSentence } from "@/lib/api/failureSentence";
import type { Data } from "@/lib/api/contract";

export type TaxHeadsAnswer = Data<"GET /api/tax-heads">;
export interface TaxHeads {
  /** What the tax of each line is previewed in. */
  isInterstate: boolean;
  /** What the person picked; null while the States, or the document, say. */
  picked: boolean | null;
  pick: (value: boolean | null) => void;
  answer: TaxHeadsAnswer | null;
  unread: string | null;
  /** The document being edited still has what it was saved with, and the States say otherwise. */
  asSaved: boolean;
  /** Not known, and nobody has said. */
  unknown: boolean;
  /** For a new document: only what a person said. */
  said: boolean | undefined;
}

export function useTaxHeads({ clientId, side, partyId, documentId = "", registrationGstin = "", place = "", consigneeGstin = "", stored }: {
  clientId: string;
  /** A movement is the goods of a delivery challan, which may go to somebody who is only typed on it. */
  side: "sale" | "purchase" | "movement"; partyId: string; documentId?: string; registrationGstin?: string; place?: string; consigneeGstin?: string;
  /** The document being edited, as it was saved. */
  stored?: { partyId: string; documentId: string; isInterstate: boolean } | null;
}): TaxHeads {
  const [answer, setAnswer] = useState<TaxHeadsAnswer | null>(null);
  const [unread, setUnread] = useState<string | null>(null);
  const [picked, setPicked] = useState<boolean | null>(null);

  // Typed a letter at a time: asked once it is whole.
  const consignee = consigneeGstin.trim().length === 15 ? consigneeGstin.trim().toUpperCase() : "";
  useEffect(() => {
    if (!clientId || (!partyId && side !== "movement")) { setAnswer(null); setUnread(null); return; }
    let live = true;
    const at = new URLSearchParams({ client_id: clientId, side, ...(partyId ? { party_id: partyId } : {}), ...(documentId ? { document_id: documentId } : {}),
      ...(registrationGstin ? { registration_gstin: registrationGstin } : {}), ...(place ? { place } : {}),
      ...(consignee ? { consignee_gstin: consignee } : {}) });
    request<ApiResp<Data<"GET /api/tax-heads">>>(`/api/tax-heads?${at}`)
      .then((r) => { if (live) { setAnswer(typeof r.data?.said === "string" ? r.data : null); setUnread(null); } })
      .catch((e: unknown) => { if (live) { setAnswer(null); setUnread(failureSentence(e, "Which GST applies could not be worked out.", "read")); } });
    return () => { live = false; };
  }, [clientId, side, partyId, documentId, registrationGstin, place, consignee]);

  const byDocument = answer?.by === "document";
  const untouched = !!stored && stored.partyId === partyId && stored.documentId === documentId;
  const own = byDocument ? answer.inter_state : picked ?? (untouched ? stored.isInterstate : answer?.inter_state ?? null);
  return {
    isInterstate: own ?? false, picked: byDocument ? null : picked, pick: setPicked, answer, unread,
    asSaved: !byDocument && picked === null && untouched && !!answer && answer.inter_state !== stored.isInterstate,
    unknown: own === null && !!answer, said: byDocument ? undefined : picked ?? undefined,
  };
}

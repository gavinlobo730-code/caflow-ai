"use client";

/**
 * Whom a line on Trade Receivables or Trade Payables is for, and the invoice or bill it settles (POST-B-180, POST-B-186). It sits under the line's account and is
 * drawn for those two accounts alone. Both are optional: a line with nobody named is what the control account's breakdown lists as "manual".
 */
import { useEffect, useMemo, useState } from "react";
import { CustomerLookup } from "@/components/lookups/CustomerLookup";
import { VendorLookup } from "@/components/lookups/VendorLookup";
import { Select } from "@/components/ui/field";
import { recentFirst, useRecentPartyIds } from "@/lib/lookups/recentParties";
import { api } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { offersDocuments, withTheLinesOwn, type OpenDocument, type PartyKind } from "@/lib/journal/lineParty";

export interface JournalParty { id: string; name: string; gstin?: string | null }

/** The client's customers or suppliers, read the first time a line needs them and kept for the rest of the entry. */
export function useJournalParties(clientId: string | undefined, kind: PartyKind, wanted: boolean) {
  const [parties, setParties] = useState<JournalParty[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    if (!clientId || !wanted || parties !== null) return;
    let current = true;
    api.accounting.journalParties(clientId, kind)
      .then((res) => { if (current) { setParties(arrayOrEmpty<JournalParty>(res.data?.parties)); setProblem(res.success ? null : res.error ?? "The list could not be read."); } })
      .catch((e) => { if (current) setProblem(failureSentence(e, "The list could not be read.")); });
    return () => { current = false; };
  }, [clientId, kind, wanted, parties]);
  // The ones this client dealt with last go to the top; nobody is picked beforehand.
  const lastUsed = useRecentPartyIds(kind === "customer" ? api.customers.recent : api.vendors.recent, clientId, wanted);
  const recent = useMemo(() => recentFirst(lastUsed, parties ?? []), [lastUsed, parties]);
  return { parties: parties ?? [], recent, problem };
}

export function LineParty({ clientId, kind, parties, recent, problem, line, partyName, settlesNo, disabled, onParty, onSettles }: {
  clientId: string;
  kind: PartyKind;
  parties: JournalParty[];
  recent: JournalParty[];
  problem: string | null;
  line: { debit: string; credit: string; party_id: string; settles_id: string };
  /** The names the entry was read with, for a party or a document the lists no longer offer. */
  partyName?: string | null;
  settlesNo?: string | null;
  disabled: boolean;
  onParty: (id: string) => void;
  onSettles: (id: string, outstandingPaise: number | null) => void;
}) {
  const [documents, setDocuments] = useState<OpenDocument[] | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const party = line.party_id;
  useEffect(() => {
    setDocuments(null); setNote(null);
    if (!party || disabled) return;
    let current = true;
    api.accounting.journalPartyDocuments(clientId, kind, party)
      .then((res) => {
        if (!current) return;
        setDocuments(arrayOrEmpty<OpenDocument>(res.data?.documents));
        const foreign = res.data?.in_foreign_currency ?? 0;
        if (!res.success) setNote(res.error ?? "The open documents could not be read.");
        else if (res.data?.stopped_at) setNote(`Only the oldest ${res.data.stopped_at} are listed.`);
        else if (foreign > 0) setNote(`${foreign} in a foreign currency ${foreign === 1 ? "is" : "are"} not listed: a journal in rupees does not settle ${foreign === 1 ? "it" : "them"}.`);
      })
      .catch((e) => { if (current) setNote(failureSentence(e, "The open documents could not be read.")); });
    return () => { current = false; };
  }, [clientId, kind, party, disabled]);

  const listed = useMemo(
    () => (party && partyName && !parties.some((p) => p.id === party) ? [{ id: party, name: partyName }, ...parties] : parties),
    [parties, party, partyName]);
  const choices = withTheLinesOwn(documents ?? [], line.settles_id, settlesNo);
  const isCustomer = kind === "customer";
  const doc = isCustomer ? "invoice" : "bill";
  return (
    <div className="mt-1 space-y-1">
      {isCustomer
        ? <CustomerLookup customers={listed} recent={recent} value={party} onChange={onParty} size="sm" clearable disabled={disabled} ariaLabel="Customer this line is for" placeholder="Customer (optional)" />
        : <VendorLookup vendors={listed} recent={recent} value={party} onChange={onParty} size="sm" clearable disabled={disabled} ariaLabel="Supplier this line is for" placeholder="Supplier (optional)" />}
      {party && offersDocuments(kind, line) && (
        <Select size="sm" value={line.settles_id} disabled={disabled || documents === null && !line.settles_id} aria-label={`${isCustomer ? "Invoice" : "Bill"} this line settles`}
          onChange={(e) => onSettles(e.target.value, documents?.find((d) => d.id === e.target.value)?.outstanding_paise ?? null)}>
          <option value="">On account, no {doc}</option>
          {choices.map((d) => {
            const at = documents?.find((o) => o.id === d.id);
            return <option key={d.id} value={d.id}>{`${d.number}${at ? `, ${formatDate(at.date)}` : ""}${d.left !== null ? `, ${formatPaise(d.left)} open` : ""}`}</option>;
          })}
        </Select>
      )}
      {(problem || note) && <p className="text-3xs text-ps-hint">{problem || note}</p>}
    </div>
  );
}

"use client";

/**
 * Which of the client's GST registrations an invoice or a note is issued under (POST-B-091).
 *
 * Shown only where the client holds two or more registrations that issue tax invoices; a client with one sees nothing new. The
 * list is the server's (main registration first), what is sent is `lib/invoices/documentRegistration`'s, and whether the GSTIN is
 * the client's own, and in force on the document's date, is the server's to refuse in words. A failed read of the list is said,
 * never shown as "one registration": the document then keeps the registration it already has.
 */
import { useEffect, useState } from "react";
import { api, type ClientGstRegistration } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { documentOptions, offersAChoice, registrationOptionLabel, shownGstin } from "@/lib/invoices/documentRegistration";

export interface DocumentRegistrations {
  list: ClientGstRegistration[];
  /** Why the list could not be read, or null. */
  failed: string | null;
}

/** Read the client's GST registrations once per client. */
export function useDocumentRegistrations(clientId: string | null | undefined): DocumentRegistrations {
  const [list, setList] = useState<ClientGstRegistration[]>([]);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    setList([]);
    setFailed(null);
    if (!clientId) return;
    let cancelled = false;
    api.clientGstRegistrations.list(clientId)
      .then((res) => {
        if (cancelled) return;
        if (!res.success) throw new Error(res.error ?? "Couldn't read the registrations.");
        setList(arrayOrEmpty<ClientGstRegistration>(res.data));
      })
      .catch((e) => {
        if (!cancelled) setFailed(e instanceof Error && e.message ? e.message : "Couldn't read the registrations.");
      });
    return () => { cancelled = true; };
  }, [clientId]);
  return { list, failed };
}

export function DocumentRegistrationField({
  id, registrations, stored, value, onChange, disabled, note, follows, receiving = false,
}: {
  id: string;
  registrations: DocumentRegistrations;
  /** What the document stores now (null: the main registration). */
  stored: string | null | undefined;
  /** What the box shows (the person's choice, or `shownGstin`). */
  value: string | null;
  onChange: (gstin: string) => void;
  disabled?: boolean;
  /** One sentence under the box, e.g. why it cannot be changed. */
  note?: string | null;
  /** Set for a note linked to the invoice or bill it corrects: the server records it under that document's registration, so no
   *  box is offered and this sentence says so. */
  follows?: string | null;
  /** A supplier's bill or note, which an Input Service Distributor may receive too. */
  receiving?: boolean;
}) {
  if (registrations.failed) {
    return (
      <p role="status" className="text-3xs text-state-attention">
        Couldn&apos;t read this client&apos;s GST registrations ({registrations.failed}), so the registration cannot be chosen
        here. The document keeps the registration it has.
      </p>
    );
  }
  if (!offersAChoice(registrations.list, stored, receiving)) return null;
  if (follows) {
    return (
      <div>
        <p className="block text-xs font-medium text-ps-label mb-1">GST registration</p>
        <p className="text-3xs text-ps-hint">{follows}</p>
      </div>
    );
  }
  const options = documentOptions(registrations.list, stored, receiving);
  return (
    <div>
      <label htmlFor={id} className="block text-xs font-medium text-ps-label mb-1">GST registration</label>
      <select id={id} value={value ?? shownGstin(registrations.list, stored) ?? ""} disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand disabled:opacity-50">
        {options.map((r) => <option key={r.gstin} value={r.gstin}>{registrationOptionLabel(r)}</option>)}
      </select>
      {note && <p className="mt-1 text-3xs text-ps-hint">{note}</p>}
    </div>
  );
}

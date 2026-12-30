/**
 * Which of the client's GST registrations an invoice or a note is issued under (POST-B-091).
 *
 * The owner decided on 29 November 2026 that each document names its registration, defaulting to the client's main one. The
 * server stores nothing for the main registration and the GSTIN for an additional one, refuses a GSTIN the client does not hold,
 * and supplies the document from the chosen registration's state (`services/document_registration.py`). This module decides
 * nothing of that: the list and its order (main first) are the server's, and what lives here is only what a screen shows and what
 * a request carries, kept in one place so the three editors cannot differ.
 *
 *   1. A CHOICE IS OFFERED ONLY WHERE THERE IS ONE: two or more registrations that issue tax invoices (`files_gstr1_and_3b`, the
 *      server's boolean, or a non-resident taxable person's, whose one return is GSTR-5: POST-A-966). A client with one registration sees nothing new and sends nothing. A supplier's bill or note is
 *      RECEIVED, so there an Input Service Distributor is a choice too (`receiving`).
 *   2. NOTHING IS SENT UNLESS THE CHOICE CHANGES WHAT IS STORED. A new document under the main registration sends no
 *      registration (the server's default); an edit that goes back to the main registration sends the main GSTIN, because a
 *      null on an edit reads "not sent".
 *   3. THE STATE THE PREVIEW USES IS THE REGISTRATION'S. The IGST against CGST and SGST shown on screen follows the chosen
 *      additional registration's state, as the server's does; for the main registration it is the client's own state, as before.
 */

/** The subset of the server's registration row this module reads. */
export interface DocumentRegistrationOption {
  gstin: string;
  state_code: string;
  label: string;
  is_primary: boolean;
  effective_to?: string | null;
  files_gstr1_and_3b: boolean;
  /** An Input Service Distributor: it receives bills for services and shares their credit, and issues no tax invoice (POST-B-102). */
  files_gstr6?: boolean;
  /** A non-resident taxable person: it issues tax invoices and declares them in a GSTR-5 (POST-A-966). */
  files_gstr5?: boolean;
}

function norm(gstin: string | null | undefined): string {
  return (gstin ?? "").trim().toUpperCase();
}

/** The registrations a document may be issued under, or `receiving` a supplier's document: those that issue tax invoices, and a
 *  distributor for a supplier's, in the server's order; and the one the document already carries if it is not among them (it is
 *  shown, never silently replaced). */
export function documentOptions(list: readonly DocumentRegistrationOption[], stored: string | null | undefined,
                                receiving = false): DocumentRegistrationOption[] {
  const out = list.filter((r) => r.files_gstr1_and_3b || r.files_gstr5 === true || (receiving && r.files_gstr6 === true));
  const kept = list.find((r) => norm(r.gstin) === norm(stored));
  if (kept && !out.includes(kept)) out.push(kept);
  return out;
}

/** Whether the person has a choice to make. */
export function offersAChoice(list: readonly DocumentRegistrationOption[], stored: string | null | undefined, receiving = false): boolean {
  return documentOptions(list, stored, receiving).length > 1;
}

/** The GSTIN the box shows: what the document stores, or the main registration's (none stored is the main one). */
export function shownGstin(list: readonly DocumentRegistrationOption[], stored: string | null | undefined): string | null {
  if (norm(stored)) return norm(stored);
  return list.find((r) => r.is_primary)?.gstin ?? null;
}

/** The state the document is supplied from: the chosen ADDITIONAL registration's, or the client's own for the main one. */
export function supplierStateFor(list: readonly DocumentRegistrationOption[], chosen: string | null | undefined,
                                 clientStateCode: string): string {
  const reg = list.find((r) => norm(r.gstin) === norm(chosen));
  return reg && !reg.is_primary ? reg.state_code : clientStateCode;
}

/** What a request carries for the registration: the chosen GSTIN when it changes what is stored, otherwise nothing. */
export function registrationPayload(list: readonly DocumentRegistrationOption[], chosen: string | null | undefined,
                                    stored: string | null | undefined): { registration_gstin?: string } {
  const want = norm(chosen);
  if (!want) return {};
  const reg = list.find((r) => norm(r.gstin) === want);
  const storedNow = norm(stored);
  const wantStored = reg?.is_primary ? "" : want;
  if (wantStored === storedNow) return {};
  return { registration_gstin: want };
}

/** One line for an option: the server's label (which names the main registration), and when it ended. */
export function registrationOptionLabel(r: DocumentRegistrationOption): string {
  const bits = [r.label || r.gstin];
  if (r.effective_to) bits.push(`ended ${r.effective_to}`);
  return bits.join(" — ");
}

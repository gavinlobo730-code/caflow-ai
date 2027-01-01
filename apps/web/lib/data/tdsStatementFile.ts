/**
 * The TDS statement file: who signs it, and the file itself (POST-B-132). Every rule and every sentence is the server's
 * (`routers/tds_statement_file.py`); this carries the answers there and back.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. The file is downloaded and furnished by the CA; nothing is transmitted.
 */
import { objectWithLists } from "@/lib/api/shape";
import { authedFetch } from "@/lib/data/tds";
import type { Answer, Body } from "@/lib/api/contract";

export interface TdsSignatory {
  name: string;
  designation: string;
  pan: string;
  address: string;
  city: string;
  state: string;
  pincode: string;
  email: string;
  mobile: string;
  /** The format's one-letter code for the kind of deductor, where the CA chose it; null leaves it to the client's own record. */
  deductor_category: string | null;
}

export interface TdsStatementFileDetails {
  form: string;
  built: boolean;
  /** The older layout asks whether either address changed since the last statement; the 2026 one does not. */
  asks_about_addresses: boolean;
  person: TdsSignatory | null;
  category_from_record: string | null;
  categories: { code: string; label: string }[];
  states: string[];
  last_furnished: { financial_year: string; quarter: string; token: string } | null;
  checked_as_far_as: string;
}

/** What a statement still asks about one person on it: which of the three, and what kind of person their PAN allows. The statement of payments to non-residents asks of a
 *  supplier and the one of tax collected asks of a customer, and the answer is kept on that record. */
export interface TdsSupplierAsk {
  vendor_id?: string;
  customer_id?: string;
  name: string;
  asks: ("status" | "opts_out" | "grossed_up")[];
  statuses: { code: number; label: string }[];
}

export interface TdsSupplierAnswers {
  status: number | null;
  opts_out: boolean | null;
  grossed_up: boolean | null;
}

export interface TdsStatementFile {
  form: string;
  filename: string | null;
  text: string | null;
  stops: string[];
  notes: string[];
  asks: TdsSupplierAsk[];
  challans: number;
  rows: number;
  checked_as_far_as: string;
}

/** A type and not an interface, so it can be handed to URLSearchParams as it is. */
export type TdsStatementAsk = {
  client_id: string;
  financial_year: string;
  quarter: Body<"POST /api/tds/statement-file">["quarter"];
  return_type: Answer<"POST /api/tds/statement-file", "return_type">;
};

/** What the statement asks that no posted document says. Null means nobody has answered, and the server then asks for it. */
export interface TdsFilingAnswers {
  filed_before: boolean | null;
  previous_token: string;
  deductor_moved: boolean | null;
  responsible_moved: boolean | null;
}

const UNREADABLE = "The answer came back in a shape this screen cannot read. Try again.";

export async function fetchTdsStatementFileDetails(ask: TdsStatementAsk): Promise<TdsStatementFileDetails> {
  const resp = await authedFetch<TdsStatementFileDetails>(`/api/tds/statement-file?${new URLSearchParams({ ...ask })}`);
  if (!resp.success) throw new Error(resp.error ?? "Could not read who signs this statement.");
  const shaped = objectWithLists<TdsStatementFileDetails>(resp.data, "categories", "states");
  if (!shaped) throw new Error(UNREADABLE);
  return shaped;
}

export async function saveTdsSignatory(clientId: string, person: TdsSignatory): Promise<TdsSignatory> {
  const resp = await authedFetch<TdsSignatory>("/api/tds/statement-file/person", {
    method: "PUT", body: JSON.stringify({ client_id: clientId, ...person } satisfies Body<"PUT /api/tds/statement-file/person">),
  });
  if (!resp.success) throw new Error(resp.error ?? "The details were not saved.");
  return resp.data;
}

/** Which record a question is about. */
export const askedOf = (ask: TdsSupplierAsk): string => ask.customer_id ?? ask.vendor_id ?? "";

/** Keeps what the CA said about a supplier, or about a buyer, on that record, so it is asked once. */
export async function saveTdsSupplierAnswers(clientId: string, ask: TdsSupplierAsk, answers: TdsSupplierAnswers): Promise<void> {
  const resp = ask.customer_id
    ? await authedFetch<unknown>("/api/tds/statement-file/customer", {
      method: "PUT", body: JSON.stringify({ client_id: clientId, customer_id: ask.customer_id, status: answers.status, opts_out: answers.opts_out } satisfies Body<"PUT /api/tds/statement-file/customer">),
    })
    : await authedFetch<unknown>("/api/tds/statement-file/supplier", {
      method: "PUT", body: JSON.stringify({ client_id: clientId, vendor_id: askedOf(ask), ...answers } satisfies Body<"PUT /api/tds/statement-file/supplier">),
    });
  if (!resp.success) throw new Error(resp.error ?? "The answers were not saved.");
}

/** Asks for the file. It saves nothing, so a request that got no answer is asked again and not checked for. */
export async function buildTdsStatementFile(ask: TdsStatementAsk, answers: TdsFilingAnswers): Promise<TdsStatementFile> {
  const resp = await authedFetch<TdsStatementFile>("/api/tds/statement-file", {
    method: "POST", body: JSON.stringify({ ...ask, ...answers } satisfies Body<"POST /api/tds/statement-file">),
  }, "read");
  if (!resp.success) throw new Error(resp.error ?? "The statement file could not be prepared.");
  const shaped = objectWithLists<TdsStatementFile>(resp.data, "stops", "notes", "asks");
  if (!shaped) throw new Error(UNREADABLE);
  return shaped;
}

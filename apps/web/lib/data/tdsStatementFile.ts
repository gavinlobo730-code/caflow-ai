/**
 * The TDS statement file: who signs it, and the file itself (POST-B-132). Every rule and every sentence is the server's
 * (`routers/tds_statement_file.py`); this carries the answers there and back.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. The file is downloaded and furnished by the CA; nothing is transmitted.
 */
import { objectWithLists } from "@/lib/api/shape";
import { authedFetch } from "@/lib/data/tds";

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

export interface TdsStatementFile {
  form: string;
  filename: string | null;
  text: string | null;
  stops: string[];
  notes: string[];
  challans: number;
  rows: number;
  checked_as_far_as: string;
}

export interface TdsStatementAsk {
  client_id: string;
  financial_year: string;
  quarter: string;
  return_type: string;
}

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
    method: "PUT", body: JSON.stringify({ client_id: clientId, ...person }),
  });
  if (!resp.success) throw new Error(resp.error ?? "The details were not saved.");
  return resp.data;
}

/** Asks for the file. It saves nothing, so a request that got no answer is asked again and not checked for. */
export async function buildTdsStatementFile(ask: TdsStatementAsk, answers: TdsFilingAnswers): Promise<TdsStatementFile> {
  const resp = await authedFetch<TdsStatementFile>("/api/tds/statement-file", {
    method: "POST", body: JSON.stringify({ ...ask, ...answers }),
  }, "read");
  if (!resp.success) throw new Error(resp.error ?? "The statement file could not be prepared.");
  const shaped = objectWithLists<TdsStatementFile>(resp.data, "stops", "notes");
  if (!shaped) throw new Error(UNREADABLE);
  return shaped;
}

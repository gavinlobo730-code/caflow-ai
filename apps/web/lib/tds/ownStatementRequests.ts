/** What the Property, rent and large payments tab asks of the server (POST-A-592). Each address is written out. */
import { apiCall, apiGet, getAuthToken } from "@/lib/invoices/shared";
import { objectOrNull, objectWithLists } from "@/lib/api/shape";
import type { OwnStatement, OwnStatements } from "@/lib/tds/ownStatements";
import type { Body } from "@/lib/api/contract";

const FAILED = "That could not be done. Please try again.";
const ODD = "The answer came back in a form this screen cannot read.";

async function asked(address: string, method: "POST" | "PUT" | "DELETE", body?: unknown): Promise<unknown> {
  const res = await apiCall(address, method, body, await getAuthToken());
  if (!res.success) throw new Error(res.error ?? FAILED);
  return res.data;
}

function one(data: unknown): OwnStatement {
  const row = objectWithLists<OwnStatement>(data, "payees", "boxes");
  if (!row) throw new Error(ODD);
  return row;
}

export async function readOwnStatements(clientId: string): Promise<OwnStatements> {
  const res = await apiGet(`/api/tds/challan-statements/${clientId}`, await getAuthToken());
  if (!res.success) throw new Error(res.error ?? FAILED);
  const got = objectWithLists<OwnStatements>(res.data, "statements");
  if (!got) throw new Error(ODD);
  return got;
}

export async function keepOwnStatement(clientId: string, id: string | null, statement: Body<"POST /api/tds/challan-statements/{client_id}">["statement"]): Promise<OwnStatement> {
  return one(id
    ? await asked(`/api/tds/challan-statements/${clientId}/${id}`, "PUT", { statement } satisfies Body<"PUT /api/tds/challan-statements/{client_id}/{statement_id}">)
    : await asked(`/api/tds/challan-statements/${clientId}`, "POST", { statement } satisfies Body<"POST /api/tds/challan-statements/{client_id}">));
}

export async function removeOwnStatement(clientId: string, id: string): Promise<void> {
  await asked(`/api/tds/challan-statements/${clientId}/${id}`, "DELETE");
}

export interface FiledAnswer { statement: OwnStatement; calendar: { closed: boolean; message: string } | null }

export async function recordOwnStatementFiled(clientId: string, id: string, said: Body<"POST /api/tds/challan-statements/{client_id}/{statement_id}/filed">): Promise<FiledAnswer> {
  const got = objectOrNull<FiledAnswer>(await asked(`/api/tds/challan-statements/${clientId}/${id}/filed`, "POST",
    said satisfies Body<"POST /api/tds/challan-statements/{client_id}/{statement_id}/filed">));
  if (!got) throw new Error(ODD);
  return { ...got, statement: one(got.statement) };
}

export async function reopenOwnStatement(clientId: string, id: string): Promise<OwnStatement> {
  return one(await asked(`/api/tds/challan-statements/${clientId}/${id}/reopen`, "POST"));
}

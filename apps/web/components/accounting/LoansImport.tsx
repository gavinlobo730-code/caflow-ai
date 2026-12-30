"use client";

/** A client's loans, or its fixed deposits, from a spreadsheet, each recorded by the route its form uses (POST-B-213). `lib/imports/loansAndDeposits` reads the rows. */
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportMeta, ImportResult, ImportRow } from "@/components/CsvImportModal";
import { importRowKeys, wasReplayed } from "@/lib/api/importRowKeys";
import { buildDeposits, buildLoans, depositColumns, loanColumns, type NamedClient } from "@/lib/imports/loansAndDeposits";
import { apiCall, getAuthToken } from "@/lib/invoices/shared";
import type { Body } from "@/lib/api/contract";

/** One row of the file, who it is with, and how it is recorded: each kind by its own route, held to what that route takes. */
interface Row { row: number; who: string; body: object; send: (token: string | undefined, saveKey: string) => ReturnType<typeof apiCall> }
type Read = (...file: [rows: ImportRow[], clients: NamedClient[], clientId?: string, rowNumbers?: number[]]) => { rows: Row[]; errors: string[] };

const loans: Read = (...file) => {
  const { records, errors } = buildLoans(...file);
  return { errors, rows: records.map(({ row, body }) => ({ row, who: body.lender_name, body,
    send: (token, saveKey) => apiCall("/api/accounting/loans", "POST", body satisfies Body<"POST /api/accounting/loans">, token, { saveKey }) })) };
};
const deposits: Read = (...file) => {
  const { records, errors } = buildDeposits(...file);
  return { errors, rows: records.map(({ row, body }) => ({ row, who: body.bank_name, body,
    send: (token, saveKey) => apiCall("/api/accounting/fixed-deposits", "POST", body satisfies Body<"POST /api/accounting/fixed-deposits">, token, { saveKey }) })) };
};
const KINDS = {
  loans: { title: "Import Loans", file: "loans-template.csv", columns: loanColumns, read: loans },
  fd: { title: "Import Fixed Deposits", file: "fixed-deposits-template.csv", columns: depositColumns, read: deposits },
} as const;

export function LoansImport({ kind, clientId, clients, onClose, onImported }: { kind: keyof typeof KINDS; clientId?: string; clients: NamedClient[]; onClose: () => void; onImported: () => void }) {
  const k = KINDS[kind];
  async function importThem(file: ImportRow[], meta?: ImportMeta): Promise<ImportResult> {
    const { rows, errors } = k.read(file, clients, clientId, meta?.rowNumbers);
    const token = await getAuthToken();
    const keys = await importRowKeys(kind === "loans" ? "loan" : "fixed-deposit", clientId ?? "firm", rows.map((r) => r.body));
    const already: string[] = [];
    let imported = 0;
    for (const [i, { row, who, send }] of rows.entries()) {
      const res = await send(token, keys[i]);
      if (!res.success) errors.push(`Row ${row}, ${who}: ${res.error ?? "not recorded"}`);
      else if (wasReplayed(res.data)) already.push(`Row ${row}, ${who}`);
      else imported++;
    }
    if (imported) onImported();
    return { imported, errors, skipped: already.length, skippedDetail: already };
  }
  return <CsvImportModal title={k.title} columns={k.columns(!!clientId)} templateFilename={k.file} onImport={importThem} onClose={onClose} skippedHeading="Already recorded by an earlier run of this file" />;
}

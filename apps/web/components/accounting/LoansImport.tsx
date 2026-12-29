"use client";

/** A client's loans, or its fixed deposits, from a spreadsheet, each recorded by the route its form uses (POST-B-213). `lib/imports/loansAndDeposits` reads the rows. */
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportMeta, ImportResult, ImportRow } from "@/components/CsvImportModal";
import { importRowKeys, wasReplayed } from "@/lib/api/importRowKeys";
import { buildDeposits, buildLoans, depositColumns, loanColumns, type NamedClient } from "@/lib/imports/loansAndDeposits";
import { apiCall, getAuthToken } from "@/lib/invoices/shared";

const KINDS = {
  loans: { title: "Import Loans", file: "loans-template.csv", columns: loanColumns, build: buildLoans, path: "/api/accounting/loans", who: "lender_name" },
  fd: { title: "Import Fixed Deposits", file: "fixed-deposits-template.csv", columns: depositColumns, build: buildDeposits, path: "/api/accounting/fixed-deposits", who: "bank_name" },
} as const;

export function LoansImport({ kind, clientId, clients, onClose, onImported }: { kind: keyof typeof KINDS; clientId?: string; clients: NamedClient[]; onClose: () => void; onImported: () => void }) {
  const k = KINDS[kind];
  async function importThem(rows: ImportRow[], meta?: ImportMeta): Promise<ImportResult> {
    const { records, errors } = k.build(rows, clients, clientId, meta?.rowNumbers);
    const token = await getAuthToken();
    const keys = await importRowKeys(kind === "loans" ? "loan" : "fixed-deposit", clientId ?? "firm", records.map((r) => r.body));
    const already: string[] = [];
    let imported = 0;
    for (const [i, { row, body }] of records.entries()) {
      const res = await apiCall(k.path, "POST", body, token, { saveKey: keys[i] });
      if (!res.success) errors.push(`Row ${row}, ${String(body[k.who])}: ${res.error ?? "not recorded"}`);
      else if (wasReplayed(res.data)) already.push(`Row ${row}, ${String(body[k.who])}`);
      else imported++;
    }
    if (imported) onImported();
    return { imported, errors, skipped: already.length, skippedDetail: already };
  }
  return <CsvImportModal title={k.title} columns={k.columns(!!clientId)} templateFilename={k.file} onImport={importThem} onClose={onClose} skippedHeading="Already recorded by an earlier run of this file" />;
}

"use client";

/**
 * Ask for an export prepared in the background, one of five kinds, for one client or for the whole firm (POST-A-205).
 *
 * They are separate files and not one because each is handed to different people: a client that leaves is given its books, never the payroll by accident. A kind whose
 * permission the person does not hold is not offered; the server asks again, and one export at a time per firm is its rule and its sentence.
 */
import { useState } from "react";
import { api, type DataExportKind } from "@/lib/api";
import { usePermissions } from "@/lib/auth/AuthContext";
import { failureSentence } from "@/lib/api/failureSentence";
import { Button } from "@/components/ui/button";

export const EXPORT_KINDS: { kind: DataExportKind; title: string; asks: string | null; client: string; firm: string }[] = [
  { kind: "books", title: "Books", asks: null,
    client: "The ledgers, vouchers, returns and registers, as CSV files with a trial balance made from them.",
    firm: "Every client's books as CSV files, with the practice's own records about each client and the firm's people, leads and templates." },
  { kind: "statements", title: "Statements", asks: "accounting",
    client: "Trial balance, profit and loss, balance sheet, cash flow and day book for every year, as PDF and Excel.",
    firm: "Every client's trial balance, profit and loss, balance sheet, cash flow and day book for every year, as PDF and Excel. It can take a while." },
  { kind: "payroll", title: "Payroll", asks: "payroll",
    client: "Employees, runs, payslips, declarations and the papers kept with employees. It names what each person earns: hand it over with care.",
    firm: "Every client's payroll, with the papers kept with employees. It names what each person earns: keep it with care." },
  { kind: "documents", title: "Documents", asks: "document",
    client: "The files kept for this client, in folders, with an index of what each one is.",
    firm: "The files kept for every client, in folders, with an index of what each one is." },
  { kind: "edit_log", title: "Edit log", asks: "audit",
    client: "Who changed what in this client's records, and when, with the record before and after.",
    firm: "Who changed what and when, with the record before and after: one file for each client and one for the firm." },
];

export function AskForExport({ clientId, onAsked }: { clientId: string | null; onAsked: () => void }) {
  const { can } = usePermissions();
  const [asking, setAsking] = useState<DataExportKind | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function ask(kind: DataExportKind) {
    if (asking) return;
    setAsking(kind);
    setError(null);
    try {
      const res = await api.dataExport.askJob(clientId, kind);
      if (!res?.success) throw new Error(res?.error || "The export was not asked for.");
      onAsked();
    } catch (e) {
      setError(failureSentence(e, "The export was not asked for.", "write"));
    } finally {
      setAsking(null);
    }
  }

  return (
    <div className="space-y-2">
      <ul className="divide-y divide-ps-border rounded-lg border border-ps-border">
        {EXPORT_KINDS.filter((k) => !k.asks || can(k.asks, "read")).map((k) => (
          <li key={k.kind} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0">
              <p className="text-sm font-medium text-ps-ink">{k.title}</p>
              <p className="text-xs text-ps-label">{clientId ? k.client : k.firm}</p>
            </div>
            <Button variant="plain" size="none" spinner={false} disabled={asking !== null} onClick={() => ask(k.kind)} aria-label={`Prepare ${k.title.toLowerCase()}`}
              className="shrink-0 rounded-lg border border-ps-border px-3 py-1.5 text-xs text-ps-body hover:bg-ps-bg disabled:opacity-50">
              {asking === k.kind ? "Asking…" : "Prepare"}
            </Button>
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
    </div>
  );
}

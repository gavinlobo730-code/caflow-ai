"use client";

import { useState } from "react";
import { Download, Loader2 } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth, usePermissions } from "@/lib/auth/AuthContext";
import { exportErrorMessage } from "@/lib/export/reportExport";
import Link from "next/link";
import { AskForExport } from "@/components/exports/AskForExport";

/**
 * "Take this client's books with you": one ZIP of CSV files with a manifest (POST-A-205, slice 1).
 *
 * A PARTNER'S, and the server decides it (`firm:admin` AND the Partner role, the client scope and the two-factor guard); this card only does not offer the
 * button to anyone the server would refuse. It says what is in the file and what is NOT, because an export that looks complete and is not is worse than none; the
 * manifest inside names every file. A client too large to read in one request is refused in words, which are shown as they come, and is prepared in the
 * background instead, as payroll, the documents and the edit log always are.
 */
export default function BooksExportCard({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const { userRole } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [queued, setQueued] = useState(false);

  if (userRole !== "Partner" || !can("firm", "admin")) return null;

  async function run() {
    if (busy) return;
    setBusy(true);
    setError(null);
    setProblem(null);
    setDone(false);
    try {
      const headers = await api.dataExport.clientBooks(clientId);
      setDone(true);
      setProblem(headers.get("X-Export-Problems"));
    } catch (e) {
      setError(exportErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm" data-testid="books-export-card">
      <div className="px-5 py-4 border-b border-ps-border">
        <p className="text-xs font-semibold text-ps-body">Take this client&apos;s books with you</p>
        <p className="text-3xs text-ps-hint mt-0.5">A Partner&apos;s download, logged each time. One ZIP of CSV files and a manifest that names every file with its row count and checksum.</p>
      </div>
      <div className="px-5 py-4 space-y-3">
        <p className="text-2xs text-ps-label">
          <span className="font-medium">In it:</span> the chart of accounts, customers and vendors, every journal entry, sales and purchase documents, receipts and
          payments, TDS, fixed assets, stock, manufacturing, the bank, GST, income tax, company law and the year end, with a trial balance made from the files so the
          books can be checked without us. A part you are blocked from on the Team screen is left out and named.
        </p>
        <p className="text-2xs text-ps-label">
          <span className="font-medium">Not in it:</span> statements as PDF and Excel, payroll, uploaded documents and the edit log, which are exports of their own
          below; and what was filed on a government portal. The manifest inside the file names every file with its row count.
        </p>
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={run}
            disabled={busy || !clientId}
            className="inline-flex items-center gap-1.5 text-2xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label disabled:opacity-50"
          >
            {busy ? <Loader2 size={12} className="animate-spin" /> : <Download size={12} />}
            {busy ? "Preparing the files…" : "Download books (CSV)"}
          </button>
          {done && !error && <span className="text-3xs text-ps-label">Downloaded. Check manifest.json inside the file before relying on it.</span>}
        </div>
        {problem && (
          <p role="alert" className="text-3xs text-state-problem">
            The export found a problem in itself: {problem}. Open manifest.json in the file for what it is.
          </p>
        )}
        {error && (
          <p role="alert" className="text-3xs text-state-problem">
            {error}
          </p>
        )}
        <div className="space-y-2 border-t border-ps-border pt-3">
          <p className="text-2xs font-semibold text-ps-body">Or have it prepared in the background</p>
          <AskForExport clientId={clientId} onAsked={() => setQueued(true)} />
          {queued && (
            <p role="status" className="text-2xs text-ps-label">
              Asked for. You download it on <Link href="/settings/data-export" className="text-link underline">Settings, Data export</Link>, where it is kept for seven days.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

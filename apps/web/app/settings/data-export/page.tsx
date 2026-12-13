"use client";

/**
 * Data export (POST-A-205, slice 5): a Partner takes the whole firm's books with them, prepared in the background and kept for seven
 * days. What each client's part holds is that client's books export, the same one a client's Reports page offers; the file's
 * manifest names every file and every client left out, with the reason.
 */
import { useState } from "react";
import { api } from "@/lib/api";
import { useAuth, usePermissions } from "@/lib/auth/AuthContext";
import { PageHeader } from "@/components/ui/page-header";
import { Button } from "@/components/ui/button";
import { ExportJobsPanel } from "@/components/exports/ExportJobsPanel";

export default function DataExportPage() {
  const { userRole } = useAuth();
  const { can } = usePermissions();
  const mayExport = userRole === "Partner" && can("firm", "admin");
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [asked, setAsked] = useState(0);

  async function askForFirm() {
    setAsking(true);
    setError(null);
    try {
      const res = await api.dataExport.askJob(null);
      if (!res?.success) throw new Error(res?.error || "The export was not asked for.");
      setAsked((n) => n + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The export was not asked for.");
    } finally {
      setAsking(false);
    }
  }

  return (
    <div className="p-4 sm:p-6 max-w-3xl mx-auto space-y-5">
      <PageHeader back={{ href: "/settings", label: "Settings" }} title="Data export"
        subtitle="Take the firm's books with you: every client's books as CSV files with a manifest, in one file, prepared in the background." />
      <section className="rounded-xl border border-ps-border bg-white p-4 shadow-sm sm:p-5 space-y-3">
        <p className="text-xs text-ps-label">
          Each client&apos;s part is that client&apos;s books export: the ledgers and vouchers, parties, sales and purchases, TDS, fixed assets,
          stock, the bank, GST and income tax, with a trial balance made from the files. Not in it yet: payroll, uploaded documents and
          statement files, the audit log and PDFs. A client too large for one export, or a part you are blocked from, is left out and named.
          Asking and downloading are logged, and the file is removed after seven days.
        </p>
        {mayExport ? (
          <Button variant="plain" size="none" spinner={false} disabled={asking} onClick={askForFirm}
            className="rounded-lg bg-gold px-4 py-2 text-sm font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-50">
            {asking ? "Asking…" : "Prepare the whole firm's books"}
          </Button>
        ) : (
          <p className="text-xs text-ps-hint">Only a Partner can export the firm&apos;s books.</p>
        )}
        {error && <p role="alert" className="text-sm text-state-problem">{error}</p>}
      </section>
      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-ps-body">Prepared exports</h2>
        {mayExport && <ExportJobsPanel refreshKey={asked} />}
      </section>
    </div>
  );
}

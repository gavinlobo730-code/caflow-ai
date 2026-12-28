"use client";

/**
 * Data export (POST-A-205): a Partner takes what the firm holds with them, prepared in the background and kept for seven days. Four exports, each asking its own
 * permission. What each client's part holds is that client's own export, the same one a client's Reports page offers; the file's manifest names every file and every
 * client left out, with the reason.
 */
import { useState } from "react";
import { useAuth, usePermissions } from "@/lib/auth/AuthContext";
import { PageHeader } from "@/components/ui/page-header";
import { AskForExport } from "@/components/exports/AskForExport";
import { ExportJobsPanel } from "@/components/exports/ExportJobsPanel";

export default function DataExportPage() {
  const { userRole } = useAuth();
  const { can } = usePermissions();
  const mayExport = userRole === "Partner" && can("firm", "admin");
  const [asked, setAsked] = useState(0);

  return (
    <div className="p-4 sm:p-6 max-w-3xl mx-auto space-y-5">
      <PageHeader back={{ href: "/settings", label: "Settings" }} title="Data export"
        subtitle="Take what your firm holds with you, in files any computer opens. Each is prepared in the background." />
      <section className="rounded-xl border border-ps-border bg-white p-4 shadow-sm sm:p-5 space-y-3">
        <h2 className="text-sm font-semibold text-ps-body">The whole firm</h2>
        <p className="text-xs text-ps-label">
          One at a time. A client too large for one export, or a part you are blocked from, is left out and named. What was filed on a government portal is the
          portal&apos;s, and is not here. Asking and downloading are logged, and the files are removed after seven days. For one client, use that client&apos;s Reports.
        </p>
        {mayExport ? <AskForExport clientId={null} onAsked={() => setAsked((n) => n + 1)} /> : (
          <p className="text-xs text-ps-hint">Only a Partner can export what the firm holds.</p>
        )}
      </section>
      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-ps-body">Prepared exports</h2>
        {mayExport && <ExportJobsPanel refreshKey={asked} />}
      </section>
    </div>
  );
}

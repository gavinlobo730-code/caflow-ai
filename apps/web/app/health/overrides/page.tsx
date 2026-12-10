"use client";

import { SlidersHorizontal } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";

export default function OverrideControlsPage() {

  // Overrides are per-client — this page shows a brief explanation and links to health dashboard
  return (
    <div className="p-4 sm:p-6 space-y-5 bg-ps-bg min-h-full">
      <PageHeader
        icon={<SlidersHorizontal size={20} className="text-brand" />}
        title="Override Controls"
        subtitle="Manage health score overrides per client"
      />
      <Card className="bg-white border-ps-border shadow-sm">
        <CardContent className="p-4 sm:p-6 space-y-4">
          <p className="text-sm text-ps-body">
            Health score overrides are managed at the individual client level.
            Navigate to a client&apos;s Health tab to add or remove overrides for specific dimensions.
          </p>
          <ul className="space-y-2 text-sm text-ps-label">
            <li className="flex items-start gap-2">
              <span className="text-brand mt-0.5">→</span>
              Go to <strong className="text-ps-ink">Clients</strong> and select a client
            </li>
            <li className="flex items-start gap-2">
              <span className="text-brand mt-0.5">→</span>
              Navigate to the <strong className="text-ps-ink">Health</strong> tab
            </li>
            <li className="flex items-start gap-2">
              <span className="text-brand mt-0.5">→</span>
              Click <strong className="text-ps-ink">Add Override</strong> to set a dimension-level override with a reason and expiry
            </li>
          </ul>
          <p className="text-xs text-ps-hint mt-2">
            Overrides allow CAs to manually adjust health dimension scores when the automated calculation doesn&apos;t reflect the true client risk — e.g., a compliance issue is already being resolved.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}

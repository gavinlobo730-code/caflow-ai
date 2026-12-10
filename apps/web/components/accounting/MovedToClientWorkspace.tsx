"use client";

/**
 * Phase 3 cleanup — firm-level accounting screens have been retired.
 *
 * Accounting now flows exclusively through the client workspace
 * (Client → Accounting), with the firm's own books represented as the internal
 * "practice" client. This notice replaces the old duplicate firm-level pages so
 * existing links don't 404; it performs no data access.
 */

import Link from "next/link";
import { ArrowRight, Building2 } from "lucide-react";
import { PageHeader } from "@/components/ui/page-header";

export default function MovedToClientWorkspace({
  feature,
  tab,
  section = "Accounting",
  note = "Each client's figures are worked out by the server from that client's own books; the firm's own books are the practice client.",
}: {
  feature: string;
  tab?: string;
  /** The client section the feature is a tab of (POST-A-678 moved MSME §43B(h) to Purchases). */
  section?: string;
  /** What the client's copy does, said after the way to it. */
  note?: string;
}) {
  return (
    <div className="p-4 sm:p-6 max-w-2xl mx-auto space-y-6">
      <PageHeader
        back={{ href: "/accounting", label: "Accounting" }}
        title={feature}
      />

      <div className="bg-white rounded-xl border border-ps-border p-8 text-center space-y-4 shadow-sm">
        <div className="w-11 h-11 rounded-full bg-brand-surface flex items-center justify-center mx-auto">
          <Building2 className="w-5 h-5 text-brand" />
        </div>
        <div className="space-y-1.5">
          <h2 className="text-sm font-semibold text-ps-ink">{feature} moved to the client workspace</h2>
          <p className="text-xs text-ps-hint max-w-md mx-auto">
            Open a client, then {section}{tab ? `, then ${tab}` : ""}. {note}
          </p>
        </div>
        <Link
          href="/clients"
          className="inline-flex items-center gap-1.5 text-xs font-medium px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover"
        >
          Choose a client <ArrowRight className="w-3.5 h-3.5" />
        </Link>
      </div>
    </div>
  );
}

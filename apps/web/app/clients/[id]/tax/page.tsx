"use client";

import { Suspense, type ComponentType } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { ArrowRight, AlertTriangle } from "lucide-react";
import { MODULES, FIRM_TOOLS, TOOLS_DRAWN_IN_CLIENT_TAX, firmToolHref } from "@/lib/tax/clientTaxDirectory";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

// The firm tools this page draws for its client (TOOLS_DRAWN_IN_CLIENT_TAX), each fetched when it is opened.
const DRAWN: Record<string, ComponentType<{ clientId?: string }>> = {
  ais: dynamic(() => import("@/components/tax/AisReview"), {
    ssr: false, loading: () => <LoadingRegion label="Opening the AIS review"><SkeletonText lines={4} /></LoadingRegion>,
  }),
  "section-80jjaa": dynamic(() => import("@/components/tax/Section80jjaa"), {
    ssr: false, loading: () => <LoadingRegion label="Opening the additional employee cost working"><SkeletonText lines={4} /></LoadingRegion>,
  }),
  "section-32": dynamic(() => import("@/components/tax/Section32Depreciation"), {
    ssr: false, loading: () => <LoadingRegion label="Opening the section 32 depreciation"><SkeletonText lines={4} /></LoadingRegion>,
  }),
  "book-to-tax": dynamic(() => import("@/components/tax/BookToTaxBridge"), {
    ssr: false, loading: () => <LoadingRegion label="Opening the book-to-tax bridge"><SkeletonText lines={4} /></LoadingRegion>,
  }),
  "advance-tax": dynamic(() => import("@/components/tax/AdvanceTaxTracker"), {
    ssr: false, loading: () => <LoadingRegion label="Opening the advance tax tracker"><SkeletonText lines={4} /></LoadingRegion>,
  }),
  "capital-gains": dynamic(() => import("@/components/tax/CapitalGains"), {
    ssr: false, loading: () => <LoadingRegion label="Opening capital gains"><SkeletonText lines={4} /></LoadingRegion>,
  }),
  deductions: dynamic(() => import("@/components/tax/DeductionsPlanner"), {
    ssr: false, loading: () => <LoadingRegion label="Opening the deductions planner"><SkeletonText lines={4} /></LoadingRegion>,
  }),
  "tax-audit": dynamic(() => import("@/components/tax/TaxAuditTracker"), {
    ssr: false, loading: () => <LoadingRegion label="Opening the tax audit tracker"><SkeletonText lines={4} /></LoadingRegion>,
  }),
  "form-3cd": dynamic(() => import("@/components/tax/Form3cdRegister"), {
    ssr: false, loading: () => <LoadingRegion label="Opening Form 3CD"><SkeletonText lines={4} /></LoadingRegion>,
  }),
  notices: dynamic(() => import("@/components/tax/ItNoticesTracker"), {
    ssr: false, loading: () => <LoadingRegion label="Opening the notices"><SkeletonText lines={4} /></LoadingRegion>,
  }),
};

// What the client answered for the income-tax season (POST-A-207), drawn here at `tax?tool=answers`: a client's own page, not a firm tool.
const ClientAnswers = dynamic(() => import("@/components/client-portal/ClientAnswers").then((m) => m.ClientAnswers), {
  ssr: false, loading: () => <LoadingRegion label="Opening the client's answers"><SkeletonText lines={4} /></LoadingRegion>,
});

export default function TaxPage() {
  return (
    <Suspense fallback={null}>
      <TaxLanding />
    </Suspense>
  );
}

/** One firm tool, drawn here for this client (the owner's rule of 11-12-2026, IST: it opens where the client is). */
function DrawnTool({ clientId, id }: { clientId: string; id: string }) {
  const tool = FIRM_TOOLS.find((t) => t.id === id)!;
  const Tool = DRAWN[id];
  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-4">
      <div>
        <h2 className="text-lg font-semibold text-ps-ink">{tool.title}</h2>
        <p className="text-xs text-ps-label mt-0.5">{tool.desc} · {tool.badge}</p>
      </div>
      <Tool clientId={clientId} />
    </div>
  );
}

function TaxLanding() {
  // Not useParams(): apps/web is a static export and Cloudflare's 200-rewrite
  // serves the pre-rendered "_placeholder" HTML for every real client URL, so
  // useParams().id is the literal string "_placeholder" — every card below then
  // pushed to /clients/_placeholder/tax/... , a dead route. useClientNav reads
  // the real UUID out of window.location.
  const { clientId } = useClientNav();
  const tool = useSearchParams().get("tool");
  if (tool && TOOLS_DRAWN_IN_CLIENT_TAX.includes(tool) && DRAWN[tool]) return <DrawnTool clientId={clientId} id={tool} />;
  const asked = MODULES.find((m) => m.href === `tax?tool=${tool}`);
  if (asked) {
    return (
      <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-4">
        <div>
          <h2 className="text-lg font-semibold text-ps-ink">{asked.title}</h2>
          <p className="text-xs text-ps-label mt-0.5">{asked.desc}</p>
        </div>
        <ClientAnswers clientId={clientId} purpose="itr" />
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 max-w-3xl mx-auto space-y-6">
      <div>
        <h2 className="text-sm font-semibold text-ps-ink">Income Tax</h2>
        <p className="text-xs text-ps-hint mt-0.5">
          Computation workspace, ITR preparation, and 26AS reconciliation
        </p>
      </div>

      <div className="flex items-center gap-2.5 bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3">
        <AlertTriangle size={14} className="text-state-attention flex-shrink-0" />
        <p className="text-xs font-medium text-state-attention">
          CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal.
          All computations and filings require explicit CA confirmation.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-3">
        {MODULES.map((mod) => {
          const Icon = mod.icon;
          return (
            <Link href={`/clients/${clientId}/${mod.href}`}
              key={mod.id}
              className="w-full bg-white rounded-xl border border-ps-border px-5 py-4 flex items-center gap-4 hover:bg-ps-bg hover:border-ps-border-strong text-left transition-colors group">
              <div className="w-10 h-10 rounded-lg border border-brand-light bg-brand-surface flex items-center justify-center flex-shrink-0">
                <Icon size={18} className="text-brand" />
              </div>
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2">
                  <p className="text-xs font-semibold text-ps-ink">{mod.title}</p>
                  <span className="text-3xs font-medium px-2 py-0.5 rounded-full bg-ps-muted text-ps-label">
                    {mod.badge}
                  </span>
                </div>
                <p className="text-2xs text-ps-label mt-0.5">{mod.desc}</p>
              </div>
              <ArrowRight size={14} className="text-ps-disabled flex-shrink-0 group-hover:text-ps-hint" />
            </Link>
          );
        })}
      </div>

      <div>
        <h2 className="text-sm font-semibold text-ps-ink">More income tax tools</h2>
        <p className="text-xs text-ps-hint mt-0.5">
          Opened here, for this client
        </p>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {FIRM_TOOLS.map((tool) => {
          const Icon = tool.icon;
          return (
            <Link
              key={tool.id}
              href={firmToolHref(clientId, tool)}
              className="w-full bg-white rounded-xl border border-ps-border px-4 py-3 flex items-center gap-3 hover:bg-ps-bg hover:border-ps-border-strong text-left transition-colors group"
            >
              <div className="w-9 h-9 rounded-lg border border-ps-border bg-ps-muted flex items-center justify-center flex-shrink-0">
                <Icon size={16} className="text-brand" />
              </div>
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2">
                  <p className="text-xs font-semibold text-ps-ink">{tool.title}</p>
                  <span className="text-3xs font-medium px-2 py-0.5 rounded-full bg-ps-muted text-ps-label">
                    {tool.badge}
                  </span>
                </div>
                <p className="text-2xs text-ps-label mt-0.5">{tool.desc}</p>
              </div>
              <ArrowRight size={13} className="text-ps-disabled flex-shrink-0 group-hover:text-ps-hint" />
            </Link>
          );
        })}
      </div>

      <div className="bg-ps-bg border border-ps-border rounded-xl p-4 space-y-2">
        <p className="text-xs font-semibold text-ps-body">Tax Filing Rules</p>
        <ul className="text-2xs text-ps-label space-y-1">
          <li>• Advance tax: 15 Jun (15%), 15 Sep (45%), 15 Dec (75%), 15 Mar (100%)</li>
          <li>• ITR due date (§139(1)): 31st July with no business or professional income; 31st August with such income where the accounts are not required to be audited (from FY 2025-26); 31st October for a company or where the accounts must be audited</li>
          <li>• Tax audit report (§44AB) due date: 30th September — one month before the ITR itself</li>
          <li>• ITR due date: 30th November where a §92E transfer-pricing report is required</li>
          <li>• All monetary values computed in integer paise — never floating point</li>
          <li>• Every adjustment requires evidence document attachment</li>
          <li>• Partner review mandatory before marking Ready for Filing</li>
        </ul>
      </div>
    </div>
  );
}

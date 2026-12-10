"use client";

import { Suspense } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import {
  FileText,
  Edit3,
  Send,
  CheckCircle,
  Clock,
  LayoutTemplate,
} from "lucide-react";
import { cn, isExactPath } from "@/lib/utils";

const ENGAGEMENTS_ITEMS = [
  { href: "/engagements", label: "All Engagements", icon: FileText, tabParam: null },
  { href: "/engagements?tab=draft", label: "Drafts", icon: Edit3, tabParam: "draft" },
  { href: "/engagements?tab=sent", label: "Awaiting Signature", icon: Send, tabParam: "sent" },
  { href: "/engagements?tab=signed", label: "Signed", icon: CheckCircle, tabParam: "signed" },
  { href: "/engagements?tab=expired", label: "Expired", icon: Clock, tabParam: "expired" },
  { href: "/engagements?tab=templates", label: "Templates", icon: LayoutTemplate, tabParam: "templates" },
];

function EngagementsPanelInner() {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const activeTab = searchParams.get("tab"); // null when on /engagements with no param

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="px-4 py-3 border-b border-white/10 shrink-0">
        <p className="text-sm font-semibold text-white">Engagements</p>
        <p className="text-2xs text-white/70 mt-0.5">
          Engagement Letters & Agreements
        </p>
      </div>

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto py-2 px-2">
        <p className="text-3xs font-semibold uppercase tracking-[0.08em] text-white/60 px-2 mb-1.5 mt-1">
          Navigate
        </p>
        <div className="space-y-0.5">
          {ENGAGEMENTS_ITEMS.map(({ href, label, icon: Icon, tabParam }) => {
            const active =
              tabParam === null
                ? isExactPath(pathname, "/engagements") && !activeTab // "All Engagements"
                : activeTab === tabParam;                              // tab-specific items
            return (
              <Link
                key={href}
                href={href}
                className={cn(
                  "flex items-center gap-2.5 px-2.5 py-2 rounded-[7px] text-xs font-medium transition-all duration-75",
                  active
                    ? "bg-white text-brand after:ml-auto after:h-1.5 after:w-1.5 after:shrink-0 after:rounded-full after:bg-gold"
                    : "text-white/80 hover:bg-white/10 hover:text-white"
                )}
              >
                <Icon
                  size={15}
                  className={cn(
                    "shrink-0",
                    active ? "text-brand" : "text-white/60"
                  )}
                />
                <span className="truncate">{label}</span>
              </Link>
            );
          })}
        </div>

        <div className="mt-4 mx-2 p-2.5 rounded-[7px] bg-white/10">
          <p className="text-2xs text-white/80 leading-relaxed">
            Create and manage{" "}
            <Link href="/engagements" className="font-medium text-white underline underline-offset-2">
              engagement letters
            </Link>{" "}
            for clients and prospects.
          </p>
        </div>
      </nav>
    </div>
  );
}

export function EngagementsPanel() {
  return (
    <Suspense fallback={<div className="flex flex-col h-full" />}>
      <EngagementsPanelInner />
    </Suspense>
  );
}

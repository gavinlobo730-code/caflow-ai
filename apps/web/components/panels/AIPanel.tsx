"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Sparkles, ShieldAlert, BarChart3, Brain, TrendingUp } from "lucide-react";
import { cn } from "@/lib/utils";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useScreenAccess } from "@/lib/access/useScreenAccess";
import { AI_NAME } from "../../lib/brand.ts";

// `/reports/cash-flow` was on the Reports landing page and nowhere else, so
// from inside it there was no way back to any sibling — the rule in
// `components/panels/AccountingPanel.tsx`'s header, held by
// `scripts/a-module-shows-all-of-itself.test.ts`. It reads the ledger straight
// over PostgREST (RLS, not rbac()), so there is no permission to gate it on.
//
// `requires` is the permission the page's first call asks (POST-A-447), read off
// the route: Memory & Signals opens on memory_intelligence's triggers list and
// Risk Intelligence on risks.py's register, which ask `copilot` `read` and
// `risk` `read`, both Manager and above. They were offered to an Executive and a
// Reviewer, who were refused on arrival. The assistant (`ai` `read`), the
// copilot (`task` `read`), Reports (each report is offered by its own page,
// lib/reports/offered.ts) and the cash-flow forecast (`report` `read`) are open
// to every member of staff. As in the workspace menu, nothing is withheld while
// the permissions are still being read.
type AIItem = {
  href: string;
  label: string;
  icon: typeof Sparkles;
  requires?: readonly [resource: string, action: string];
};

export const AI_ITEMS: readonly AIItem[] = [
  // One general AI (POST-A-677): the AI Assistant page that stood beside it was retired into it. Each client has its own AI
  // inside its workspace, which reads that client only.
  { href: "/copilot", label: AI_NAME, icon: Sparkles },
  { href: "/memory", label: "Memory & Signals", icon: Brain, requires: ["copilot", "read"] },
  { href: "/risks", label: "Risk Intelligence", icon: ShieldAlert, requires: ["risk", "read"] },
  { href: "/reports", label: "Reports", icon: BarChart3 },
  { href: "/reports/cash-flow", label: "Cash Flow Forecast", icon: TrendingUp },
];

export function AIPanel() {
  const pathname = usePathname();
  const { can, resolved } = usePermissions();
  const { offered } = useScreenAccess();
  const items = AI_ITEMS.filter((i) => offered(i.href) && (!i.requires || !resolved || can(i.requires[0], i.requires[1])));

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="px-4 py-3 border-b border-white/10 shrink-0">
        <p className="text-sm font-semibold text-white">AI</p>
        <p className="text-2xs text-white/70 mt-0.5">
          Intelligence & reports
        </p>
      </div>

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto py-2 px-2">
        <p className="text-3xs font-semibold uppercase tracking-[0.08em] text-white/60 px-2 mb-1.5 mt-1">
          Tools
        </p>
        <div className="space-y-0.5">
          {items.map(({ href, label, icon: Icon }) => {
            const active =
              pathname === href || pathname.startsWith(href + "/");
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
      </nav>
    </div>
  );
}

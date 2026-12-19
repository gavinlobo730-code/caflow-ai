"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Building2, BookOpen, LayoutDashboard, IndianRupee, Receipt, Wallet, ClipboardList, StickyNote, ShieldCheck, Gauge, TrendingUp, BarChart3, History } from "lucide-react";
import { cn, isExactPath } from "@/lib/utils";
import { usePracticeClient } from "@/lib/workspace/usePracticeClient";
import { LoadingRegion, Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth/AuthContext";
import { isPartnerOnlyAllowed } from "@/lib/auth/permissions";
import { HomePanel } from "@/components/panels/HomePanel";

// Amendment v1.1 — Practice workspace (Partner-only). Revenue Operations home.
const NAV_ITEMS = [
  { label: "Overview",     href: "/practice",             icon: LayoutDashboard },
  { label: "Executive Dashboard", href: "/executive-dashboard", icon: Gauge },
  { label: "Revenue",      href: "/practice/revenue",     icon: IndianRupee },
  { label: "Profitability", href: "/practice/profitability", icon: TrendingUp },
  // The TAX half of the same question — where a client sits in the firm's own
  // distribution of effective tax rate, ITC-to-purchases and the rest. Beside
  // Profitability deliberately: the two are the fee and tax halves of "where
  // does this client sit", and a reader who has opened one wants the other.
  { label: "Client benchmark", href: "/practice/benchmark", icon: BarChart3 },
  { label: "Billing Schedules", href: "/practice/billing", icon: Receipt },
  // The same schedules as fixed-fee retainers, one row per client, at the address they had on the Accounting menu (POST-A-678).
  { label: "Retainers",    href: "/accounting/retainer",  icon: IndianRupee },
  { label: "Collections",  href: "/practice/collections", icon: Wallet },
  { label: "AR Aging",     href: "/practice/ar",          icon: ClipboardList },
  { label: "Compliance Workload", href: "/practice/compliance", icon: ShieldCheck },
  // Knowledge Base intentionally omitted here — it lives in the dedicated,
  // all-staff Knowledge workspace (/knowledge), not under Partner-only Practice.
  { label: "Practice instructions", href: "/practice/instructions", icon: StickyNote },
  // The fee bills raised on the old Fee Billing screen, kept as a read-only record (POST-B-193).
  { label: "Earlier fee bills", href: "/billing", icon: History },
  // What is still owed on them, by age (`fee_invoices`). It was "Fee Receivables" on the Accounting menu.
  { label: "Earlier fee receivables", href: "/accounting/receivables", icon: History },
];

/*
 * The People screens (Team, Assignments, Approvals, Workload, Login History, Performance) are not listed here: they are the
 * Team area's, on the bar at the top for everybody who may see them (the owner's decision of 10-12-2026, which replaced the
 * 21-11-2026 rule that put them here for a Partner instead of a Team entry). One door, as before; it is the Team door now.
 */
const ROW = "flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium transition-colors mb-0.5";

/** MY PRACTICE IS A PARTNER'S (POST-A-753): anybody else on a My practice address is told so by PartnerGuard, and the side menu
 *  draws Home's list for them, not My practice's (every link of which ends at that refusal). Nothing is drawn while the role is
 *  read, so a Partner is not shown Home first; the books are not asked for until the menu is the Partner's. */
export function PracticePanel() {
  const { userRole, loading, roleLoading } = useAuth();
  if (loading || roleLoading) return null;
  return isPartnerOnlyAllowed(userRole) ? <PartnersPracticePanel /> : <HomePanel />;
}

function PartnersPracticePanel() {
  const pathname = usePathname();
  // The firm's own books are a client workspace whose id only the server knows (POST-A-532), so the row that opens them
  // cannot be a link until the server has answered. THE ROW KEEPS ITS PLACE WHILE IT WAITS: it used to be drawn only once the
  // id arrived, so the eleven rows under it moved down a row a moment after the menu opened, under the pointer (the owner's
  // review of the live Test Firm, 21-11-2026). It is a placeholder while the id is read, a link to the books once it is, a
  // link to Practice home (which sets the books up) when they are not set up, and a plain sentence when the read failed.
  const practice = usePracticeClient(true);
  return (
    <div className="flex flex-col h-full text-white">
      <div className="flex items-center gap-2 px-4 py-4 border-b border-white/10 shrink-0">
        <div className="w-6 h-6 rounded-md bg-white/10 flex items-center justify-center">
          <Building2 size={12} className="text-white" />
        </div>
        <div>
          <p className="text-xs font-semibold text-white leading-none">My practice</p>
          <p className="text-3xs text-white/70 mt-0.5 leading-none">Your own firm: books, billing and revenue</p>
        </div>
      </div>
      <nav className="flex-1 overflow-y-auto py-2 px-2">
        {practice.state === "ready" ? (
          <Link
            href={`/clients/${practice.practiceId}/`}
            data-practice-books="ready"
            className={cn(ROW, "text-white/80 hover:text-white hover:bg-white/10")}
          >
            <BookOpen size={13} className="shrink-0" />
            Your firm&apos;s books
          </Link>
        ) : practice.state === "not-set-up" ? (
          <Link href="/practice" data-practice-books="not-set-up" className={cn(ROW, "text-white/80 hover:text-white hover:bg-white/10")}>
            <BookOpen size={13} className="shrink-0" />
            Set up your firm&apos;s books
          </Link>
        ) : practice.state === "unavailable" ? (
          <p role="status" data-practice-books="unavailable" className={cn(ROW, "text-white/70")}>
            <BookOpen size={13} className="shrink-0" />
            Your firm&apos;s books could not be read
          </p>
        ) : (
          <div data-practice-books="reading">
            <LoadingRegion label="Loading your firm's books" className={ROW}>
              <Skeleton className="h-4 w-full rounded" />
            </LoadingRegion>
          </div>
        )}
        {NAV_ITEMS.map(({ label, href, icon: Icon }) => {
          // Exact match for /practice so it isn't always active for sub-routes.
          const isActive = href === "/practice"
            ? isExactPath(pathname, "/practice")
            : pathname === href || pathname.startsWith(href + "/");
          return (
            <Link
              key={href}
              href={href}
              className={cn(
                ROW,
                isActive ? "bg-white text-brand after:ml-auto after:h-1.5 after:w-1.5 after:shrink-0 after:rounded-full after:bg-gold" : "text-white/80 hover:text-white hover:bg-white/10"
              )}
            >
              <Icon size={13} className="shrink-0" />
              {label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}

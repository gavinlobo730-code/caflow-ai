"use client";

/**
 * A client's Income Tax, as a list of its tools beside the one that is open (POST-A-681, the owner's choice of 11-12-2026,
 * IST): the tools used to be three cards in a column above a grid of nine. The list is the shared one Reports and Settings
 * use; its tools are lib/tax/clientTaxDirectory.ts, the list the landing page draws.
 *
 * The three tools that are this client's own pages (the computation, ITR preparation and 26AS) open beside the list. The
 * nine firm tools open on their firm page with this client chosen, as they did, and the list says so beside each: drawing
 * them here is POST-A-681's remaining work, not done in this change.
 */
import { Suspense, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import { FileText, Landmark, ShieldCheck, TrendingUp } from "lucide-react";
import { GroupedIndex, type IndexGroup } from "@/components/ui/grouped-index";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { MODULES, FIRM_TOOLS } from "@/lib/tax/clientTaxDirectory";

/** Which heading each tool sits under. */
const HEADINGS: { id: string; label: string; icon: typeof FileText; tools: string[] }[] = [
  { id: "return", label: "The return", icon: FileText, tools: ["computation", "filing", "26as", "ais", "notices"] },
  { id: "payments", label: "Tax payments", icon: Landmark, tools: ["advance-tax"] },
  { id: "income", label: "Income and deductions", icon: TrendingUp, tools: ["capital-gains", "deductions", "section-32", "book-to-tax"] },
  { id: "audit", label: "Tax audit", icon: ShieldCheck, tools: ["tax-audit", "form-3cd"] },
];

/** The tool an address is: one of the client's own tool pages, or none on the landing page. */
export function taxToolAt(pathname: string): string | null {
  const tail = pathname.replace(/\/+$/, "").split("/tax")[1] ?? "";
  const own = MODULES.find((m) => tail === `/${m.href.slice("tax/".length)}`);
  return own ? own.id : null;
}

export function TaxFrame({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-full flex-col lg:flex-row">
      <Suspense fallback={null}>
        <TaxIndex />
      </Suspense>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

function TaxIndex() {
  const { clientId } = useClientNav();
  const active = taxToolAt(usePathname() ?? "");
  const entry = (id: string) => {
    const own = MODULES.find((m) => m.id === id);
    if (own) return { id, label: own.title, href: `/clients/${clientId}/${own.href}`, elsewhere: null };
    const firm = FIRM_TOOLS.find((t) => t.id === id)!;
    return { id, label: firm.title, href: `${firm.path}?client_id=${encodeURIComponent(clientId)}`, elsewhere: "Income Tax" };
  };
  const groups: IndexGroup[] = HEADINGS.map((h) => ({ id: h.id, label: h.label, icon: h.icon, entries: h.tools.map(entry) }));
  return <GroupedIndex title="Income Tax" allLabel="All income tax tools" chooseLabel="Choose a tool" groups={groups} activeId={active} />;
}

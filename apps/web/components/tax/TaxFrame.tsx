"use client";

/**
 * A client's Income Tax, as a list of its tools beside the one that is open (POST-A-681, the owner's choice of 11-12-2026,
 * IST): the tools used to be three cards in a column above a grid of nine. The list is the shared one Reports and Settings
 * use; its tools are lib/tax/clientTaxDirectory.ts, the list the landing page draws.
 *
 * The three tools that are this client's own pages (the computation, ITR preparation and 26AS) open beside the list, and
 * so do the nine firm tools (TOOLS_DRAWN_IN_CLIENT_TAX), at `tax?tool=`. A firm tool not on that list would open on its
 * firm page with this client chosen, and the list would say so beside it.
 */
import { Suspense, type ReactNode } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { FileText, Landmark, ShieldCheck, TrendingUp } from "lucide-react";
import { GroupedIndex, type IndexGroup } from "@/components/ui/grouped-index";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { MODULES, FIRM_TOOLS, TOOLS_DRAWN_IN_CLIENT_TAX, firmToolHref } from "@/lib/tax/clientTaxDirectory";

/** Which heading each tool sits under. */
const HEADINGS: { id: string; label: string; icon: typeof FileText; tools: string[] }[] = [
  { id: "return", label: "The return", icon: FileText, tools: ["computation", "answers", "filing", "26as", "ais", "notices"] },
  { id: "payments", label: "Tax payments", icon: Landmark, tools: ["advance-tax"] },
  { id: "income", label: "Income and deductions", icon: TrendingUp, tools: ["capital-gains", "deductions", "section-80jjaa", "section-32", "book-to-tax"] },
  { id: "audit", label: "Tax audit", icon: ShieldCheck, tools: ["tax-audit", "form-3cd"] },
];

/** The tool an address is: one of the client's own tool pages, a firm tool drawn on the landing page (`tax?tool=`), or
 *  none on the landing page itself. */
export function taxToolAt(pathname: string, params?: { get(name: string): string | null } | null): string | null {
  const tail = pathname.replace(/\/+$/, "").split("/tax")[1] ?? "";
  if (tail === "") {
    const tool = params?.get("tool") ?? null;
    return tool && (TOOLS_DRAWN_IN_CLIENT_TAX.includes(tool) || MODULES.some((m) => m.href === `tax?tool=${tool}`)) ? tool : null;
  }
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
  const active = taxToolAt(usePathname() ?? "", useSearchParams());
  const entry = (id: string) => {
    const own = MODULES.find((m) => m.id === id);
    if (own) return { id, label: own.title, href: `/clients/${clientId}/${own.href}`, elsewhere: null };
    const firm = FIRM_TOOLS.find((t) => t.id === id)!;
    const inHere = TOOLS_DRAWN_IN_CLIENT_TAX.includes(id);
    return { id, label: firm.title, href: firmToolHref(clientId, firm), elsewhere: inHere ? null : "Income Tax" };
  };
  const groups: IndexGroup[] = HEADINGS.map((h) => ({ id: h.id, label: h.label, icon: h.icon, entries: h.tools.map(entry) }));
  return <GroupedIndex title="Income Tax" allLabel="All income tax tools" chooseLabel="Choose a tool" groups={groups} activeId={active} />;
}

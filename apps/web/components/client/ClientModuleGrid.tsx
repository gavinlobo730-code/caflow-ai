"use client";

import Link from "next/link";
import {
  LayoutGrid, BookOpen, ShoppingCart, Package, Boxes, Shield, Users, Landmark,
  CalendarCheck, FileText, FolderOpen, CheckSquare, BarChart3, Globe, Sparkles,
  RefreshCw, Network, Activity, BookMarked, ClipboardList, Banknote,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { sectionsOffered } from "@/lib/workspace/ClientNavContext";
import { usePermissions } from "@/lib/auth/AuthContext";

/**
 * The client workspace's front door AND its side menu — one list of sections, drawn twice (the grid at `/clients/{id}`,
 * and the navy list `ClientMenu` puts in the side menu since the new look, POST-A-679; it was a drop-down from the white
 * bar's module button before). One component, so the door and the menu cannot offer different sections.
 *
 * WHAT IT REPLACED. `components/shell/ClientSections.tsx`: a 272px column of
 * twenty-one identical text links, present on every screen of every client.
 * `/clients/{id}` was not even a page — it was a spinner and a
 * `router.replace` to `/overview/`, so there was no front door to arrive AT.
 *
 * ⚠️ IT CARRIED A LIVE FIGURE PER MODULE FOR ONE DAY, AND THE OWNER REMOVED
 * THEM ON SIGHT (25-09). The figures were real and the fetch was correct; what
 * was wrong was what the CA actually experienced. `GET /api/hub` takes about
 * ten seconds on a cold Render instance, and the grid was built to render from
 * `CLIENT_SECTIONS` first so navigation never waited on it — which was the
 * right instinct and produced the wrong result: the door opened as twenty-one
 * plain cards in four columns, and ten seconds later **re-sorted itself, split
 * into two bands and re-flowed every card to a new position**. A CA reaching
 * for Bank found Payroll under the pointer.
 *
 * THE LESSON IS NOT "PROGRESSIVE LOADING IS BAD" — it is that progressive
 * loading must not move anything already on screen. Figures could come back
 * one day as a fixed-height slot inside a card that never re-orders. What
 * cannot come back is a layout that decides its own shape from a payload.
 *
 * So there is no fetch here at all now, and that is worth more than the
 * numbers were: the front door is instant, costs no Singapore-to-Mumbai round
 * trip, and looks identical on its first frame and its last. The same figures
 * are still one click away on Overview, where the hub has always rendered
 * them and where nothing re-orders under the reader.
 *
 * ONE VOCABULARY. `CLIENT_SECTIONS` already is the list of what a client
 * workspace holds, in the order it holds it, and this renders exactly it.
 */
export const SECTION_ICONS: Record<string, React.ElementType> = {
  overview:        LayoutGrid,
  accounting:      BookOpen,
  sales:           ShoppingCart,
  purchases:       Package,
  bank:            Banknote,
  inventory:       Boxes,
  compliance:      Shield,
  payroll:         Users,
  "fixed-assets":  Landmark,
  "year-end":      CalendarCheck,
  tax:             FileText,
  documents:       FolderOpen,
  tasks:           CheckSquare,
  reports:         BarChart3,
  portal:          Globe,
  "ai-insights":   Sparkles,
  lifecycle:       RefreshCw,
  relationships:   Network,
  health:          Activity,
  knowledge:       BookMarked,
  instructions:    ClipboardList,
};

export type GridVariant = "page" | "menu";

/** One row of the navy side menu's section list: a white pill with a gold dot when it is the open one. */
export function menuRowClass(active: boolean): string {
  return cn(
    "flex items-center gap-2.5 rounded-[7px] px-2.5 py-2 text-xs font-medium transition-colors",
    active
      ? "bg-white text-brand after:ml-auto after:h-1.5 after:w-1.5 after:shrink-0 after:rounded-full after:bg-gold"
      : "text-white/80 hover:bg-white/10 hover:text-white",
  );
}

export function ClientModuleGrid({
  clientId,
  variant = "page",
  activeSection,
  onNavigate,
}: {
  clientId: string;
  variant?: GridVariant;
  activeSection?: string | null;
  onNavigate?: () => void;
}) {
  const { can, resolved } = usePermissions();
  const sections = sectionsOffered(can, resolved);

  if (variant === "menu") {
    return (
      <nav aria-label="Client sections" className="px-2 py-2" data-client-sections>
        <p className="text-3xs font-semibold uppercase tracking-[0.08em] text-white/60 px-2 mb-1.5 mt-1">Sections</p>
        <div className="space-y-0.5">
          {sections.map((section) => {
            const Icon = SECTION_ICONS[section.id] ?? FileText;
            const active = section.id === activeSection;
            return (
              <Link
                key={section.id}
                href={section.href(clientId)}
                prefetch={false}
                onClick={onNavigate}
                aria-current={active ? "page" : undefined}
                className={menuRowClass(active)}
              >
                <Icon size={15} className={cn("shrink-0", active ? "text-brand" : "text-white/60")} />
                <span className="truncate">{section.label}</span>
              </Link>
            );
          })}
        </div>
      </nav>
    );
  }

  return (
    <div
      className={cn(
        "grid gap-2.5 px-4 py-6 md:px-8 md:py-8",
        "grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4"
      )}
    >
      {sections.map((section) => {
        const Icon = SECTION_ICONS[section.id] ?? FileText;
        const active = section.id === activeSection;
        return (
          <Link
            key={section.id}
            href={section.href(clientId)}
            prefetch={false}
            onClick={onNavigate}
            className={cn(
              "module-card group flex items-center gap-2.5 rounded-xl border bg-white px-3.5 py-3 min-w-0",
              "focus:outline-hidden focus-visible:ring-2 focus-visible:ring-brand",
              active ? "border-brand ring-1 ring-brand" : "border-ps-border hover:border-brand"
            )}
          >
            <Icon
              size={15}
              className={cn(
                "shrink-0",
                active ? "text-brand" : "text-ps-hint group-hover:text-brand"
              )}
            />
            <span className="text-sm font-semibold text-ps-ink truncate">{section.label}</span>
          </Link>
        );
      })}
    </div>
  );
}

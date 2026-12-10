"use client";

import { useId } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace/WorkspaceContext";
import { WORKSPACE_CONFIGS, type WorkspaceConfig } from "@/lib/workspace/workspaceConfig";
import { useScreenAccess } from "@/lib/access/useScreenAccess";
import { outerMenu, type OuterMenu } from "@/lib/workspace/outerMenu";

/**
 * THE FIRM'S AREAS AS ONE PERSON IS OFFERED THEM, READ ONCE FOR THE THREE PLACES THAT DRAW THEM (POST-A-679).
 *
 * The bar at the top draws the five and "More"; the phone's menu draws the five as a row and the rest as a list headed More;
 * Home's side menu lists the ones under More in view (the owner's design H3, 10-12-2026; its "Other areas" heading says More
 * here, the bar's own word, so the guide's "under More, then Accounting" is true on a phone and on Home as well). All three
 * ask this, so they cannot disagree about which areas a person has. WHICH AREAS IS ONE RULE (POST-A-543): the permissions a Partner ticked for the
 * person, asked of the one table (`lib/access/screenAccess.ts`) through `useScreenAccess().areaOn`; WHERE each is drawn is
 * `lib/workspace/outerMenu.ts`.
 */
export interface FirmAreas {
  menu: OuterMenu;
  byId: ReadonlyMap<string, WorkspaceConfig>;
  /** The area the address is in, or null where no area owns it (Settings, the search page). */
  active: string | null;
}

export function useFirmAreas(): FirmAreas {
  const { activeWorkspace } = useWorkspace();
  const { areaOn } = useScreenAccess();
  const offered = WORKSPACE_CONFIGS.filter((ws) => areaOn(ws.id));
  return {
    menu: outerMenu(offered.map((ws) => ws.id)),
    byId: new Map(offered.map((ws) => [ws.id, ws])),
    active: activeWorkspace,
  };
}

/**
 * The areas under More as a list in the navy menu, each with the line that says what it is: the end of Home's list and of the
 * phone's menu. `onNavigate` closes the phone's menu at the click, because a click on the area the person is
 * already in changes no address.
 */
export function OtherAreas({ onNavigate, className }: { onNavigate?: () => void; className?: string }) {
  const { menu, byId, active } = useFirmAreas();
  const headingId = useId();
  if (menu.more.length === 0) return null;
  return (
    <div role="group" aria-labelledby={headingId} className={className} data-other-areas>
      <p id={headingId} className="text-3xs font-semibold uppercase tracking-[0.08em] text-white/60 px-2 mb-1.5">
        More
      </p>
      <div className="space-y-0.5">
        {menu.more.map((id) => {
          const ws = byId.get(id);
          if (!ws) return null;
          const Icon = ws.icon;
          const on = id === active;
          return (
            <Link
              key={id}
              href={ws.defaultRoute}
              prefetch={false}
              onClick={onNavigate}
              aria-current={on ? "page" : undefined}
              data-area={id}
              className={cn(
                "flex items-start gap-2.5 px-2.5 py-2 rounded-[7px] transition-colors",
                on ? "bg-white text-brand" : "text-white/80 hover:bg-white/10 hover:text-white",
              )}
            >
              <Icon size={15} className={cn("mt-0.5 shrink-0", on ? "text-brand" : "text-white/60")} />
              <span className="min-w-0">
                <span className="block truncate text-xs font-medium">{ws.label}</span>
                <span className={cn("block text-2xs", on ? "text-ps-label" : "text-white/60")}>{ws.description}</span>
              </span>
            </Link>
          );
        })}
      </div>
    </div>
  );
}

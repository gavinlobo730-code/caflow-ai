"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChevronDown, Menu } from "lucide-react";
import { cn } from "@/lib/utils";
import { useMenuDismiss } from "@/lib/ui/useMenuDismiss";
import { UtilityCluster } from "@/components/shell/UtilityCluster";
import { useFirmAreas } from "@/components/shell/firmAreas";
import { PRODUCT_NAME } from "../../lib/brand.ts";

/**
 * THE NAVY BAR ACROSS THE TOP OF EVERY SCREEN, IN BOTH SHELLS (POST-A-679, the owner's design L1 with E1d's colours and the
 * bar of S3, chosen 10-12-2026).
 *
 * It replaced two bars: the firm's navy bar, whose one control was a drop-down listing every area, and the white bar inside a
 * client, which carried the way out, the client's name and a grid of its sections. The areas now sit on this bar where they
 * can be seen (`firmAreas.useFirmAreas`, `outerMenu.ts`: five, then "More" with the other eight and the line that says what
 * each is), and the open area's list, or the open client's card and sections, sit in the side menu below it (`SideMenu`).
 * Inside a client the bar is the same bar, so a CA can reach Deadlines or Team without leaving the client first; the way back
 * to the client list is at the top of the side menu.
 *
 * ON A PHONE AND A TABLET (below `lg`) THE AREAS DO NOT FIT, so the bar holds the one menu button, the name and the utilities,
 * and the button opens the shared `Drawer` from the left with everything the side menu and the bar hold
 * (`MenuDrawerContent`). There is one such button in the product, and `scripts/one-mobile-menu-button.test.ts` holds it.
 *
 * "WHERE IS…?" STAYS FIRST AMONG THE UTILITIES WITH ITS WORDS (POST-A-538), on every width: it is what a new CA is told to
 * use, so it must be findable without knowing what the icon means. `UtilityCluster` is the one set of utilities, shared with
 * nothing else, so search, Settings and sign-out are on every screen that has a shell.
 *
 * MORE IS A DISCLOSURE, NOT AN ARIA MENU (frontend_ux-03): its panel is a list of links. Escape or a click outside closes it
 * and gives the keyboard back to its button; opening it puts the keyboard on its first link; any change of address closes
 * it, and so does a click on the area the person is already in, which changes no address.
 *
 * ON PAPER IT IS NOT DRAWN (PRE-A-016): `print:hidden`, and the page prints under `PrintHeader`.
 */
export function TopBar({
  onOpenSearch,
  onOpenGuide,
  onOpenMenu,
  menuOpen,
}: {
  onOpenSearch: () => void;
  onOpenGuide: () => void;
  /** Opens the phone's menu (`MenuDrawer`). */
  onOpenMenu: () => void;
  menuOpen: boolean;
}) {
  const { menu, byId, active } = useFirmAreas();
  const pathname = usePathname();
  const [moreOpen, setMoreOpen] = useState(false);
  const moreButtonRef = useRef<HTMLButtonElement | null>(null);
  const morePanelRef = useRef<HTMLDivElement | null>(null);
  useMenuDismiss(moreOpen, () => setMoreOpen(false), { opener: moreButtonRef, menu: morePanelRef }, { outsideClick: true, focusMenu: true });
  useEffect(() => { setMoreOpen(false); }, [pathname]);
  const moreIsActive = active !== null && menu.more.includes(active);

  return (
    <header className="relative z-30 flex h-12 shrink-0 items-center gap-1.5 bg-brand px-2 text-white print:hidden lg:gap-2 lg:px-4">
      <button
        type="button"
        onClick={onOpenMenu}
        aria-label="Open the menu"
        aria-expanded={menuOpen}
        aria-controls="menu-drawer"
        data-menu-button
        className="flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-2 text-white/80 transition-colors hover:bg-white/10 hover:text-white lg:hidden"
      >
        <Menu size={17} className="shrink-0" />
        <span className="hidden text-xs font-medium sm:inline">Menu</span>
      </button>

      <Link href="/" className="flex shrink-0 items-center gap-2 rounded-lg pr-1" aria-label={`${PRODUCT_NAME}, Home`}>
        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-white/10 text-xs font-bold text-white" aria-hidden>
          P
        </span>
        <span className="hidden text-sm font-semibold tracking-tight text-white sm:inline">{PRODUCT_NAME}</span>
      </Link>

      <nav aria-label="Firm areas" className="ml-3 hidden items-center gap-0.5 lg:flex">
        {menu.main.map((id) => {
          const ws = byId.get(id);
          if (!ws) return null;
          const on = id === active;
          return (
            <Link
              key={id}
              href={ws.defaultRoute}
              prefetch={false}
              aria-current={on ? "page" : undefined}
              data-area={id}
              className={cn(
                "relative flex h-8 items-center rounded-lg px-3 text-xs font-medium transition-colors",
                on
                  ? "bg-white/15 text-white after:absolute after:inset-x-3 after:-bottom-2 after:h-0.5 after:rounded-full after:bg-gold"
                  : "text-white/80 hover:bg-white/10 hover:text-white",
              )}
            >
              {ws.label}
            </Link>
          );
        })}
        {menu.more.length > 0 && (
          <div className="relative">
            <button
              ref={moreButtonRef}
              type="button"
              onClick={() => setMoreOpen((v) => !v)}
              aria-expanded={moreOpen}
              aria-controls="more-areas"
              data-area="more"
              className={cn(
                "relative flex h-8 items-center gap-1 rounded-lg px-3 text-xs font-medium transition-colors",
                moreOpen || moreIsActive ? "bg-white/15 text-white" : "text-white/80 hover:bg-white/10 hover:text-white",
                moreIsActive && "after:absolute after:inset-x-3 after:-bottom-2 after:h-0.5 after:rounded-full after:bg-gold",
              )}
            >
              More
              <ChevronDown size={13} className={cn("shrink-0 transition-transform", moreOpen && "rotate-180")} />
            </button>
            {moreOpen && (
              <div
                ref={morePanelRef}
                id="more-areas"
                role="region"
                aria-label="More areas"
                className="absolute left-0 top-full z-40 mt-2 w-[34rem] rounded-xl border border-ps-border bg-white p-2 text-ps-ink shadow-xl"
              >
                <ul className="grid grid-cols-2 gap-1">
                  {menu.more.map((id) => {
                    const ws = byId.get(id);
                    if (!ws) return null;
                    const Icon = ws.icon;
                    const on = id === active;
                    return (
                      <li key={id}>
                        <Link
                          href={ws.defaultRoute}
                          prefetch={false}
                          onClick={() => setMoreOpen(false)}
                          aria-current={on ? "page" : undefined}
                          data-area={id}
                          className={cn(
                            "flex items-start gap-2.5 rounded-lg px-3 py-2.5 transition-colors",
                            on ? "bg-brand-surface" : "hover:bg-ps-hover",
                          )}
                        >
                          <Icon size={16} className="mt-0.5 shrink-0 text-brand" />
                          <span className="min-w-0">
                            <span className="block text-xs font-semibold text-ps-ink">{ws.label}</span>
                            <span className="block text-2xs text-ps-hint">{ws.description}</span>
                          </span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}
          </div>
        )}
      </nav>

      <div className="min-w-0 flex-1" />

      {/* The search MODAL and the guide are AppShell's — one instance each — so the handlers are threaded down. */}
      <UtilityCluster orientation="bar-dark" onOpenSearch={onOpenSearch} onOpenGuide={onOpenGuide} />
    </header>
  );
}

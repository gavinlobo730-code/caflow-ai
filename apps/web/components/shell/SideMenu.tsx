"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { PanelLeftClose, PanelLeftOpen, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { Drawer } from "@/components/ui/drawer";
import { OtherAreas, useFirmAreas } from "@/components/shell/firmAreas";
import { PRODUCT_NAME } from "../../lib/brand.ts";

/**
 * THE NAVY SIDE MENU UNDER THE BAR, AND THE SAME MENU ON A PHONE (POST-A-679, the owner's design L1 in E1d's colours,
 * chosen 10-12-2026).
 *
 * On a laptop (`lg` and wider) it is a column down the left of the page holding what the shell gives it: the open area's own
 * list (`ContextPanel`) at firm level, or the open client's card and sections inside a client and in My practice
 * (`ClientMenu`). It FOLDS: the button at its foot narrows it to a slim strip with one button that brings it back, so a wide
 * table can have the page's whole width, and the choice is kept in this browser for the next visit. It is a preference and
 * nothing else, so a browser that refuses storage simply opens the menu unfolded.
 *
 * Below `lg` the column is not drawn and the bar's one menu button opens `MenuDrawer` instead: the five areas as a row, then
 * the same content the column would hold, then the areas under More. One body of content, two places to draw it, so a phone
 * and a laptop cannot offer different things.
 *
 * ON PAPER NEITHER IS DRAWN (PRE-A-016).
 */
const FOLD_KEY = "practicesync_side_menu_folded";

function readFolded(): boolean {
  try {
    return typeof window !== "undefined" && window.localStorage.getItem(FOLD_KEY) === "1";
  } catch {
    return false;
  }
}

/**
 * Whether the window is wide enough for the column (Tailwind's `lg`). The column's CONTENT is mounted only then, so a phone
 * does not hold a second, hidden copy of the menu beside the one its drawer opens: two copies would read the client's health
 * score twice and put every id in the menu on the page twice. Until the browser has answered, nothing is mounted.
 */
function useWideEnoughForTheColumn(): boolean {
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const query = window.matchMedia("(min-width: 1024px)");
    const update = () => setWide(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return wide;
}

export function SideMenu({ label, children }: { label: string; children: React.ReactNode }) {
  const wide = useWideEnoughForTheColumn();
  const [folded, setFolded] = useState(false);
  // Read after the first paint, so the static page and the first render agree; the column then takes the kept width.
  useEffect(() => { setFolded(readFolded()); }, []);
  function toggle() {
    setFolded((was) => {
      try { window.localStorage.setItem(FOLD_KEY, was ? "0" : "1"); } catch { /* a refused store keeps no preference */ }
      return !was;
    });
  }

  return (
    <aside
      aria-label={label}
      data-side-menu={folded ? "folded" : "open"}
      className={cn(
        "hidden shrink-0 flex-col border-t border-white/10 bg-brand text-white print:hidden lg:flex",
        folded ? "w-12" : "w-60",
      )}
    >
      {!folded && wide ? <div className="min-h-0 flex-1 overflow-y-auto">{children}</div> : <div className="flex-1" />}
      <button
        type="button"
        onClick={toggle}
        aria-expanded={!folded}
        aria-label={folded ? "Open the side menu" : "Fold the side menu"}
        title={folded ? "Open the side menu" : "Fold the side menu"}
        className={cn(
          "flex shrink-0 items-center gap-2 border-t border-white/10 text-xs font-medium text-white/70 transition-colors hover:bg-white/10 hover:text-white",
          folded ? "h-11 justify-center" : "h-10 px-4",
        )}
      >
        {folded ? <PanelLeftOpen size={16} /> : <><PanelLeftClose size={15} /> Fold the menu</>}
      </button>
    </aside>
  );
}

/**
 * The phone's and the tablet's menu: the shared `Drawer` from the left, in the side menu's navy. The five areas come first,
 * as a row, because they are what a person moves between all day; then the content the side menu would hold; then the areas
 * under More, except where Home's list is shown, which already ends with them. Any change of address closes it.
 */
export function MenuDrawer({ open, onClose, children }: { open: boolean; onClose: () => void; children: React.ReactNode }) {
  const { menu, byId, active } = useFirmAreas();
  const pathname = usePathname();
  useEffect(() => { onClose(); }, [pathname]); // eslint-disable-line react-hooks/exhaustive-deps
  // Home's own list ends with the areas under More, and Home's list is what an address no area owns shows too (ContextPanel).
  const homeListShown = !pathname.startsWith("/settings") && (active === null || active === "home");

  return (
    <Drawer open={open} onClose={onClose} side="left" widthClass="max-w-[20rem]" surfaceClass="bg-brand text-white" ariaLabel="Menu" id="menu-drawer">
      <div className="flex h-12 items-center justify-between border-b border-white/10 px-4">
        <span className="text-sm font-semibold">{PRODUCT_NAME}</span>
        <button type="button" onClick={onClose} aria-label="Close the menu" className="flex h-8 w-8 items-center justify-center rounded-lg text-white/70 hover:bg-white/10 hover:text-white">
          <X size={17} />
        </button>
      </div>
      <nav aria-label="Firm areas" className="grid grid-cols-5 gap-1 border-b border-white/10 px-2 py-2" data-drawer-areas>
        {menu.main.map((id) => {
          const ws = byId.get(id);
          if (!ws) return null;
          const Icon = ws.icon;
          const on = id === active;
          return (
            <Link
              key={id}
              href={ws.defaultRoute}
              prefetch={false}
              onClick={onClose}
              aria-current={on ? "page" : undefined}
              data-area={id}
              className={cn(
                "flex min-w-0 flex-col items-center gap-1 rounded-lg px-1 py-2 text-3xs font-medium transition-colors",
                on ? "bg-white text-brand" : "text-white/80 hover:bg-white/10 hover:text-white",
              )}
            >
              <Icon size={16} className="shrink-0" />
              <span className="max-w-full truncate">{ws.label}</span>
            </Link>
          );
        })}
      </nav>
      <div onClick={(e) => { if ((e.target as HTMLElement).closest("a[href]")) onClose(); }}>{children}</div>
      {!homeListShown && <OtherAreas onNavigate={onClose} className="border-t border-white/10 px-2 py-3" />}
    </Drawer>
  );
}

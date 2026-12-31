"use client";

import { useState } from "react";
import { TopBar } from "@/components/shell/TopBar";
import { MenuDrawer, SideMenu } from "@/components/shell/SideMenu";
import { ClientMenu, ClientNameLine } from "@/components/shell/ClientMenu";
import { PrintHeader } from "@/components/shell/PrintHeader";
import { MAIN_CONTENT_ID } from "@/components/shell/SkipToContent";

/**
 * The client workspace's shell: the firm's navy bar across the top (`TopBar`), the navy side menu down the left holding the
 * way out, the client's card and its sections (`ClientMenu`), and the module beside it (POST-A-679, the owner's design L1
 * in E1d's colours, 10-12-2026; the white bar that carried the client before is gone). On a phone and a tablet the side menu
 * is not drawn and the bar's menu button opens the same content in `MenuDrawer`.
 *
 * ⚠️ THE SAFETY PROPERTY IS THAT THIS IS ONE OF EXACTLY TWO, NEVER NEITHER.
 * `AppShell` reads the path to decide which shell a screen gets, and
 * `AppShell`'s own comment records why that used to be dangerous: when the
 * same test decided whether chrome rendered at all, a wrong answer drew the
 * firm rails alongside the client's — the "two sidebars" bug. 2.6 defused it
 * by making the answer choose only WHICH PANEL.
 *
 * This change makes it decide again, and the failure mode is worse than two
 * sidebars: a wrong TRUE on a firm route would leave a page with no navigation
 * at all. So the branch returns a SHELL either way — `WorkspaceShell` or this
 * — and both carry `UtilityCluster` (on `TopBar`), so search, Settings and
 * sign-out survive a wrong answer, and this one always carries the way out (at
 * the top of `ClientMenu`). `scripts/a-client-workspace-still-has-a-way-out.test.ts` asserts it on
 * the structure rather than on a spelling.
 *
 * The bar and the side menu do not scroll with the page; the page does, inside
 * `<main>`.
 *
 * ⚠️ ON PAPER IT IS NOT A SCREEN (PRE-A-016). `h-screen overflow-hidden` is
 * what keeps the bar still while the body scrolls, and a printer has no
 * viewport: the frame is one page tall and everything below it is clipped, so a
 * long statement came out as its first screenful. Under `print:` the frame
 * becomes ordinary block flow (`print:block print:h-auto print:overflow-visible`,
 * and `<main>` stops scrolling) and the bar and the side menu are `print:hidden` in their own files,
 * so what prints is the page, in as many sheets as it takes, headed by
 * `PrintHeader` (whose books these are). Nothing here applies on screen.
 * `globals.css` holds the one print rule, for a screen that prints a single
 * region. `scripts/a-printed-screen-is-not-clipped-or-blanked.test.ts` is the
 * rule, and applies to `WorkspaceShell` too.
 */
export function ClientShell({
  onOpenSearch,
  onOpenGuide,
  practicePath = false,
  children,
}: {
  onOpenSearch: () => void;
  onOpenGuide: () => void;
  /** True on a fixed `/practice/…` address: My practice is this shell too (POST-A-532; `ClientMenu` has the account). */
  practicePath?: boolean;
  children: React.ReactNode;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  return (
    <div className="flex flex-col h-screen overflow-hidden bg-ps-bg print:block print:h-auto print:overflow-visible">
      <TopBar onOpenSearch={onOpenSearch} onOpenGuide={onOpenGuide} onOpenMenu={() => setMenuOpen(true)} menuOpen={menuOpen} />
      {/* Phone and tablet only: whose books these are, since the side menu that names them is folded into the drawer. */}
      <ClientNameLine practicePath={practicePath} />
      <div className="flex min-h-0 flex-1 print:block">
        <SideMenu label={practicePath ? "My practice menu" : "Client menu"}><ClientMenu practicePath={practicePath} /></SideMenu>
        {/* The skip link's target — see SkipToContent. */}
        {/* `relative` (PRE-A-024): an absolutely positioned descendant with no positioned ancestor of its own (a
            screen-reader-only table caption is one) is otherwise placed against the WINDOW, escapes this scrolling
            area, and makes the window itself as tall as the content: on a long page the window then scrolled past
            the end, the top bar went out of view and a screen of blank space showed below. Positioned here, every
            such descendant is laid out and clipped inside the area that scrolls. */}
        <main id={MAIN_CONTENT_ID} tabIndex={-1} className="relative flex-1 min-h-0 min-w-0 overflow-y-auto outline-hidden print:overflow-visible"><PrintHeader />{children}</main>
      </div>
      <MenuDrawer open={menuOpen} onClose={() => setMenuOpen(false)}>
        <ClientMenu practicePath={practicePath} onNavigate={() => setMenuOpen(false)} />
      </MenuDrawer>
    </div>
  );
}

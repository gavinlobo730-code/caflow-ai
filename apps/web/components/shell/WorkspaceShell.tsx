"use client";

import { useState } from "react";
import { usePathname } from "next/navigation";
import { TopBar } from "@/components/shell/TopBar";
import { MenuDrawer, SideMenu } from "@/components/shell/SideMenu";
import { ContextPanel } from "@/components/ContextPanel";
import { MAIN_CONTENT_ID } from "@/components/shell/SkipToContent";

/**
 * The firm-level shell: the navy bar across the top, the navy side menu down the left holding the open area's own list
 * (`ContextPanel`), and the page beside it (POST-A-679, the owner's design L1 in E1d's colours, 10-12-2026). It mirrors
 * `ClientShell`, which differs only in what its side menu holds. On a phone and a tablet the side menu is not drawn and the
 * bar's menu button opens the same content in `MenuDrawer`.
 *
 * ⚠️ THE SAFETY PROPERTY IS THAT THIS IS ONE OF EXACTLY TWO, NEVER NEITHER.
 * `AppShell` reads the path to decide which shell a screen gets; a wrong
 * answer must never leave a page with no navigation at all. So the branch
 * returns a shell either way — this or `ClientShell` — and both carry
 * `UtilityCluster`, so search, Settings and sign-out survive a wrong answer.
 * `scripts/a-client-workspace-still-has-a-way-out.test.ts` asserts it on the
 * structure rather than on a spelling.
 *
 * ⚠️ ON PAPER IT IS NOT A SCREEN (PRE-A-016) — the same `print:` reset as
 * `ClientShell`, for the same reason: `h-screen overflow-hidden` clips a
 * printed page to one viewport. See that file for the whole account.
 */
export function WorkspaceShell({
  onOpenSearch,
  onOpenGuide,
  children,
}: {
  onOpenSearch: () => void;
  onOpenGuide: () => void;
  children: React.ReactNode;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const isSettings = (usePathname() ?? "").startsWith("/settings");
  return (
    <div className="flex h-screen flex-col overflow-hidden bg-ps-bg print:block print:h-auto print:overflow-visible">
      <TopBar onOpenSearch={onOpenSearch} onOpenGuide={onOpenGuide} onOpenMenu={() => setMenuOpen(true)} menuOpen={menuOpen} />
      <div className="flex min-h-0 flex-1 print:block">
        {/* Settings draws its own list of headings beside the setting (POST-A-681, 11-12-2026, IST), so the side menu is not
            drawn over it on a laptop; the phone's menu still opens from the top bar. */}
        {!isSettings && <SideMenu label="Area menu"><ContextPanel onOpenSearch={onOpenSearch} /></SideMenu>}
        {/* The skip link's target — see SkipToContent. `relative` (PRE-A-024) keeps an absolutely positioned descendant inside
            the area that scrolls; ClientShell has the account. */}
        <main id={MAIN_CONTENT_ID} tabIndex={-1} className="relative min-h-0 min-w-0 flex-1 overflow-y-auto outline-hidden print:overflow-visible">
          {children}
        </main>
      </div>
      <MenuDrawer open={menuOpen} onClose={() => setMenuOpen(false)}>
        <ContextPanel onOpenSearch={() => { setMenuOpen(false); onOpenSearch(); }} />
      </MenuDrawer>
    </div>
  );
}

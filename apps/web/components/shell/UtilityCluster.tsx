"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Compass, HelpCircle, Search, Settings, LogOut, Receipt } from "lucide-react";
import { cn } from "@/lib/utils";
import { useMenuDismiss } from "@/lib/ui/useMenuDismiss";
import { useHelp } from "@/components/help/HelpProvider";
import { useAuth } from "@/lib/auth/AuthContext";
import { hasEmployeePortalAccess } from "@/lib/portal/employeeAccess";

/**
 * Search, Settings and the account menu — the three things a signed-in CA must
 * be able to reach from ANY screen.
 *
 * ⚠️ THIS EXISTS BECAUSE 2.6's FIX IS EASY TO UNDO BY ACCIDENT, and this change
 * is exactly the change that would have undone it. `WorkspaceRail`'s own header
 * records what was wrong before it became constant: `signOut` appeared in ONE
 * navigation surface in this product and the only `href="/settings"` outside
 * the settings screens themselves was in the same one — so inside a client
 * workspace a CA could not sign out and could not reach Settings without first
 * leaving the client, and ⌘K worked with nothing on screen saying so.
 *
 * 2.6 fixed that by making the rail constant. This redesign REMOVES the rail
 * inside a client (owner decision, 25-09: "when inside a client they should see
 * only the client stuff"), which would re-open all three the moment the rail
 * stopped rendering. So the cluster moved OUT of the rail into one component
 * that both shells render — the firm rail vertically, the client top bar
 * horizontally. A copy in each would be two, and the second would drift.
 *
 * THE ORIENTATIONS ARE A SURFACE, NOT A LAYOUT TWEAK. What differs between
 * them is the ink, the hover and the popover's own chrome; what does not
 * differ is WHICH three controls exist, which is the part the guard asserts.
 *
 * A THIRD ORIENTATION, "bar-dark", is `TopBar`'s (both shells' since 10-12-2026): horizontal like
 * "bar" (it is a top bar, not a vertical rail), navy-palette like "rail" (the
 * bar it sits on is `bg-brand`, so "bar"'s light-surface hover/popover colours
 * would be invisible on it). LAYOUT and PALETTE were the same axis before this
 * — "rail" was vertical-and-dark, "bar" horizontal-and-light — so they are
 * split into two booleans here rather than a third parallel set of ternaries.
 */
export type UtilityOrientation = "rail" | "bar" | "bar-dark";

export function UtilityCluster({
  orientation,
  onOpenSearch,
  onOpenGuide,
}: {
  orientation: UtilityOrientation;
  onOpenSearch: () => void;
  /** Opens "Where is…?" (POST-A-538). The dialog is AppShell's, one instance, like the search box. */
  onOpenGuide: () => void;
}) {
  const { user, userRole, signOut, fullName } = useAuth();
  const openHelp = useHelp();
  const [avatarMenuOpen, setAvatarMenuOpen] = useState(false);
  // The account menu has no layer over the window behind it (POST-A-130): Escape closes it with focus back on the Account button, and a
  // click anywhere else closes it without being swallowed, so the thing clicked still acts.
  const accountButtonRef = useRef<HTMLButtonElement | null>(null);
  const accountMenuRef = useRef<HTMLDivElement | null>(null);
  useMenuDismiss(avatarMenuOpen, () => setAvatarMenuOpen(false), { opener: accountButtonRef, menu: accountMenuRef }, { outsideClick: true });
  // "My payslips" (POST-A-549): a member of staff whom the practice also pays here, and who accepted the payslip portal's
  // invitation with the address they sign in with, reaches their own payslips from this menu. Asked of the server the first
  // time the menu is opened, never on every screen: most members are not on the practice's own payroll, and the answer for
  // them is "no" (the link is then simply not drawn). null is "not asked yet".
  const [ownPayslips, setOwnPayslips] = useState<boolean | null>(null);
  function toggleAvatarMenu() {
    setAvatarMenuOpen((v) => !v);
    if (ownPayslips === null) {
      setOwnPayslips(false);
      void hasEmployeePortalAccess().then(setOwnPayslips);
    }
  }
  const pathname = usePathname();
  const isSettingsRoute = pathname.startsWith("/settings");
  const isRail = orientation === "rail";
  const isDark = orientation === "rail" || orientation === "bar-dark";

  const initials = fullName
    ? fullName.trim().split(" ").filter(Boolean).slice(0, 2).map((n) => n[0].toUpperCase()).join("")
    : user?.email?.slice(0, 2).toUpperCase() ?? "CA";

  const button = isRail
    ? "flex items-center justify-center w-9 h-9 rounded-[9px] text-white/70 hover:text-white hover:bg-white/10 transition-all duration-100"
    : isDark
    ? "flex items-center justify-center w-8 h-8 rounded-lg text-white/70 hover:text-white hover:bg-white/10 transition-colors"
    : "flex items-center justify-center w-8 h-8 rounded-lg text-ps-hint hover:text-ps-ink hover:bg-ps-bg transition-colors";

  const settingsActive = isRail
    ? "relative bg-brand text-white"
    : isDark
    ? "bg-white/15 text-white"
    : "bg-ps-bg text-ps-ink";

  return (
    <div
      className={cn(
        isRail
          ? "flex flex-col items-center gap-2 pb-3 shrink-0 border-t border-white/10 pt-3"
          : "flex items-center gap-1 shrink-0"
      )}
    >
      {/* "Where is…?" comes first and carries its words on every width, a phone's included: it is what a new CA is told to
          use in place of the guided tips, so it must be findable without knowing what the icon means (POST-A-538; on a phone
          since the new look, POST-A-679, whose bar has room for it once the areas are in the menu button). */}
      <button
        onClick={onOpenGuide}
        title="Where is…? Ask where to find something"
        aria-label="Where is…? Ask where to find something"
        data-guide-open
        className={cn(button, !isRail && "w-auto gap-1.5 px-2")}
      >
        <Compass size={15} className="shrink-0" />
        {!isRail && <span className="text-xs font-medium">Where is…?</span>}
      </button>

      {/* Help (POST-A-001). A phone's bar has no room for a fifth control, so there it is in the account menu, which every width has. */}
      <button onClick={openHelp} title="Help and keys (?)" aria-label="Help and keys" data-help-open className={cn(button, "max-sm:hidden")}>
        <HelpCircle size={15} />
      </button>

      <button onClick={onOpenSearch} title="Search (⌘K)" aria-label="Search" className={button}>
        <Search size={15} />
      </button>

      <Link
        href="/settings"
        title="Settings"
        aria-label="Settings"
        className={cn(button, isSettingsRoute && settingsActive)}
      >
        {isSettingsRoute && isRail && (
          <span className="absolute left-[-1px] h-5 w-[3px] rounded-r-[2px] bg-brand" />
        )}
        <Settings size={15} />
      </Link>

      <div className="relative">
        <button
          ref={accountButtonRef}
          onClick={toggleAvatarMenu}
          title={user?.email ?? "Account"}
          aria-label="Account"
          aria-haspopup="true"
          aria-expanded={avatarMenuOpen}
          className={cn(
            "w-7 h-7 rounded-full flex items-center justify-center text-3xs font-bold hover:opacity-80 transition-opacity shrink-0",
            isDark ? "bg-white/15 text-white" : "bg-brand text-white"
          )}
        >
          {initials}
        </button>
        {avatarMenuOpen && (
            <div
              ref={accountMenuRef}
              role="group"
              aria-label="Account menu"
              className={cn(
                "absolute z-30 w-48 rounded-xl p-1.5",
                isRail ? "left-full bottom-0 ml-2" : "right-0 top-full mt-2",
                // One class for both dark orientations, not two: the brand navy
                // the rails themselves are drawn in (it was a raw #1e2d5e until
                // POST-A-145, a second navy nothing else used).
                isDark
                  ? "bg-brand border border-white/10 shadow-[0_8px_24px_rgba(0,0,0,0.5)]"
                  : "bg-white border border-ps-border shadow-lg"
              )}
            >
              <div className={cn("px-3 py-2 mb-1 border-b", isDark ? "border-white/10" : "border-ps-border")}>
                {/* What is not known is not drawn. This used to fall back to "user@firm.com" and to "Partner", an address nobody has and a
                    role the person may not hold. */}
                <p className={cn("text-xs font-semibold truncate", isDark ? "text-white" : "text-ps-ink")}>
                  {user?.email ?? "Signed in"}
                </p>
                {userRole && (
                  <p className={cn("text-3xs truncate mt-0.5", isDark ? "text-white/70" : "text-ps-hint")}>
                    {userRole}
                  </p>
                )}
              </div>
              {ownPayslips && (
                <Link
                  href="/portal/employee"
                  data-my-payslips
                  onClick={() => setAvatarMenuOpen(false)}
                  className={cn(
                    "flex w-full items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium transition-colors",
                    isDark ? "text-white/70 hover:text-white hover:bg-white/10" : "text-ps-label hover:text-ps-ink hover:bg-ps-bg"
                  )}
                >
                  <Receipt size={13} />
                  My payslips
                </Link>
              )}
              <button
                onClick={() => {
                  setAvatarMenuOpen(false);
                  openHelp();
                }}
                className={cn(
                  "w-full flex items-center gap-2 px-3 py-2 rounded-lg text-xs transition-colors",
                  isDark ? "text-white/70 hover:text-white hover:bg-white/10" : "text-ps-label hover:text-ps-ink hover:bg-ps-bg"
                )}
              >
                <HelpCircle size={13} />
                Help and keys
              </button>
              <button
                onClick={() => {
                  setAvatarMenuOpen(false);
                  signOut();
                }}
                className={cn(
                  "w-full flex items-center gap-2 px-3 py-2 rounded-lg text-xs transition-colors",
                  isDark
                    ? "text-white/70 hover:text-white hover:bg-white/10"
                    : "text-ps-label hover:text-state-problem hover:bg-ps-bg"
                )}
              >
                <LogOut size={13} />
                Sign out
              </button>
            </div>
        )}
      </div>
    </div>
  );
}

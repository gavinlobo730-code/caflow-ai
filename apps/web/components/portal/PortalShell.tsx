"use client";

/**
 * The one chrome both portals wear.
 *
 * WHY IT EXISTS. `apps/web/app/portal/` is the ONLY surface a CA's own client
 * and their employees ever see, and it was rendered outside the staff shell
 * with almost none of the shared primitives — 62 raw `gray-*` classes, its own
 * `Panel`, its own `Table`, its own empty and error states. So the product
 * visibly had two designs and the outside world saw the older one.
 *
 * 2.6 settled the staff side by making `AppShell` return exactly one of two
 * shells on every branch, so a wrong path answer can never leave somebody with
 * no navigation. This is that decision applied to the portal: the client
 * dashboard and the employee portal render through here, so signing out, the
 * product's name and the identity on screen exist in ONE place rather than
 * twice with a drift between them.
 *
 * THE NEW LOOK (POST-A-679, the owner's designs CP and EP, chosen 10-12-2026): a navy bar across the top with the gold
 * mark, the portal's name, who is signed in and Sign out; and, where a page has parts, a navy side menu of them under a
 * card naming whose portal this is, the open part a white pill with a gold dot, as in the product. The side menu is a
 * column on a laptop and, below 1024px, a drawer the bar's Menu button opens. The page hands over its parts as data
 * (`menu`) and keeps deciding which one is open; this file only draws them, so the two portals cannot draw them two ways.
 *
 * IT IS NOT `AppShell`, and that is deliberate. A portal principal is not
 * staff — `middleware/portal_auth` resolves two of them and neither has an RBAC role
 * — so there is no client switcher for a firm's book, no search over the
 * practice, no Settings. Rendering the staff rail here would offer a client
 * links their own principal is refused at, which is worse than a plain header.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useLayoutEffect, useRef, useState } from "react";
import { LogOut, Menu, X } from "lucide-react";

import { getSupabaseClient } from "@/lib/supabase/client";
import { Drawer } from "@/components/ui/drawer";
import { cn } from "@/lib/utils";
import { cellMark } from "@/lib/ui/cardMarks";
import { PRODUCT_NAME } from "../../lib/brand.ts";

/** The parts of a portal page, offered in the side menu. The page decides which is open; the shell only draws them. */
export interface PortalMenu {
  /** What the menu is, for a screen reader ("Parts of your portal"). */
  label: string;
  /** Whose portal this is: the company, or the employee. */
  heading: string;
  subheading?: string | null;
  items: { key: string; label: string; icon?: React.ReactNode }[];
  active: string;
  onSelect: (key: string) => void;
}

/** The open part is the product's white pill with a gold dot; the rest are white words on the navy (8.0:1 at 80%). */
const ITEM = "flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm font-medium transition-colors";
const ITEM_ON = "bg-white text-brand after:ml-auto after:h-1.5 after:w-1.5 after:shrink-0 after:rounded-full after:bg-gold";
const ITEM_OFF = "text-white/80 hover:bg-white/10 hover:text-white";

function MenuBody({ menu, onPicked }: { menu: PortalMenu; onPicked?: () => void }) {
  return (
    <>
      <div className="m-3 rounded-xl border border-white/15 bg-brand-dark p-3">
        <p className="break-words text-sm font-semibold text-white">{menu.heading}</p>
        {menu.subheading && <p className="mt-0.5 text-2xs text-brand-light">{menu.subheading}</p>}
      </div>
      <nav aria-label={menu.label} className="px-3 pb-4">
        {menu.items.map((item) => {
          const on = item.key === menu.active;
          return (
            <button
              key={item.key}
              type="button"
              aria-current={on ? "true" : undefined}
              onClick={() => { menu.onSelect(item.key); onPicked?.(); }}
              className={cn(ITEM, "mb-0.5", on ? ITEM_ON : ITEM_OFF)}
            >
              {item.icon && <span aria-hidden className="shrink-0">{item.icon}</span>}
              {item.label}
            </button>
          );
        })}
      </nav>
    </>
  );
}

export function PortalShell({
  title,
  subtitle,
  identity,
  actions,
  menu,
  children,
}: {
  /** What this portal IS, not what the reader should do. */
  title: string;
  subtitle?: string;
  /** Who is signed in. Shown so somebody sharing a screen can see whose
   *  figures these are — a client portal is opened on a phone in a shop. */
  identity?: string | null;
  /** The one control a portal screen may put in the header (a client
   *  switcher). Anything else belongs in the page. */
  actions?: React.ReactNode;
  /** The page's parts, when it has them: the side menu on a laptop, the drawer on a phone. */
  menu?: PortalMenu;
  children: React.ReactNode;
}) {
  const router = useRouter();
  const [signingOut, setSigningOut] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  async function signOut() {
    setSigningOut(true);
    try {
      await getSupabaseClient().auth.signOut();
    } finally {
      // Navigates whether or not the sign-out call succeeded: a session this
      // browser can no longer use is worse left on screen than cleared, and
      // the login page re-checks.
      router.replace("/portal/login");
    }
  }

  return (
    <div className="min-h-screen bg-ps-bg">
      {/* The navy bar. White on #182350 is 14.6:1; the address and the subtitle in the palette's light blue, 9.6:1. */}
      <header className="sticky top-0 z-30 flex h-12 items-center gap-2 bg-brand px-2 text-white print:hidden sm:px-4">
        {menu && (
          <button
            type="button"
            data-portal-menu-button
            onClick={() => setMenuOpen(true)}
            aria-controls="portal-menu"
            aria-expanded={menuOpen}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm hover:bg-white/10 lg:hidden"
          >
            <Menu size={18} aria-hidden />
            Menu
          </button>
        )}
        <span className="flex shrink-0 items-center gap-2 font-semibold">
          <span aria-hidden className="grid h-7 w-7 place-items-center rounded-lg bg-gold text-xs font-bold text-brand-dark">P</span>
          <span className="hidden sm:inline">{PRODUCT_NAME}</span>
        </span>
        <span className="flex min-w-0 flex-col sm:ml-1 sm:border-l sm:border-white/25 sm:pl-3">
          <span className="truncate text-sm font-semibold">{title}</span>
          {subtitle && <span className="hidden truncate text-2xs text-brand-light sm:block">{subtitle}</span>}
        </span>
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {actions}
          {identity && (
            <span className="hidden max-w-[14rem] truncate text-xs text-brand-light md:inline">
              {identity}
            </span>
          )}
          <button
            type="button"
            onClick={signOut}
            disabled={signingOut}
            aria-label={signingOut ? "Signing out" : "Sign out"}
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/30 px-2.5 py-1.5 text-sm hover:bg-white/10 disabled:opacity-60"
          >
            <LogOut size={14} aria-hidden />
            <span className="hidden sm:inline">{signingOut ? "Signing out…" : "Sign out"}</span>
          </button>
        </div>
      </header>

      <div className="flex items-start">
        {menu && (
          <aside
            aria-label={menu.label}
            className="sticky top-12 hidden h-[calc(100vh-3rem)] w-60 shrink-0 flex-col overflow-y-auto border-t border-white/10 bg-brand text-white print:hidden lg:flex"
          >
            <MenuBody menu={menu} />
          </aside>
        )}
        <div className="min-w-0 flex-1">
          <main className="mx-auto max-w-5xl px-4 py-6 sm:px-6">
            {/* Below 1024px the menu is folded into the drawer, so the open part is named here: the employee portal's
                parts have no heading of their own, and a payslip card alone does not say it is one. */}
            {menu && (
              <p className="mb-4 text-lg font-semibold text-ps-ink lg:hidden">
                {menu.items.find((item) => item.key === menu.active)?.label}
              </p>
            )}
            {children}
          </main>

          <footer className="mx-auto max-w-5xl px-4 pb-8 sm:px-6">
            <p className="text-3xs text-ps-hint">
              {PRODUCT_NAME} · Figures reflect your account with your accountant. For
              anything that looks off, message them.
            </p>
          </footer>
        </div>
      </div>

      {menu && (
        <Drawer
          open={menuOpen}
          onClose={() => setMenuOpen(false)}
          side="left"
          surfaceClass="bg-brand text-white"
          widthClass="max-w-[19rem]"
          ariaLabel={menu.label}
          id="portal-menu"
        >
          <div className="flex justify-end px-3 pt-3">
            <button
              type="button"
              onClick={() => setMenuOpen(false)}
              aria-label="Close the menu"
              className="rounded-lg p-1.5 text-white/80 hover:bg-white/10 hover:text-white"
            >
              <X size={18} aria-hidden />
            </button>
          </div>
          <MenuBody menu={menu} onPicked={() => setMenuOpen(false)} />
        </Drawer>
      )}
    </div>
  );
}

/** A section of a portal page. One border, one heading, one place to change. */
export function PortalPanel({
  title,
  action,
  children,
  className,
}: {
  title: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section className={cn("rounded-xl border border-ps-border bg-white", className)}>
      <div className="flex items-center justify-between gap-3 border-b border-ps-border px-4 py-2.5">
        <h2 className="text-sm font-semibold text-ps-ink">{title}</h2>
        {action}
      </div>
      <div className="overflow-x-auto p-3">{children}</div>
    </section>
  );
}

/** A portal table. `head` is the column list; children are the rows. */
export function PortalTable({
  head,
  children,
}: {
  head: string[];
  children: React.ReactNode;
}) {
  // On a phone each row is a card (`table.ps-cards` in globals.css, POST-B-280): `cellMark` says what each cell is,
  // by its column. The pages hand over plain cells, so the marks are written here from `head` after each render; a
  // laptop reads none of them.
  const table = useRef<HTMLTableElement>(null);
  useLayoutEffect(() => {
    for (const row of Array.from(table.current?.tBodies[0]?.rows ?? [])) {
      Array.from(row.cells).forEach((cell, i) => {
        const { card, label } = cellMark(head, i, cell.colSpan);
        if (card) cell.dataset.card = card;
        if (label) cell.dataset.label = label;
      });
    }
  });
  return (
    <table ref={table} className="w-full text-left text-sm ps-cards">
      <thead>
        <tr className="text-2xs uppercase tracking-wide text-ps-label bg-ps-bg">
          {head.map((h, i) => (
            <th key={i} className="px-3 py-1.5 font-medium">
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  );
}

export function PortalRow({ children }: { children: React.ReactNode }) {
  return <tr className="border-t border-ps-border">{children}</tr>;
}

/** Nothing to show, said in the client's words rather than "No data". */
export function PortalEmpty({ label }: { label: string }) {
  return <p className="p-4 text-sm text-ps-hint">{label}</p>;
}

/** A link out of the portal, used by the two activation pages. */
export function PortalLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link href={href} className="text-sm font-medium text-brand-dark hover:underline">
      {children}
    </Link>
  );
}

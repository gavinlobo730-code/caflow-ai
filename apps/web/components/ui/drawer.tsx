"use client";

/**
 * Drawer — a reusable right-side slide-over sheet (Batch 2).
 *
 * Extracted from the bespoke overlay the Sales invoice detail view used inline, so
 * every workspace surface shares one accessible, responsive sheet. Behaviour mirrors
 * the original: a dimmed click-away overlay, a right-anchored white panel that scrolls
 * its own body, and a sticky header with a close button. On small screens the panel
 * goes full-width (a mobile sheet).
 *
 * Accessibility: role="dialog" + aria-modal, labelled by its title; Escape closes;
 * focus moves into the panel on open and is restored to the previously focused element
 * on close; a click on the overlay (but not the panel) closes; Tab and Shift+Tab stay inside
 * the panel (POST-A-130: it declared aria-modal and let focus walk out to the page behind),
 * and the page behind does not scroll while it is open.
 */
import { useEffect, useRef, type ReactNode } from "react";
import { KEYBOARD_ROOM_STYLE } from "@/lib/layout/keyboardRoom";
import { X } from "lucide-react";
import { inBody } from "@/lib/ui/inBody";
import { giveFocusBack, keepTheKeyboardInside, trapTabKey, whoOpenedTheDialog } from "@/lib/ui/focusTrap";
import { lockBodyScroll } from "@/lib/ui/scrollLock";
import { closeAfterTheFocusedDateCommits } from "@/lib/dates/closeAfterDateCommit";
import { escapeBelongsToAnOpenPicker, openOverlay } from "@/lib/ui/overlayStack";

export interface DrawerProps {
  open: boolean;
  onClose: () => void;
  /** Header content (e.g. the invoice number). Omit to render a header-less sheet. */
  title?: ReactNode;
  /** Max-width utility for the panel on ≥sm screens. Full-width below sm. */
  widthClass?: string;
  /** Accessible name when `title` is not a plain string. */
  ariaLabel?: string;
  /** Which edge the panel slides from. The right by default; the product's menu on a phone opens from the left (POST-A-679),
   *  and a list a phone chooses from (a section's headings, POST-A-681) rises from the bottom, no taller than most of the screen. */
  side?: "left" | "right" | "bottom";
  /** The panel's background and text colour. White by default; the menu is in the side menu's navy. */
  surfaceClass?: string;
  /** An id for the panel, so the button that opens it can name it in `aria-controls`. */
  id?: string;
  children: ReactNode;
}

export function Drawer({
  open,
  onClose,
  title,
  widthClass = "sm:max-w-md",
  ariaLabel,
  side = "right",
  surfaceClass = "bg-white",
  id,
  children,
}: DrawerProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const restoreFocusRef = useRef<HTMLElement | null>(null);
  // WHO OPENED THIS IS READ IN THE RENDER THAT FIRST DRAWS IT (POST-A-555), for the reason given in `Modal`: a field inside that takes the
  // focus itself does so while React commits, before the effect below runs, and the effect would then take that field for the opener.
  const openerRef = useRef<HTMLElement | null>(null);
  const openerHeldRef = useRef(false);
  if (open && !openerHeldRef.current) {
    openerRef.current = typeof document === "undefined" ? null : ((document.activeElement as HTMLElement | null) ?? null);
    openerHeldRef.current = true;
  } else if (!open) {
    openerHeldRef.current = false;
  }
  // Callers pass an inline arrow, so `onClose` is a new function on every render of the parent. The effect below moves focus when the
  // drawer opens and gives it back when it closes; depending on `onClose` would run both at every render of the parent and pull the
  // cursor out of the field the person is typing in. Escape reads the latest one through this ref instead.
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  // Escape-to-close + Tab trap + focus management + scroll lock. Only active while open.
  useEffect(() => {
    if (!open) return;
    restoreFocusRef.current = whoOpenedTheDialog(openerRef.current, panelRef.current);
    panelRef.current?.focus();
    const unlockScroll = lockBodyScroll();
    const overlay = openOverlay();
    // See Modal: a panel that changes what it shows takes the focused control away, and the panel takes the keyboard back (POST-A-555).
    const stopKeeping = keepTheKeyboardInside(panelRef.current, overlay.isTop);

    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        // A dialog opened over this drawer acts on Escape and this one waits (POST-A-128).
        if (!overlay.isTop()) return;
        // The picker's own handler runs first here (React's root is below the document) and has already closed its list and called
        // preventDefault: that Escape was the picker's (POST-A-128).
        if (e.defaultPrevented || escapeBelongsToAnOpenPicker(e.target as Element | null)) return;
        e.stopPropagation();
        // See Modal: a date box is left first, and the close runs on the next tick (POST-A-126).
        closeAfterTheFocusedDateCommits(() => onCloseRef.current());
        return;
      }
      trapTabKey(e, panelRef.current);
    }
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      stopKeeping();
      overlay.close();
      unlockScroll();
      // Restore focus to whatever opened the drawer (row action / link).
      giveFocusBack(restoreFocusRef.current);
    };
  }, [open]);

  if (!open) return null;

  // PRE-A-022: drawn in the body, so no parent's spacing, transform or filter can move the window-covering layer.
  return inBody(
    <div className={`fixed inset-0 z-50 flex ${side === "left" ? "justify-start" : side === "bottom" ? "items-end" : "justify-end"}`} style={side === "bottom" ? KEYBOARD_ROOM_STYLE : undefined}>
      <div className="absolute inset-0 bg-black/30" onClick={onClose} aria-hidden="true" />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === "string" ? title : ariaLabel}
        id={id}
        tabIndex={-1}
        className={`relative w-full ${widthClass} ${surfaceClass} ${side === "bottom" ? "max-h-[min(85dvh,100%)] rounded-t-2xl" : "h-full"} shadow-xl overflow-y-auto outline-hidden`}
      >
        {title !== undefined && (
          <div className="sticky top-0 bg-white border-b border-ps-border px-5 py-3 flex items-center justify-between z-10">
            <h3 className="text-sm font-semibold text-ps-ink font-mono">{title}</h3>
            <button onClick={onClose} className="text-ps-hint hover:text-ps-body" aria-label="Close">
              <X size={16} />
            </button>
          </div>
        )}
        {children}
      </div>
    </div>
  );
}

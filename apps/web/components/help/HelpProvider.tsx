"use client";

/**
 * HELP, FROM ANY SCREEN (POST-A-001): how this screen works where that is written, the keys that do something, and "Where is…?" for the rest. One panel, held by the shell and
 * opened by the "?" in the bar, by the "?" key, by "Help and keys" in the account menu (which is where a phone has it), and by "How this screen works" on the screens that have it.
 */
import dynamic from "next/dynamic";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { HelpCircle } from "lucide-react";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { Modal } from "@/components/ui/modal";
import { asksForHelp } from "@/lib/help/asksForHelp";
import { lettersOn } from "@/lib/keys/letterKeys";

/** What is written is loaded when it is asked for: every screen has the "?", and few people press it. */
const HelpPanel = dynamic(() => import("@/components/help/HelpPanel").then((m) => m.HelpPanel), {
  ssr: false, loading: () => <Modal title="Help" onClose={() => {}} maxWidthClass="max-w-2xl"><LoadingRegion label="Opening the help"><SkeletonText lines={8} /></LoadingRegion></Modal>,
});

const HelpContext = createContext<() => void>(() => undefined);
/** Opens the help panel. Nothing happens outside the shell, where there is none. */
export const useHelp = () => useContext(HelpContext);

export function HelpProvider({ onOpenGuide, children }: { onOpenGuide: () => void; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const show = useCallback(() => setOpen(true), []);
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key !== "?" || !lettersOn()) return;
      const at = e.target instanceof HTMLElement ? e.target : null;
      if (!asksForHelp(e, { tag: at?.tagName, editable: at?.isContentEditable, dialogOpen: !!document.querySelector('[role="dialog"]') })) return;
      e.preventDefault();
      setOpen(true);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <HelpContext.Provider value={show}>
      {children}
      {open && <HelpPanel onClose={() => setOpen(false)} onAsk={() => { setOpen(false); onOpenGuide(); }} />}
    </HelpContext.Provider>
  );
}

/** The link beside a statutory screen's heading. */
export function HowThisScreenWorks() {
  const open = useHelp();
  return (
    <button type="button" onClick={open} data-how-this-works className="inline-flex items-center gap-1 text-xs text-link hover:underline print:hidden">
      <HelpCircle size={13} aria-hidden /> How this screen works
    </button>
  );
}

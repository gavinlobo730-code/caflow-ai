"use client";

/**
 * THE KEYS THAT WORK ON EVERY SCREEN (POST-A-139): "g" and "n" wait for a second letter and show what it can be, and Ctrl+Enter presses the main button of the form that is open.
 *
 * It is in the shell, so every page loads it: it only listens. What the letters do is `lib/keys/chords.ts`, and the panel that shows it is loaded the first time one is pressed, with
 * a second letter that came first kept for it. The portals and the signed-out pages have no shell and so none of this.
 */
import dynamic from "next/dynamic";
import { useCallback, useEffect, useRef, useState } from "react";
import type { Lead } from "@/lib/keys/chords";
import { heard, isMainKey, letterOf, OPEN_OVER_THE_PAGE } from "@/lib/keys/listen";
import { lettersOn } from "@/lib/keys/letterKeys";
import { pressMainAction } from "@/lib/keys/onScreen";

const KeyPanel = dynamic(() => import("@/components/keys/KeyPanel").then((m) => m.KeyPanel), { ssr: false });

export function KeyLayer() {
  const [lead, setLead] = useState<Lead | null>(null);
  const early = useRef<string | null>(null);
  const close = useCallback(() => setLead(null), []);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.defaultPrevented) return;
      if (isMainKey(e)) { if (pressMainAction(document)) e.preventDefault(); return; }
      const at = e.target instanceof HTMLElement ? e.target : null;
      const letter = letterOf(e);
      if (!letter || !lettersOn() || !heard(e, { tag: at?.tagName, editable: at?.isContentEditable, somethingOpen: !!document.querySelector(OPEN_OVER_THE_PAGE) })) return;
      if (lead) { if (!document.querySelector("[data-key-panel]")) early.current = letter; return; }
      if (letter !== "g" && letter !== "n") return;
      e.preventDefault();
      early.current = null;
      setLead(letter);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [lead]);

  return lead ? <KeyPanel key={lead} lead={lead} early={early} onLead={setLead} onClose={close} /> : null;
}

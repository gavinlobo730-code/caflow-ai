"use client";

/**
 * What can be pressed next, shown while a letter key waits for its second letter (POST-A-139). Each line is a link or a button too, so a pointer works as well, and it is loaded the
 * first time it is asked for. It takes no focus: the page is as it was if the next key is not on it.
 */
import { useCallback, useEffect, useMemo, useRef, type RefObject } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth, usePermissions } from "@/lib/auth/AuthContext";
import { isPartnerOnlyAllowed } from "@/lib/auth/permissions";
import { mayOpen } from "@/lib/access/screenAccess";
import { choices, type Choice, type Lead } from "@/lib/keys/chords";
import { letterOf } from "@/lib/keys/listen";
import { newOnThisScreen } from "@/lib/keys/onScreen";
import { sectionsOffered, useClientNav } from "@/lib/workspace/ClientNavContext";
import { booksSectionsFor } from "@/lib/workspace/practiceWorkspace";

/** What the lead key offers the person on this screen. The help reads the same list. */
export function useChoices(lead: Lead): Choice[] {
  const { clientId, client } = useClientNav();
  const { can, resolved } = usePermissions();
  const { userRole } = useAuth();
  return useMemo(() => {
    const offered = sectionsOffered(can, resolved);
    return choices(lead, {
      clientId: clientId === "_placeholder" ? "" : clientId, can, sections: client?.is_internal ? booksSectionsFor(offered) : offered,
      mayOpen: (href) => mayOpen(href, { can, isPartner: isPartnerOnlyAllowed(userRole) }).allowed,
    });
  }, [lead, clientId, client, can, resolved, userRole]);
}

const ALONE = ["Shift", "Control", "Alt", "Meta", "CapsLock"];
const KBD = "inline-flex min-w-[1.25rem] justify-center rounded border border-ps-border bg-ps-bg px-1 py-0.5 text-2xs text-ps-ink";

export function KeyPanel({ lead, early, onLead, onClose }: { lead: Lead; early: RefObject<string | null>; onLead: (lead: Lead) => void; onClose: () => void }) {
  const router = useRouter();
  const offered = useChoices(lead);
  const here = useMemo(() => (lead === "n" ? newOnThisScreen(document) : []), [lead]);
  const box = useRef<HTMLDivElement>(null);

  const take = useCallback((key: string, code: string): boolean => {
    const letter = letterOf({ key, code });
    const own = /^[1-9]$/.test(key) ? here[Number(key) - 1] : letter === "n" ? here[0] : undefined;
    const choice = offered.find((c) => c.key === letter);
    if (lead === "n" && own) { onClose(); own.press(); return true; }
    if (choice) { onClose(); router.push(choice.href); return true; }
    if ((letter === "g" || letter === "n") && letter !== lead) { onLead(letter); return true; }
    onClose();
    return false;
  }, [here, offered, lead, onClose, onLead, router]);

  // The second letter can be quicker than this panel's first load: the layer kept it, and it is read here, once the panel is there to hear the next one.
  useEffect(() => { const key = early.current; early.current = null; if (key) take(key, ""); }, [take, early]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (ALONE.includes(e.key)) return;
      if (e.ctrlKey || e.metaKey || e.altKey) { onClose(); return; }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); return; }
      if (take(e.key, e.code)) { e.preventDefault(); e.stopPropagation(); }
    }
    const onPointer = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) onClose(); };
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("pointerdown", onPointer, true);
    return () => { window.removeEventListener("keydown", onKey, true); window.removeEventListener("pointerdown", onPointer, true); };
  }, [take, onClose]);

  return (
    <div ref={box} data-key-panel={lead} role="status" aria-live="polite"
      className="fixed bottom-4 left-1/2 z-[45] w-max max-w-[min(56rem,calc(100vw-2rem))] -translate-x-1/2 rounded-xl border border-ps-border bg-white p-4 text-sm text-ps-body shadow-lg print:hidden">
      <p className="text-xs font-semibold text-ps-ink">{lead === "g" ? "Go to" : "New"} <span className="font-normal text-ps-label">Press a letter, or Esc to leave it.</span></p>
      {here.length > 0 && (
        <ul aria-label="On this screen" className="mt-2 flex flex-wrap gap-x-5 gap-y-1.5 border-b border-ps-border pb-2">
          {here.map((b, i) => (
            <li key={b.label}><button type="button" onClick={() => { onClose(); b.press(); }} className="flex items-baseline gap-2 text-left hover:underline">
              <kbd className={KBD}>{i === 0 ? "n" : i + 1}</kbd><span>{b.label}</span></button></li>
          ))}
        </ul>
      )}
      {offered.length === 0 && here.length === 0
        ? <p className="mt-2">{lead === "n" ? "There is nothing here that you can start." : "There is nowhere to go from here."}</p>
        : (
          <ul className="mt-2 grid grid-cols-3 gap-x-6 gap-y-1.5 max-sm:grid-cols-2">
            {offered.map((c) => (
              <li key={c.key}><Link href={c.href} prefetch={false} onClick={onClose} className="flex items-baseline gap-2 hover:underline">
                <kbd className={KBD}>{c.key}</kbd><span>{c.label}{c.tally ? <span className="text-xs text-ps-hint"> ({c.tally} in Tally)</span> : null}</span></Link></li>
            ))}
          </ul>
        )}
    </div>
  );
}

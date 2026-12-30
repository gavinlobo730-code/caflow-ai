"use client";

/** What the help panel shows (POST-A-001): how the screen works where that is written, and the keys. Opened, and loaded, by `HelpProvider`. */
import { useMemo } from "react";
import { usePathname } from "next/navigation";
import { Compass } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { helpAt } from "@/lib/help/screenHelp";
import { keyName, SHORTCUTS } from "@/lib/help/shortcuts";
import { useChoices } from "@/components/keys/KeyPanel";
import { setLetters, useLetterKeys } from "@/lib/keys/letterKeys";
import { isMacPlatform } from "@/lib/ui/duplicateLineKey";

export function HelpPanel({ onClose, onAsk }: { onClose: () => void; onAsk: () => void }) {
  // The address bar is asked, not the router alone: a client page is one built file served at every client's address.
  const routed = usePathname() ?? "";
  const help = useMemo(() => helpAt(typeof window === "undefined" ? routed : window.location.pathname), [routed]);
  const mac = isMacPlatform();
  const letters = useLetterKeys();
  const to = useChoices("g");
  const start = useChoices("n");
  return (
    <Modal title={help ? `How ${help.name} works` : "Help"} onClose={onClose} maxWidthClass="max-w-2xl"
      footer={<div className="flex flex-wrap items-center justify-between gap-3"><span className="text-xs text-ps-label">Looking for a screen or a job you cannot find?</span>
        <Button size="sm" variant="outline" onClick={onAsk}><Compass size={13} aria-hidden /> Ask where it is</Button></div>}>
      <div className="space-y-5" data-help-panel={help?.id ?? "general"}>
        {help && (
          <section className="space-y-3 text-sm text-ps-body">
            <p>{help.about}</p>
            <ol className="list-decimal space-y-2 pl-5">{help.steps.map((s) => <li key={s}>{s}</li>)}</ol>
            <div className="rounded-lg border border-ps-border bg-ps-bg p-3">
              <p className="text-xs font-semibold text-ps-ink">What it does not do</p>
              {help.not.map((s) => <p key={s} className="mt-1 text-xs">{s}</p>)}
            </div>
          </section>
        )}
        <section aria-label="Keys">
          <h3 className="text-sm font-semibold text-ps-ink">Keys</h3>
          <div className="mt-2 grid grid-cols-2 gap-x-6 gap-y-4 max-sm:grid-cols-1">
            {SHORTCUTS.map((g) => (
              <KeyList key={g.where} where={g.where} mac={mac} keys={g.keys.filter((k) => letters || !isOneLetter(k.keys))} />
            ))}
            {letters && to.length > 0 && <KeyList where="To go somewhere from here" mac={mac} keys={to.map((c) => ({ keys: ["g", c.key], does: c.label }))} />}
            {letters && start.length > 0 && <KeyList where="To start something new here" mac={mac}
              keys={start.map((c) => ({ keys: ["n", c.key], does: c.tally ? `${c.label} (${c.tally} in Tally)` : c.label }))} />}
          </div>
          <label className="mt-4 flex items-start gap-2 text-xs text-ps-body">
            <input type="checkbox" checked={letters} onChange={(e) => setLetters(e.target.checked)} className="mt-0.5 h-3.5 w-3.5 accent-brand-dark" />
            <span>Use the keys that are one letter (g, n and ?). Turn them off if something types for you, such as dictation. This browser remembers it.</span>
          </label>
        </section>
      </div>
    </Modal>
  );
}

/** A key that is one letter or sign with nothing held: the ones the person may turn off. */
const isOneLetter = (keys: readonly string[]): boolean => keys.length === 1 && /^[a-z?]$/.test(keys[0]);

function KeyList({ where, keys, mac }: { where: string; keys: readonly { keys: readonly string[]; does: string }[]; mac: boolean }) {
  return (
    <div>
      <p className="text-xs font-medium text-ps-label">{where}</p>
      <dl className="mt-1 space-y-1.5 text-xs">
        {keys.map((k) => (
          <div key={k.does} className="flex items-baseline gap-2">
            <dt className="flex shrink-0 gap-1">{k.keys.map((one) => <kbd key={one} className="rounded border border-ps-border bg-ps-bg px-1.5 py-0.5 text-2xs text-ps-ink">{keyName(one, mac)}</kbd>)}</dt>
            <dd className="text-ps-body">{k.does}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

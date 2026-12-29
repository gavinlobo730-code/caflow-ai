"use client";

/** What the help panel shows (POST-A-001): how the screen works where that is written, and the keys. Opened, and loaded, by `HelpProvider`. */
import { useMemo } from "react";
import { usePathname } from "next/navigation";
import { Compass } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { helpAt } from "@/lib/help/screenHelp";
import { keyName, SHORTCUTS } from "@/lib/help/shortcuts";
import { isMacPlatform } from "@/lib/ui/duplicateLineKey";

export function HelpPanel({ onClose, onAsk }: { onClose: () => void; onAsk: () => void }) {
  // The address bar is asked, not the router alone: a client page is one built file served at every client's address.
  const routed = usePathname() ?? "";
  const help = useMemo(() => helpAt(typeof window === "undefined" ? routed : window.location.pathname), [routed]);
  const mac = isMacPlatform();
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
              <div key={g.where}>
                <p className="text-xs font-medium text-ps-label">{g.where}</p>
                <dl className="mt-1 space-y-1.5 text-xs">
                  {g.keys.map((k) => (
                    <div key={k.does} className="flex items-baseline gap-2">
                      <dt className="flex shrink-0 gap-1">{k.keys.map((one) => <kbd key={one} className="rounded border border-ps-border bg-ps-bg px-1.5 py-0.5 text-2xs text-ps-ink">{keyName(one, mac)}</kbd>)}</dt>
                      <dd className="text-ps-body">{k.does}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            ))}
          </div>
        </section>
      </div>
    </Modal>
  );
}

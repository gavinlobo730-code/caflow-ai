"use client";
/**
 * The "Saved filters" menu of a list (POST-A-142): choose one of the filters this browser keeps, save the one in force under a name, or
 * remove one. The rules are `lib/table/savedFilters.ts`; this is the menu.
 *
 * Kept in this browser, like the list's last filters, and the menu says so: a CA who signs in on another computer does not find them.
 */
import { useEffect, useRef, useState } from "react";
import { Bookmark, Check, Trash2 } from "lucide-react";
import { useMenuDismiss } from "@/lib/ui/useMenuDismiss";
import { applicable, describeSaved, inForce, NAME_MAX, readSavedFilters, withoutSaved, withSaved, type SavedFilter } from "@/lib/table/savedFilters";
import type { FilterDef, FilterValue, SortState } from "@/lib/table/types";

type View = { search: string; filters: Record<string, FilterValue>; sort: SortState | null };

export function SavedFilters<T>({ storageKey, now, defs, labels, onUse, buttonClass }: {
  storageKey: string;
  now: View;
  defs: FilterDef<T>[];
  /** The names of filters this list has at other times and not now (its Type box, opened for one type). */
  labels?: Readonly<Record<string, string>>;
  onUse: (view: View) => void;
  buttonClass: string;
}) {
  const [open, setOpen] = useState(false);
  const [list, setList] = useState<SavedFilter[]>([]);
  const [name, setName] = useState("");
  const [said, setSaid] = useState<string | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  useMenuDismiss(open, () => setOpen(false), { opener, menu }, { outsideClick: true });

  useEffect(() => {
    try { setList(readSavedFilters(localStorage.getItem(storageKey))); } catch { /* no storage in this browser: nothing is kept, and Save says so */ }
  }, [storageKey]);

  function keep(next: SavedFilter[]): boolean {
    try { localStorage.setItem(storageKey, JSON.stringify(next)); } catch { return false; }
    setList(next);
    return true;
  }

  function save() {
    const got = withSaved(list, name, now);
    if ("problem" in got) { setSaid(got.problem); return; }
    if (!keep(got.list)) { setSaid("This browser would not keep it. Its storage is full or switched off."); return; }
    setSaid(`Saved as "${name.trim()}".`);
    setName("");
  }

  function use(saved: SavedFilter) {
    const { leftOut, ...view } = applicable(saved, defs, labels);
    onUse(view);
    if (leftOut.length === 0) { setSaid(null); setOpen(false); opener.current?.focus(); return; }
    setSaid(`Used without ${leftOut.join(" and ")}: what it named is not a choice on this list now.`);
  }

  const current = inForce(list, now);
  return (
    <div className="relative">
      <button ref={opener} type="button" className={buttonClass} aria-expanded={open} aria-haspopup="true"
        onClick={() => { setSaid(null); setOpen((o) => !o); }}>
        <Bookmark size={13} /> <span className="max-w-[10rem] truncate">{current ? current.name : "Saved filters"}</span>
      </button>
      {open && (
        <div ref={menu} role="group" aria-label="Saved filters"
          className="absolute right-0 z-20 mt-1 w-80 rounded-lg border border-ps-border bg-white p-2 shadow-lg max-sm:fixed max-sm:inset-x-4 max-sm:bottom-4 max-sm:z-40 max-sm:w-auto">
          <ul className="max-h-64 overflow-y-auto">
            {list.map((f) => (
              <li key={f.name} className="flex items-start gap-1 rounded-md hover:bg-ps-bg">
                <button type="button" onClick={() => use(f)} className="min-w-0 flex-1 px-2 py-1.5 text-left">
                  <span className="flex items-center gap-1 text-xs font-medium text-ps-ink">{f.name}{current?.name === f.name && <Check size={12} aria-label="in use" />}</span>
                  <span className="block text-3xs text-ps-label">{describeSaved(f, defs)}</span>
                </button>
                <button type="button" aria-label={`Remove ${f.name}`} onClick={() => { keep(withoutSaved(list, f.name)); setSaid(`"${f.name}" was removed.`); }}
                  className="p-2 text-ps-hint hover:text-state-problem"><Trash2 size={12} /></button>
              </li>
            ))}
          </ul>
          {list.length === 0 && <p className="px-2 py-1 text-xs text-ps-label">Filter the list, then save the filters under a name.</p>}
          <form className="mt-1 flex items-center gap-1.5 border-t border-ps-border px-1 pt-2" onSubmit={(e) => { e.preventDefault(); save(); }}>
            <input value={name} onChange={(e) => { setName(e.target.value); setSaid(null); }} maxLength={NAME_MAX} aria-label="Name for these filters" placeholder="Name for these filters"
              className="min-w-0 flex-1 rounded-lg border border-ps-border px-2 py-1 text-xs focus:outline-hidden focus:ring-1 focus:ring-brand" />
            <button type="submit" className={buttonClass}>Save</button>
          </form>
          <p role="status" className="px-1 pt-1 text-3xs text-ps-label">{said ?? "Kept in this browser. A name already used is replaced."}</p>
        </div>
      )}
    </div>
  );
}

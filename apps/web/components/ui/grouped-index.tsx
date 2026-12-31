"use client";

/**
 * A SECTION'S HEADINGS, AS A LIST BESIDE WHAT IS OPEN (POST-A-681, the owner's choice of 11-12-2026, IST).
 *
 * The owner chose this shape for a page whose items used to be one long column: the items sit under headings in a list on
 * the left, each heading a drop-down with its icon and how many items it holds, and the item chosen fills the right. Only
 * the heading holding the open item starts open, so the list says where the person is; any heading opens or closes with a
 * click. Reports uses it first, and Settings and a client's Income Tax take the same list.
 *
 * ON A LAPTOP (lg and up) the list is a column the page scrolls past, and "Hide the list" folds it to a strip of the
 * headings' icons so a wide report has the room; a click on an icon opens the list at that heading.
 * BELOW lg the item comes first: a box at the top says where the person is, and tapping it opens the same headings from
 * the bottom of the screen (the shared Drawer). Choosing an item closes it.
 *
 * An item is a link, so a middle-click or Ctrl-click opens it in a new tab (POST-A-588). An item that still opens in
 * another section says which, so a click that leaves the page is never a surprise.
 *
 * It decides nothing: the caller passes the groups (already filtered by any search) and the open item.
 */
import Link from "next/link";
import { useEffect, useId, useState, type ReactNode } from "react";
import { ArrowUpRight, ChevronDown, PanelLeftClose, PanelLeftOpen, Search, X, type LucideIcon } from "lucide-react";
import { Drawer } from "@/components/ui/drawer";
import { PageHeader } from "@/components/ui/page-header";

export interface IndexEntry {
  id: string;
  label: string;
  href: string;
  /** The section the entry still opens in, said beside it; null for one that opens here. */
  elsewhere?: string | null;
}

export interface IndexGroup {
  id: string;
  label: string;
  icon: LucideIcon;
  entries: IndexEntry[];
}

export interface GroupedIndexProps {
  /** The section's name, at the top of the list: "Reports". */
  title: string;
  /** What the phone's box offers: "All reports". */
  allLabel: string;
  /** What the phone's box says when nothing is open: "Choose a report". */
  chooseLabel: string;
  groups: IndexGroup[];
  /** The open item's id, or null. */
  activeId: string | null;
  /** A search over the items; the caller filters `groups` by it. Every heading with a match is shown open. */
  search?: { value: string; onChange: (value: string) => void; placeholder: string };
  /** Said in the list when a search matches nothing. */
  noMatch?: ReactNode;
  /** When nothing is open, a phone draws the headings themselves, closed, under the section's name, instead of a box that
   *  opens them from the bottom of the screen; the page's own home is then for a laptop only (the owner's phone check,
   *  11-12-2026 IST: Reports listed every report one under another before one was chosen). */
  homeOnPhone?: { subtitle: string; note?: ReactNode };
}

/** The heading holding the open item: the first one, so a starred report opens its Favourites heading. */
export function groupOf(groups: IndexGroup[], activeId: string | null): IndexGroup | null {
  if (!activeId) return null;
  return groups.find((g) => g.entries.some((e) => e.id === activeId)) ?? null;
}

export function GroupedIndex({ title, allLabel, chooseLabel, groups, activeId, search, noMatch, homeOnPhone }: GroupedIndexProps) {
  const activeGroup = groupOf(groups, activeId);
  const activeEntry = (activeGroup?.entries ?? []).find((e) => e.id === activeId) ?? null;
  const [open, setOpen] = useState<Set<string>>(() => new Set(activeGroup ? [activeGroup.id] : []));
  // Moving to an item under another heading opens that heading too; nothing the person opened is closed for them.
  const activeGroupId = activeGroup?.id ?? null;
  useEffect(() => {
    if (!activeGroupId) return;
    setOpen((prev) => (prev.has(activeGroupId) ? prev : new Set(prev).add(activeGroupId)));
  }, [activeGroupId]);
  const [folded, setFolded] = useState(false);
  const [sheet, setSheet] = useState(false);
  const searching = (search?.value ?? "").trim() !== "";
  const isOpen = (id: string) => searching || open.has(id);
  const toggle = (id: string) => setOpen((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  const list = (onPick?: () => void) => (
    <>
      {search && (
        <label className="relative mb-2 block">
          <span className="sr-only">{search.placeholder}</span>
          <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ps-hint" aria-hidden />
          <input
            type="search"
            value={search.value}
            onChange={(e) => search.onChange(e.target.value)}
            placeholder={search.placeholder}
            className="w-full rounded-lg border border-ps-border-strong bg-white py-2 pl-9 pr-3 text-sm text-ps-ink placeholder:text-ps-hint focus:border-brand focus:outline-hidden"
          />
        </label>
      )}
      {groups.length === 0 && searching && noMatch}
      <div className="space-y-2">
        {groups.map((g) => (
          <GroupBlock key={g.id} group={g} open={isOpen(g.id)} onToggle={() => toggle(g.id)} activeId={activeId} onPick={onPick} />
        ))}
      </div>
    </>
  );

  const ActiveIcon = (activeGroup ?? groups[0])?.icon;

  return (
    <>
      {/* The laptop's list. */}
      {folded ? (
        <nav aria-label={title}
          className="hidden shrink-0 flex-col items-center gap-2 border-r border-ps-border bg-ps-bg py-3 lg:sticky lg:top-0 lg:flex lg:h-[calc(100dvh-3rem)] lg:w-14 lg:self-start lg:overflow-y-auto print:hidden">
          <button type="button" onClick={() => setFolded(false)} aria-label={`Show the ${title} list`} title="Show the list"
            className="flex h-9 w-9 items-center justify-center rounded-lg border border-ps-border-strong bg-white text-ps-label hover:text-ps-ink">
            <PanelLeftOpen size={16} aria-hidden />
          </button>
          {groups.map((g) => {
            const Icon = g.icon;
            const here = g.id === activeGroup?.id;
            return (
              <button key={g.id} type="button" title={g.label} aria-label={`${g.label}: show the list`}
                onClick={() => { setFolded(false); setOpen((prev) => new Set(prev).add(g.id)); }}
                className={`relative flex h-9 w-9 items-center justify-center rounded-lg text-ps-label hover:bg-white hover:text-ps-ink ${
                  here ? "bg-white text-ps-ink shadow-sm before:absolute before:inset-y-1.5 before:left-0 before:w-[3px] before:rounded-full before:bg-gold" : ""}`}>
                <Icon size={16} aria-hidden />
              </button>
            );
          })}
        </nav>
      ) : (
        <nav aria-label={title}
          className="hidden shrink-0 border-r border-ps-border bg-ps-bg p-3.5 lg:sticky lg:top-0 lg:block lg:h-[calc(100dvh-3rem)] lg:w-[21rem] lg:self-start lg:overflow-y-auto print:hidden">
          <div className="mb-2.5 flex items-center justify-between px-1">
            <span className="text-base font-bold text-ps-ink">{title}</span>
            <button type="button" onClick={() => setFolded(true)}
              className="inline-flex min-h-8 items-center gap-1.5 rounded-md px-1.5 text-xs text-ps-label hover:text-ps-ink">
              <PanelLeftClose size={15} aria-hidden /> Hide the list
            </button>
          </div>
          {list()}
        </nav>
      )}

      {/* Below lg with nothing open, where the section asks for it: the headings themselves, closed, under its name. */}
      {homeOnPhone && !activeEntry ? (
        <div className="space-y-4 px-4 pb-6 pt-4 sm:px-6 lg:hidden print:hidden">
          <PageHeader title={title} subtitle={homeOnPhone.subtitle}>{homeOnPhone.note}</PageHeader>
          <div>{list()}</div>
        </div>
      ) : (
      /* Below lg: where the person is, and the same list from the bottom of the screen. */
      <div className="px-4 pt-4 sm:px-6 lg:hidden print:hidden">
        <button type="button" onClick={() => setSheet(true)} aria-haspopup="dialog"
          className="flex w-full items-center gap-3 rounded-xl border border-ps-border-strong bg-white px-3 py-2.5 text-left">
          {ActiveIcon && (
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-brand-light bg-brand-surface">
              <ActiveIcon size={15} className="text-brand" aria-hidden />
            </span>
          )}
          <span className="min-w-0 flex-1">
            <span className="block truncate text-2xs text-ps-label">{activeGroup?.label ?? title}</span>
            <span className="block truncate text-sm font-semibold text-ps-ink">{activeEntry?.label ?? chooseLabel}</span>
          </span>
          <span className="shrink-0 text-xs font-semibold text-link">{allLabel}</span>
          <ChevronDown size={16} className="shrink-0 text-link" aria-hidden />
        </button>
        <Drawer open={sheet} onClose={() => setSheet(false)} side="bottom" widthClass="" surfaceClass="bg-ps-bg" ariaLabel={allLabel}>
          <div className="px-4 pb-6 pt-2">
            <div className="mx-auto mb-3 h-1 w-10 rounded-full bg-ps-border-strong" aria-hidden />
            <div className="mb-3 flex items-center justify-between">
              <span className="text-base font-bold text-ps-ink">{allLabel}</span>
              <button type="button" onClick={() => setSheet(false)}
                className="inline-flex min-h-9 items-center gap-1 rounded-md px-2 text-sm font-semibold text-link hover:text-link-hover">
                <X size={15} aria-hidden /> Close
              </button>
            </div>
            {list(() => setSheet(false))}
          </div>
        </Drawer>
      </div>
      )}
    </>
  );
}

function GroupBlock({ group, open, onToggle, activeId, onPick }: {
  group: IndexGroup; open: boolean; onToggle: () => void; activeId: string | null; onPick?: () => void;
}) {
  const listId = useId();
  const Icon = group.icon;
  return (
    <div>
      <button type="button" onClick={onToggle} aria-expanded={open} aria-controls={listId}
        className={`flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left ${
          open ? "hover:bg-white" : "border border-ps-border bg-white hover:border-ps-border-strong"}`}>
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-brand-light bg-brand-surface">
          <Icon size={15} className="text-brand" aria-hidden />
        </span>
        <span className="min-w-0 flex-1 truncate text-sm font-bold text-ps-ink">{group.label}</span>
        <span className="shrink-0 rounded-full bg-ps-muted px-2 text-2xs text-ps-label">{group.entries.length}</span>
        <ChevronDown size={15} className={`shrink-0 text-ps-label transition-transform ${open ? "rotate-180" : ""}`} aria-hidden />
      </button>
      {open && (
        <ul id={listId} className="mb-1 ml-[1.3rem] mt-1.5 border-l-2 border-ps-border pl-2.5">
          {group.entries.map((e) => {
            const here = e.id === activeId;
            return (
              <li key={e.id}>
                <Link href={e.href} onClick={onPick} aria-current={here ? "page" : undefined}
                  className={`relative my-0.5 flex min-h-9 items-center gap-2 rounded-lg px-2.5 py-1.5 text-sm ${
                    here
                      ? "bg-white font-semibold text-ps-ink shadow-sm before:absolute before:inset-y-1 before:left-0 before:w-[3px] before:rounded-full before:bg-gold"
                      : "text-ps-label hover:bg-white hover:text-ps-body"}`}>
                  <span className="min-w-0 flex-1">{e.label}</span>
                  {e.elsewhere && (
                    <span className="inline-flex shrink-0 items-center gap-0.5 text-2xs text-ps-hint">
                      {e.elsewhere}<ArrowUpRight size={12} aria-hidden />
                      <span className="sr-only">(opens there)</span>
                    </span>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

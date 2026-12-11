"use client";

/**
 * Settings, as a list of headings beside the setting that is open (POST-A-681, the owner's choice of 11-12-2026, IST).
 *
 * It replaced the row of six tabs across the top (PRE-A-023), which the owner did not like: the same six headings sit in
 * the list on the left, each a drop-down with its icon and count, only the open setting's heading starting open, and the
 * setting fills the right. The list is the shared one Reports uses (components/ui/grouped-index.tsx), and its headings and
 * entries are lib/settings/groups.ts, the one list the Settings home and the Settings panel also read. On a laptop the
 * navy side menu is not drawn over Settings, since this list is Settings' menu; on a phone a box at the top opens the same
 * headings from the bottom of the screen.
 */
import { Suspense, type ReactNode } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { Building2, FileText, Landmark, ShieldCheck, Sparkles, User } from "lucide-react";
import { GroupedIndex, type IndexGroup } from "@/components/ui/grouped-index";
import { useScreenAccess } from "@/lib/access/useScreenAccess";
import { SETTINGS_GROUPS, groupEntries, settingsEntryAt, type SettingsGroupId } from "@/lib/settings/groups";

const ICONS: Record<SettingsGroupId, typeof User> = {
  profile: User, firm: Building2, security: ShieldCheck, documents: FileText, statutory: Landmark, ai: Sparkles,
};

export function SettingsFrame({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-full flex-col lg:flex-row">
      {/* The list reads the address's query, which a static export may only do inside a Suspense boundary; the setting
          beside it is outside the boundary, so it is drawn once. */}
      <Suspense fallback={null}>
        <SettingsIndex />
      </Suspense>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

function SettingsIndex() {
  const access = useScreenAccess();
  const active = settingsEntryAt(usePathname() ?? "/settings", useSearchParams());
  const groups: IndexGroup[] = SETTINGS_GROUPS
    .map((g) => ({ id: g.id, label: g.label, icon: ICONS[g.id], entries: groupEntries(g, access) }))
    .filter((g) => g.entries.length > 0);
  return <GroupedIndex title="Settings" allLabel="All settings" chooseLabel="Choose a setting" groups={groups} activeId={active} />;
}

import type { ReactNode } from "react";
import { SettingsFrame } from "@/components/settings/SettingsFrame";

// Every Settings page opens beside the list of Settings' headings (POST-A-681, the owner's choice of 11-12-2026, IST),
// which replaced the row of tabs across the top (PRE-A-023). The headings are lib/settings/groups.ts; a page keeps the
// address it had, and the home's groups are `/settings?tab=`, so no route is added.
export default function SettingsLayout({ children }: { children: ReactNode }) {
  return <SettingsFrame>{children}</SettingsFrame>;
}

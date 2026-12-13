// The GST workspace is one screen in five files since 13-12-2026 (POST-A-133): the workspace, what its tabs share, and the three tabs it
// loads when they are opened. A rule that reads "the GST screen's code" reads all five, in this order, so a sentence or a call that
// moved into a tab's own file is still found where the rule looks for it.
import fs from "node:fs";
import path from "node:path";

export const GST_WORKSPACE_FILES = [
  "components/gst/GstWorkspace.tsx",
  "components/gst/gstWorkspaceShared.tsx",
  "components/gst/Gstr2bTab.tsx",
  "components/gst/FilingHistoryTab.tsx",
  "components/gst/Gstr9Tab.tsx",
] as const;

/** The five files' text joined, each read from `web` (the apps/web folder). */
export function gstWorkspaceSource(web: string): string {
  return GST_WORKSPACE_FILES.map((rel) => fs.readFileSync(path.join(web, rel), "utf8")).join("\n");
}

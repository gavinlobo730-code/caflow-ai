/** Whether "?" pressed here asks for help: never while somebody is typing, with a chord held, or with a dialog open over the page. */
export function asksForHelp(e: { key: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean }, at: { tag?: string; editable?: boolean; dialogOpen: boolean }): boolean {
  if (e.key !== "?" || e.ctrlKey || e.metaKey || e.altKey || at.dialogOpen || at.editable) return false;
  return !["INPUT", "TEXTAREA", "SELECT"].includes((at.tag ?? "").toUpperCase());
}

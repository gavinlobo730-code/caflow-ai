/**
 * THE LETTER KEYS: "g" SAYS WHERE YOU CAN GO AND "n" WHAT YOU CAN START, AND THE NEXT LETTER DOES IT (POST-A-139).
 *
 * One list, read by the layer that takes the keys, by the panel that shows them while they wait for the second letter, and by the help, so the help cannot teach a key that does
 * something else. What a person is offered is what the menus offer them: a client's section by the menu's own rule, a firm screen by `lib/access/screenAccess`, a new entry by the
 * pair its own button asks.
 *
 * WHY LETTERS AND NOT TALLY'S F4 TO F9. A browser keeps F5, F6, F7 and Alt with a letter for itself (reload, the address bar, caret browsing, its menus), and a page that takes some
 * of them and not the others teaches a hand that then reloads the page. The key Tally opens the same voucher with is written beside each, for the hand that knows it
 * (help.tallysolutions.com, "Keyboard Shortcuts in TallyPrime", read 29-12-2026).
 *
 * WHEN THEY ARE HEARD. Never while somebody is typing, with a key held, or with a dialog, a menu or a list open; and a person may turn them off (`letterKeys.ts`), because a program
 * that types for somebody (dictation, some screen readers) would set them off.
 */
export type Lead = "g" | "n";

export interface Choice {
  /** The second key: one small letter. */
  key: string;
  label: string;
  href: string;
  /** The key Tally opens the same voucher with. */
  tally?: string;
}

/** The client sections a letter goes to. The label, the address and who is offered it are the menu's own; a section with no letter here is reached from the menu or by search. */
export const SECTION_KEYS: Readonly<Record<string, string>> = {
  overview: "o", accounting: "a", sales: "s", purchases: "p", bank: "b", inventory: "i", compliance: "c", payroll: "y", "fixed-assets": "f", "year-end": "e", tax: "x",
  reports: "r", documents: "d", tasks: "k", portal: "l",
};

interface Place { key: string; label: string; path: string; requires?: readonly [string, string]; tally?: string }

/** Inside a client, beside the sections: the three places a day's work goes back to. */
export const IN_CLIENT: readonly Place[] = [
  { key: "j", label: "Journal entries", path: "accounting?tab=journal", requires: ["accounting", "read"] },
  { key: "g", label: "GST", path: "compliance/gst", requires: ["gst", "read"] },
  { key: "t", label: "TDS", path: "compliance/tds", requires: ["tds", "read"] },
];
export const OUT_OF_CLIENT: readonly Place[] = [
  { key: "h", label: "Home", path: "/" },
  { key: "u", label: "All clients", path: "/clients" },
];
/** The firm's own screens. Each is offered as the firm menu offers it. */
export const IN_FIRM: readonly Place[] = [
  { key: "h", label: "Home", path: "/" },
  { key: "c", label: "Clients", path: "/clients" },
  { key: "d", label: "Compliance calendar", path: "/deadlines" },
  { key: "f", label: "Prepare returns", path: "/deadlines/returns" },
  { key: "t", label: "Tasks", path: "/tasks" },
  { key: "w", label: "My work", path: "/work" },
  { key: "v", label: "Approvals", path: "/approvals" },
  { key: "a", label: "Accounting", path: "/accounting" },
  { key: "e", label: "Team", path: "/team" },
  { key: "g", label: "GST", path: "/gst" },
  { key: "s", label: "TDS", path: "/tds" },
  { key: "x", label: "Income tax", path: "/income-tax" },
  { key: "y", label: "Payroll", path: "/payroll" },
  { key: "p", label: "Pipeline", path: "/pipeline" },
  { key: "r", label: "Reports", path: "/reports" },
  { key: "k", label: "Knowledge base", path: "/knowledge" },
  { key: "m", label: "My practice", path: "/practice" },
];
/** The vouchers a client's books are kept with. Each opens the same form its own list's button opens. */
export const NEW_IN_CLIENT: readonly Place[] = [
  { key: "s", label: "Sales invoice", path: "sales/invoices/new/edit", requires: ["accounting", "write"], tally: "F8" },
  { key: "b", label: "Purchase bill", path: "purchases/bills/new/edit", requires: ["accounting", "write"], tally: "F9" },
  { key: "r", label: "Receipt from a customer", path: "sales?tab=receipts&new=1", requires: ["accounting", "write"], tally: "F6" },
  { key: "p", label: "Payment to a supplier", path: "purchases?tab=payments&new=1", requires: ["accounting", "write"], tally: "F5" },
  { key: "j", label: "Journal entry", path: "accounting/journal/new/edit", requires: ["accounting", "write"], tally: "F7" },
  { key: "c", label: "Credit note to a customer", path: "sales/credit-notes/new/edit", requires: ["accounting", "write"], tally: "Alt+F6" },
  { key: "d", label: "Debit note to a supplier", path: "purchases/debit-notes/new/edit", requires: ["accounting", "write"], tally: "Alt+F5" },
];
export const NEW_IN_FIRM: readonly Place[] = [{ key: "c", label: "Client", path: "/clients?add=1", requires: ["client", "write"] }];

export interface Offered { id: string; label: string; href: (clientId: string) => string }
export interface Context {
  /** The open client, or "" on a firm screen. */
  clientId: string;
  /** The client sections the side menu shows this person. */
  sections: readonly Offered[];
  can: (resource: string, action: string) => boolean;
  /** Whether the firm menu would open this address for them. */
  mayOpen: (href: string) => boolean;
}

/** What the lead key offers here, in the order it is drawn. */
export function choices(lead: Lead, at: Context): Choice[] {
  const held = (p: Place) => !p.requires || at.can(p.requires[0], p.requires[1]);
  const inside = (p: Place): Choice => ({ key: p.key, label: p.label, href: `/clients/${at.clientId}/${p.path}`, ...(p.tally ? { tally: p.tally } : {}) });
  const firm = (p: Place): Choice => ({ key: p.key, label: p.label, href: p.path });
  if (lead === "n") return at.clientId ? NEW_IN_CLIENT.filter(held).map(inside) : NEW_IN_FIRM.filter((p) => held(p) && at.mayOpen(p.path)).map(firm);
  if (!at.clientId) return IN_FIRM.filter((p) => at.mayOpen(p.path)).map(firm);
  const sections = at.sections.filter((s) => SECTION_KEYS[s.id]).map((s) => ({ key: SECTION_KEYS[s.id], label: s.label, href: s.href(at.clientId) }));
  return [...sections, ...IN_CLIENT.filter(held).map(inside), ...OUT_OF_CLIENT.filter((p) => at.mayOpen(p.path)).map(firm)];
}

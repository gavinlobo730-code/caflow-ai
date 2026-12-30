/**
 * The keys that do something in the product, for the help panel (POST-A-001).
 *
 * EACH LINE NAMES WHERE THE KEY IS HANDLED, and `scripts/the-help-names-what-is-on-the-screen.test.ts` fails a line whose handler is gone, so the panel never teaches a key
 * that no longer works. A key is listed where a person may use it, because most of them work only inside a line, a list or a date box.
 */
export interface Shortcut {
  /** The keys, in order. "mod" is Ctrl, or Command on a Mac. */
  keys: string[];
  does: string;
  /** The file that handles it and the text that must be in it. */
  held: readonly [file: string, text: string];
}
export interface ShortcutGroup { where: string; keys: Shortcut[] }

export const SHORTCUTS: readonly ShortcutGroup[] = [
  { where: "Anywhere", keys: [
    { keys: ["mod", "K"], does: "Search for a client, a screen or a record", held: ["components/AppShell.tsx", '(e.metaKey || e.ctrlKey) && e.key === "k"'] },
    { keys: ["g"], does: "Go somewhere: the letters it waits for are shown", held: ["components/keys/KeyLayer.tsx", 'letter !== "g" && letter !== "n"'] },
    { keys: ["n"], does: "Start something new, in the same way", held: ["components/keys/KeyLayer.tsx", 'letter !== "g" && letter !== "n"'] },
    { keys: ["mod", "Enter"], does: "Save, post or record the entry you are typing, where its button says so when you point at it", held: ["components/keys/KeyLayer.tsx", "isMainKey(e)"] },
    { keys: ["?"], does: "Open this help", held: ["components/help/HelpProvider.tsx", 'e.key !== "?"'] },
    { keys: ["Esc"], does: "Close the dialog or the menu that is open", held: ["components/ui/modal.tsx", '"Escape"'] },
  ] },
  { where: "In a list", keys: [
    { keys: ["↑", "↓"], does: "Go to the row above or below, once a row is chosen with Tab", held: ["lib/table/rowKeyboard.ts", 'case "ArrowDown":'] },
    { keys: ["Enter"], does: "Open the row", held: ["lib/table/rowKeyboard.ts", 'return "activate";'] },
  ] },
  { where: "In a date box", keys: [
    { keys: ["↑", "↓"], does: "A day later or a day earlier. A day and a month are enough: 5/7", held: ["components/ui/date-input.tsx", 'e.key === "ArrowUp" ? 1 : -1'] },
  ] },
  { where: "In a box you choose from", keys: [
    { keys: ["↑", "↓"], does: "Go through what matches what you typed", held: ["components/ui/combobox.tsx", 'case "ArrowDown":'] },
    { keys: ["Enter"], does: "Take the one that is marked", held: ["components/ui/combobox.tsx", 'case "Enter":'] },
    { keys: ["Tab"], does: "Take it and go to the next box", held: ["components/ui/combobox.tsx", 'case "Tab":'] },
  ] },
  { where: "In the lines of an invoice, a bill or a journal", keys: [
    { keys: ["Enter"], does: "Go to the next line", held: ["components/invoices/InvoiceEditor.tsx", "setFocusRow(idx + 1)"] },
    { keys: ["mod", "D"], does: "Copy the line you are on (a bill or a journal)", held: ["components/purchases/PurchaseBillEditor.tsx", "isDuplicateLineKey(e, isMacPlatform())"] },
  ] },
];

/** A key as it is written on the keyboard in front of the person. */
export const keyName = (key: string, mac: boolean): string => (key === "mod" ? (mac ? "⌘" : "Ctrl") : key);

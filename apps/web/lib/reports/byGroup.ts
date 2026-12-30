/** Which rows of a statement by group are drawn, and the file of it (POST-B-189). The rows, their order, their depth and every figure are the server's. Pure. */

export interface GroupRow {
  row: "group" | "account";
  id: string;
  code: string;
  name: string;
  kind: string;
  depth: number;
  /** The group it is directly in, null at the top. */
  under: string | null;
  figures: Record<string, number>;
  accounts?: number;
}

/** The rows with every group above them open. A row at the top is always drawn. */
export function rowsDrawn(rows: GroupRow[], open: ReadonlySet<string>): GroupRow[] {
  const above = new Map(rows.filter((r) => r.row === "group").map((r) => [r.id, r.under]));
  return rows.filter((r) => {
    for (let at = r.under; at !== null && at !== undefined; at = above.get(at) ?? null) if (!open.has(at)) return false;
    return true;
  });
}

export const everyGroup = (rows: GroupRow[]): Set<string> => new Set(rows.filter((r) => r.row === "group").map((r) => r.id));

/** Plain rupees for a file, every row of it whether drawn or not, each name set in by its depth. */
export function groupRowsForAFile(rows: GroupRow[], figures: string[]): Record<string, string>[] {
  return rows.map((r) => ({
    what: r.row === "group" ? "Group" : "Account", code: r.code, name: `${"    ".repeat(r.depth)}${r.name}`,
    ...Object.fromEntries(figures.map((f) => [f, ((r.figures[f] ?? 0) / 100).toFixed(2)])),
  }));
}

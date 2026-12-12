/**
 * A significant part of an asset, recorded as its component (Schedule II to the Companies Act 2013, paragraph 4(a), POST-B-214):
 * the register's order and the "Part of another asset" choice. The server decides whether a link is allowed; nothing here does.
 */

/** The register in its order, each whole asset followed by its components, so a part reads under the asset it belongs to. A component
 *  whose asset is not on this list (it has been disposed of before the part, which the server refuses, or is filtered out) stays where
 *  it is, so nothing is dropped. */
export function withComponentsUnderTheirAsset<T extends { id: string; component_of?: string | null; asset_code?: string }>(rows: T[]): T[] {
  const ids = new Set(rows.map((r) => r.id));
  const parts = new Map<string, T[]>();
  for (const r of rows) {
    if (r.component_of && ids.has(r.component_of)) parts.set(r.component_of, [...(parts.get(r.component_of) ?? []), r]);
  }
  const out: T[] = [];
  for (const r of rows) {
    if (r.component_of && ids.has(r.component_of)) continue;
    out.push(r, ...(parts.get(r.id) ?? []).sort((a, b) => String(a.asset_code ?? "").localeCompare(String(b.asset_code ?? ""))));
  }
  return out;
}

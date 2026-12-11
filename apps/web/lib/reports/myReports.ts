/**
 * "My reports" (POST-A-707, named by the owner on 11-12-2026, IST): a report shaped and saved under a name, kept beside the
 * Favourites at the top of the Reports list. What is saved is the report's ADDRESS, the report and the shape its address
 * carries (the columns, the grouping, a comparison with the year before), never a figure: opening a saved report asks the
 * server for the report again, on the year the Reports page is showing, so it can say nothing the report itself would not.
 *
 * Like the stars, a saved report is a per-viewer convenience kept in this browser, for the person who saved it, and the list
 * says so. It is not the firm's record of anything.
 */

export interface MyReport {
  /** Unique within the list. */
  id: string;
  /** The name the person gave it. */
  name: string;
  /** The report it shapes, an id of the Reports list. */
  report: string;
  /** The rest of its address: the shape, without the report and without a year. */
  query: string;
}

/** The longest name kept, so a saved report's name fits its line in the list. */
export const MY_REPORT_NAME_MAX = 60;

/** Where a person's saved reports are kept in this browser: one list per signed-in person, shared across their clients. */
export function myReportsKey(personId: string | null | undefined): string {
  return `practicesync.myReports.${personId || "signed-out"}`;
}

/** The saved list as stored, with anything that is not a saved report left out (a browser's storage is not trusted). */
export function readMyReports(raw: string | null): MyReport[] {
  if (!raw) return [];
  let parsed: unknown;
  try { parsed = JSON.parse(raw); } catch { return []; }
  if (!Array.isArray(parsed)) return [];
  const seen = new Set<string>();
  const out: MyReport[] = [];
  for (const r of parsed) {
    if (!r || typeof r !== "object") continue;
    const { id, name, report, query } = r as Record<string, unknown>;
    if (typeof id !== "string" || typeof name !== "string" || typeof report !== "string" || typeof query !== "string") continue;
    if (!id || !name.trim() || !report || seen.has(id)) continue;
    seen.add(id);
    out.push({ id, name: name.trim().slice(0, MY_REPORT_NAME_MAX), report, query: shapeQuery(new URLSearchParams(query)) });
  }
  return out;
}

/** The shape an address carries: every parameter but the report itself and a year, which a saved report does not keep. */
export function shapeQuery(params: URLSearchParams): string {
  const q = new URLSearchParams();
  for (const [k, v] of params) if (k !== "report" && k !== "fy" && k !== "view") q.append(k, v);
  return q.toString();
}

/** Why a name cannot be saved, or null. */
export function nameProblem(name: string, list: MyReport[], report: string): string | null {
  const n = name.trim();
  if (!n) return "Give it a name.";
  if (n.length > MY_REPORT_NAME_MAX) return `A name of ${MY_REPORT_NAME_MAX} characters or fewer.`;
  if (list.some((r) => r.report === report && r.name.toLowerCase() === n.toLowerCase())) return "A saved report of this report already has that name.";
  return null;
}

export function addMyReport(list: MyReport[], entry: MyReport): MyReport[] {
  return [...list.filter((r) => r.id !== entry.id), { ...entry, name: entry.name.trim() }];
}

export function removeMyReport(list: MyReport[], id: string): MyReport[] {
  return list.filter((r) => r.id !== id);
}

/** A saved report's address in one client's Reports. */
export function myReportHref(clientId: string, entry: Pick<MyReport, "report" | "query">): string {
  const q = new URLSearchParams(entry.query);
  q.set("report", entry.report);
  return `/clients/${clientId}/reports?${q.toString()}`;
}

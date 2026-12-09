/** What the client GST tab's dashboard draws, read from `GET /api/gst-workspace/` (the regime and the CURRENT period's dates).
 *  What is due NEXT is a different question, answered by `GET /api/compliance/next-due` (POST-A-688). */
export interface GSTDashboardData {
  gstr1Count: number;
  gstr3bCount: number;
  frequency: "monthly" | "quarterly";
  stateCategory: "X" | "Y" | null;
  gstr1Due: string;
  gstr3bDue: string;
  pmt06Due: string | null;
  iffDue: string | null;
  monthInQuarter: number | null;
  currentPeriod: string;
}

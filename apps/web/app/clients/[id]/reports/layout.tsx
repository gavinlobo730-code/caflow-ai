import type { ReactNode } from "react";
import ReportsFrame from "@/components/reports/ReportsFrame";

/**
 * Every report a client has opens inside Reports, beside the list of its headings (POST-A-681, the owner's decision of
 * 11-12-2026, IST). A layout adds no route, so decision D10's redirect budget is untouched: the four report pages under
 * `reports/` keep their addresses and the reports drawn on the Reports page itself are `?report=` on it.
 */
export default function ReportsLayout({ children }: { children: ReactNode }) {
  return <ReportsFrame>{children}</ReportsFrame>;
}

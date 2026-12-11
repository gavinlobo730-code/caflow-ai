import MovedToClientWorkspace from "@/components/accounting/MovedToClientWorkspace";

/** Budget vs Actuals is a statement about one client's year, so it is in that client's workspace (POST-A-678, the owner's
 *  decision of 7-12-2026, IST), and as a report it opens in the client's Reports, under Analysis (the owner's decision of
 *  11-12-2026, IST). This address answers an old link or bookmark by saying where it went. */
export default function Page() {
  return <MovedToClientWorkspace feature="Budget vs Actuals" section="Reports" tab="Analysis, then Budget vs Actuals" />;
}

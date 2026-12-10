import MovedToClientWorkspace from "@/components/accounting/MovedToClientWorkspace";

/** Budget vs Actuals is a statement about one client's year, so it is a tab in that client's Accounting (POST-A-678, the
 *  owner's decision of 7-12-2026, IST). This address answers an old link or bookmark by saying where it went. */
export default function Page() {
  return <MovedToClientWorkspace feature="Budget vs Actuals" tab="Budget vs Actuals" />;
}

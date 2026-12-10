import MovedToClientWorkspace from "@/components/accounting/MovedToClientWorkspace";

/** The §43B(h) working is a figure in one client's tax computation, read from that client's purchase ledger, so it is a tab
 *  of the client's Purchases (POST-A-678, the owner's decision of 7-12-2026, IST). This address answers an old link or
 *  bookmark by saying where it went. Its screen-access entry stays, so it opens for the people it opened for. */
export default function Page() {
  return <MovedToClientWorkspace feature="MSME §43B(h)" section="Purchases" tab="MSME §43B(h)" />;
}

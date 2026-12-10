"use client";

import MovedToClientWorkspace from "@/components/accounting/MovedToClientWorkspace";

/** A trial balance is one client's opening position, so its importer is in that client's Accounting, under Opening
 *  Balances (POST-A-678, the owner's decision of 7-12-2026, IST). This address answers an old link or bookmark by saying
 *  where it went. Its screen-access entry stays, so it opens for the people it opened for. */
export default function Page() {
  return (
    <MovedToClientWorkspace feature="Trial Balance Import" tab="Opening Balances"
      note="Import a trial balance is a button there, and it posts that client's opening journal." />
  );
}

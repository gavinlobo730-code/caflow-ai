/**
 * "How this screen works", for the five statutory screens a practice is in most (POST-A-001).
 *
 * WHAT IS WRITTEN HERE IS HOW THE SCREEN WORKS AND NEVER WHAT THE LAW IS: no rate, limit, section or date, because a help text is the last thing anybody re-reads when a figure
 * changes. Every button or tab is named in “curly quotes”, and `scripts/the-help-names-what-is-on-the-screen.test.ts` fails a name the screen's own files do not hold.
 */
export interface ScreenHelp {
  id: string;
  name: string;
  /** The end of the address of the screen inside a client. */
  at: RegExp;
  about: string;
  steps: string[];
  /** What the screen does not do, which is what a person most often assumes it did. */
  not: string[];
  /** The files whose words the steps quote. */
  from: string[];
}

const IN_CLIENT = "^/clients/[^/]+";

export const SCREEN_HELP: readonly ScreenHelp[] = [
  {
    id: "gst", name: "GST", at: new RegExp(`${IN_CLIENT}/compliance/gst$`),
    about: "The client's GST returns, built from their own invoices, bills and notes.",
    steps: [
      "Open “GSTR-1” or “GSTR-3B” and press “+ New GSTR-1” or “+ New GSTR-3B”. “Compute from Books” reads the month and lists anything that would be wrong on the return. Correct it on the invoice or the bill, not here, and compute again.",
      "Before the GSTR-3B, open “GSTR-2B Recon” and upload the file from the portal. It shows the bills a supplier has not reported and what a supplier reported that is not in the books.",
      "“Validate” marks a return checked. “CA Approve” is for somebody who may approve GST returns.",
      "Take the figures or the file to the GST portal and file there. Then press “Mark as filed” and type the ARN and the day. That closes the month for the documents that return reports: they can no longer be changed.",
      "Something wrong in a month already filed goes under “Amendments”.",
      "A registration that files a return of another kind has it under “Registrations”: a composition dealer, an e-commerce operator, a tax deductor and an Input Service Distributor.",
    ],
    not: ["It sends nothing to the GST portal and pays nothing. The walk through the portal is a demonstration."],
    from: ["components/gst/GstWorkspace.tsx"],
  },
  {
    id: "tds", name: "TDS", at: new RegExp(`${IN_CLIENT}/compliance/tds$`),
    about: "The tax this client withheld from others: what was deducted, what was deposited, and the statement for each quarter.",
    steps: [
      "“Deductions” fills by itself from the bills and payments you save. A deduction made outside the books can be added here.",
      "The “Dashboard” shows the next deposit due. What to pay for a month is worked out on the firm's own TDS screen, in the main menu. Once it is paid, open “Challans”, press “+ New Challan” and type what the challan says.",
      "At the end of the quarter open “Returns”, press “+ New Return” and “Compute from Books”. Each thing the statement still needs is named, with where to put it right.",
      "“Prepare the file” makes the file for the government's own checking program. Check it there, then file.",
      "“26AS Recon” is the other way round: the tax others took from this client, against the books.",
    ],
    not: ["It pays no tax and files no statement.", "“Certificates” keeps a record of each certificate. The certificate itself is downloaded from TRACES."],
    from: ["components/tds/TdsWorkspace.tsx", "components/tds/StatementFilePanel.tsx"],
  },
  {
    id: "tax", name: "Tax computation", at: new RegExp(`${IN_CLIENT}/tax/computation$`),
    about: "The client's income tax for one year, worked out from what you type and what the books say.",
    steps: [
      "Choose the year at the top right, then fill in the income under each head. A box left empty is taken as nothing.",
      "“Run Computation” shows the tax without keeping it. Run it as often as you like.",
      "“Compute & Save Snapshot” keeps a version. A saved version is never changed: change a figure and save again, and both are in the history.",
      "“Mark reviewed” says a second look has been taken. A return tied to a saved version cannot leave draft until it is reviewed.",
      "The return itself is prepared under ITR Preparation, from the version you choose.",
    ],
    not: ["It files nothing with the Income Tax Department."],
    from: ["app/clients/[id]/tax/computation/page.tsx"],
  },
  {
    id: "payroll", name: "Payroll", at: new RegExp(`${IN_CLIENT}/payroll$`),
    about: "The month's pay for the client's staff, from attendance to the payslips, the entry in the books and the returns.",
    steps: [
      "“Setup” holds the client's registrations and rules, and is done once. “Inputs” holds the staff and what changed this month.",
      "Under “Register” press “Compute & Draft”. A draft pays nobody and withholds nothing: look at it, correct the inputs and press “Recompute”.",
      "“Finalise” closes the month's figures and posts the entry. Anything the run could not work out is named first, and you say why you go on.",
      "Under “Release” press “Record payment” once the bank has paid.",
      "“Outputs” has the payslips and the files for the provident fund and ESI portals. “File” keeps what you filed and paid.",
    ],
    not: ["It moves no money, and it uploads nothing to the provident fund or ESI portals."],
    from: ["components/payroll/PayrollWorkspace.tsx", "components/payroll/RunsTab.tsx", "components/payroll/ReleaseTab.tsx"],
  },
  {
    id: "year-end", name: "Year End", at: new RegExp(`${IN_CLIENT}/year-end$`),
    about: "The client's year, from the last entries to signed statements and a closed year.",
    steps: [
      "Press “New Engagement” for the year and open it. “Refresh from Ledger” reads the books again whenever they change.",
      "Work through the “Checklist”. An entry the year end needs is made under “Adjustments” and reaches the books only on “Post to Journal”.",
      "“Fin Statements” and “Notes” are built from the ledger. A figure is put right in the books, not on the statement.",
      "Under “Review” the work is approved. “Final Approve & Lock”, a Partner's unless they gave it to somebody else, closes the year for this client: nothing can be posted into it.",
      "“Exports” has the statements to sign and send.",
    ],
    not: ["It sends nothing to the Ministry of Corporate Affairs."],
    from: ["components/year-end/YearEndEngagements.tsx", "app/clients/[id]/year-end/[engagementId]/_workspace.tsx", "app/clients/[id]/year-end/[engagementId]/financial-statements/_page.tsx",
      "app/clients/[id]/year-end/[engagementId]/adjustments/_page.tsx", "app/clients/[id]/year-end/[engagementId]/review/_page.tsx"],
  },
];

/** The help for the screen at an address, or null where none is written: the panel then says nothing about the screen rather than something general. */
export function helpAt(pathname: string): ScreenHelp | null {
  const path = pathname.replace(/\/+$/, "") || "/";
  return SCREEN_HELP.find((h) => h.at.test(path)) ?? null;
}

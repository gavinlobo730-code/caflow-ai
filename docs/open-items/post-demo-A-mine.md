# After the demo — Mine (Claude can do these with no one's help; a line that waits on the owner is in the B file)

This file holds ONLY what Claude can do with no one's help. A line that waits on the owner for a document, a reading or a decision, or needs a live session, is in `post-demo-B-ours.md` under its last heading, still carrying its `POST-A` id; an item that needs the owner moves there, with its id, the day that becomes true.

IDs `POST-A-NNN` are stable: never renumber; add new items at the next free number; delete an item in the same commit that closes it (then `python3 scripts/open_items_counts.py`, and remove the ID from any list in `README.md` and `decisions-and-strategy.md`). Read `README.md` first for the conventions (priority, effort, UNSURE, id namespaces).

## Demo and onboarding


## Security, access and RLS


## Platform, operations, CI and deploy


## AI


## GST returns

## GST e-invoice and e-way bill

## Income tax and ITR

## TDS and TCS



## Payroll and its statutory returns


## Accounting, ledger and reporting

## Sales and purchase documents

## Inventory and fixed assets

## Banking

## Filing, integrations and registrations


## Marketing, commercial and legal

## Screens and ease of use


## Schema, data and migrations

## Dependencies


## Documentation hygiene


## Other


## Decided by the owner, ready to build (ids born `POST-B`, moved here on 30 November 2026)

These were lettered B, waiting for the owner's decision. The owner decided on 29 or 30 November 2026 to build them, and each needs nothing more from anyone, so they sit here. The id keeps the letter it was born with because ids are never renumbered. Each line says READY TO BUILD after its title.

- **POST-B-175** · `accounting-gl-reporting` · normal · days · decided — **Bring Tally's credit and debit notes in against the invoices and bills they are for.** READY TO BUILD, moved here 1-1-2027 (IST): the file arrived. DECIDED BY THE OWNER 29-11-2026: this year's Tally sales and purchases feed GSTR-1 and GSTR-3B as ordinary invoices and bills. BUILT (28-12-2026, migration 946): the invoices, the bills, and the receipts and payments set against them; a note is named and left out, and the CA records it by hand. THE OWNER MADE TWO NOTES WITH GST in Tally's sample company on 1-1-2027 (kept out of the repository, as its other exports are): a credit note of 315.00 against a sale of 1,575.00 and a debit note of 780.00 against a purchase of 1,560.00. READ FROM THE FILE, the same in both: the original invoice's number is `REFERENCE` and its date `REFERENCEDATE` on the voucher itself (`ORIGINVOICEDETAILS.LIST` stays empty); the reason is `GSTNATUREOFRETURN`, from one list for both kinds ("01-Sales Return" on a purchase return too); the other side's note number and date are `VATPARTYTRANSRETURNNUMBER` and `VATPARTYTRANSRETURNDATE`; what it is set against is the party line's `BILLALLOCATIONS.LIST` with `BILLTYPE` "Agst Ref" and the bill's NAME, which is not the invoice number (invoice 31 is bill 22); the lines, rates and tax ledgers are written as an invoice's are, with every sign the other way round. SO: find the document by the bill it is set against and check it against the number and the date typed, and name the note and leave it out where the two do not agree, because a note put against the wrong invoice is a wrong return. On a purchase a firm may type the supplier's own number there or Tally's, so both are tried. Tally's two older notes have no bill and no reason: one like them is left out in words. THEN: the note keeps the number it was issued under (ours are always our own series, and GSTR-1 Table 9B carries it), its tax by head and its round-off, and Tally's id; it goes in after the documents and before the money. — _Sources:_ roadmap gst-26: Import Tally sales and purchase vouchers with GST detail into books — _Refs:_ rm/gst-26, decision-8

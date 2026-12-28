# Demo script — what to say, what to show, what to steer round

> **DRAFTED, NOT REHEARSED.** Nobody has followed this script with a practising CA, no step has been timed,
> and no demo date exists (PRE-C-001). The rehearsal record in section 10 is empty, and this warning stays
> until that record holds a date. Everything the run of show opens exists on `main` today. Sections 6 and 7
> name the screens a demo is likely to reach that say a feature is planned, not built or not switched on, each
> next to its row in the register of such wording (`docs/open-items/coming-soon.md`). **That list is not
> exhaustive**: the register does not yet find every such sentence, and the public marketing site is outside
> this script. Treat any other screen, or anything a CA read on the public site, that says a feature is planned,
> not built, not available or not switched on as unrehearsed. The script describes the product as it stands and
> is edited when a screen it names changes.

> **Public repository.** No login, address, phone number or key belongs in this file. The owner's own
> accounts and the seeded firm's sign-in are held where the owner keeps them.

The script has one job above the others: when a CA asks whether this can run their practice, the answer is
the sentence in section 2, said the same way every time, and it is the same position the product itself
prints on every filing screen. `apps/api/tests/test_the_demo_script_gives_the_filing_answer_in_the_products_voice.py`
holds the sentence, the long form, the forbidden words, the ids this file cites and every screen it names.

## 1. Before you start

1. Wake the server. It sleeps when idle and a cold start can take close to a minute (PRE-C-005 has the
   command and the reasoning). Open the product and sign in at least two minutes before anyone arrives, load
   one data screen and keep that signed-in tab open. If a screen says «The server is waking up. The first
   screen of the day can take up to a minute.», say that this is exactly what it is, wait, and use Retry once
   it appears.
2. The firm. The owner decided on 7-12-2026 (IST) that the demo is the robot CA's manufacturing company in
   the demo account's firm, whose books the robot has kept through the API and which was walked
   on the live site that night; the seeded practice (Sharma & Associates, written by
   `apps/api/scripts/seed_demo_firm.py`) is no longer the demo, and the seeder stays for the tests. The run of
   show below was written for the seeded practice and is walked again on the company before the day (what the
   first walk found was tidied on 8-12-2026). Open **Verify Books**, the **GSTR-1** and **GSTR-3B** tabs and the
   client's overview, and stop if anything is empty or red. Stay on FY 2025-26, the year the books were first
   closed (section 6).
3. Sign-in. A Partner account with its authenticator code to hand: a second factor is required in
   production (the security status screen showed it on, 16 Nov 2026).
4. The AI. Press **Check now** for Groq and for Gemini on Settings, AI status, once before anyone arrives.
   Both answered on 16 Nov 2026; the press proves they still answer that morning, and the assistant and the
   invoice reader depend on it. If either fails, take the assistant and the invoice reader off the run.
   Then press Where is…? on the top bar and ask it one question. It asks the same provider as the assistant
   (Groq), and it has been driven in a browser against a stand-in server only, never against the real one:
   if the answer is not a screen that fits the question, do not offer it on the day.
5. Mail. Mail leaves from a verified sending address on a temporary demo domain: a staff invitation, an
   invoice and an engagement letter each reached an outside inbox on 15 and 16 Nov 2026. Send live only to an
   address you hold. The website's Book a demo form takes no requests until a business mailbox exists.
6. A GSTR-2B file. The 2B step needs the portal's GSTR-2B JSON for a client and month whose purchase bills
   are in the product. The seed does not write one and the repository holds none, and no open item holds
   that gap yet. Without one, show the **GSTR-2B Recon** tab as it opens and say what a file would do.
7. The employee portal. Before the day, give one seeded employee access under Payroll, People
   (**Payslip portal**, **Give access**), copy the activation link the dialog shows and open it once in a
   private window. The seed does not do this, because it is that employee's own sign-in. Nobody has yet
   walked either portal end to end (PRE-B-009).
8. Leave Pay Now alone in the client portal and on an invoice (section 6).

## 2. The one sentence

> PracticeSync prepares your returns and books; you file on the portal. Direct submission is planned and depends on registrations we do not yet hold.

Say it as written, whenever the question is some form of "does it file", "can I use this for my practice
tomorrow" or "are you a registered provider". It is the owner's wording (decision of 9 October 2026), it is
consistent with decision D17 (stay prepare-only) and it says the same thing as the banner on every filing
walk-through. Do not add a yes or a no to it. Do not soften "planned" and do not sharpen it. Do not describe
any registration as being in motion, whatever has been started since this was written: the sentence says what
is held and what is not, and that is all (section 8).

## 3. If pressed

The long form is the product's own filing position, the sentence its filing screens print. Read it out if a
CA wants the whole answer:

> PracticeSync prepares the return and you submit it on the authority's own portal. Direct submission from within PracticeSync is planned: it requires authorisation from GSTN, the Income Tax Department or NIC, which those bodies grant only to registered providers.

Then the detail, only for the question actually asked and one at a time:

- Which registrations. GST returns go through a GST Suvidha Provider (GSP), income tax returns through an
  e-Return Intermediary (ERI), and e-invoice and e-way bill through credentials from NIC. PracticeSync holds
  none of them today. `docs/compliance/07-getting-permission-to-file.md` is the plan; it says itself that
  it could not read the primary sources, so do not quote a cost or a timeline from it.
- Where no registration is the gate. TDS statements, the PF return file, ESI contributions and MCA forms have
  no filing interface for software to be granted, so for these "you file on the portal" stays true after the
  registrations above. The product offers no walk-through for them (the TDS, PF, ESI and MCA walk-throughs
  were retired on 17-12-2026, POST-A-476): it prepares them, says how each is filed, and the CA records each
  after filing on the portal. The TDS statement computed on a client's TDS tab carries a panel on how to
  furnish it, and each unfiled AOC-4, MGT-7 or MGT-7A has a "How to file" panel; the PF and ESI hand-off under
  Payroll, Outputs, does the same for those two. Each says which of its steps no text read confirms. Do not let
  the word "registrations" in the sentence be read as covering them.
- "Prepares ... books". The books are kept in PracticeSync, and the returns are computed from that ledger.
  "Prepares" is about the returns: nothing is sent to a government system. Nothing is ever emailed to a
  client's customers automatically either; a person presses Send (D27).
- What "planned" is not. It is not a date and not a promise of a timetable. If asked when, say that it
  depends on bodies that grant registrations on their own schedule, and that you will not guess.
- The two outputs software can finish. E-invoice and e-way bill are the only statutory outputs software can
  complete end to end, because the portal signs and no taxpayer signature is needed. PracticeSync prepares
  them and does not transmit them today.

## 4. The run of show — thirty minutes

The order follows what the marketing site's /demo page promises a CA. In this section, and in section 1, a
word in bold type is always a label on a screen and nothing else is set in bold; a test finds each label in
the product's source. Cut from the bottom if time is short: first the Schedule III page in row 4, then row 6.

| Min | The /demo page promises | Screen | Click | Say |
|---|---|---|---|---|
| 8 | «A client's GST month» | `/clients/<id>/compliance/gst` | **GSTR-1**, **Compute from Books**, **Validate**, **CA Approve**; then **GSTR-3B**, **Compute from Books**; then **GSTR-2B Recon** | The return is computed from the books, not typed in, and the findings panel names what is missing before anything is filed. A 2B file says which month and whose it is. The answer has four outcomes: matched, amount mismatch, supplier has not filed, and no bill in the books. The last two say whom to chase, the supplier or the document. |
| 6 | «A bank statement, so you can watch it become vouchers you review rather than type» | `/clients/<id>/bank` | **Entries**, **Import statement**, **Pass**; then **Reconcile** | A statement line becomes a receipt, a payment or a contra. The machine proposes the coding and a person passes it. Use the lines the seed left to pass; import a file only if none is left. |
| 6 | «A payroll run with PF, ESI and §192 TDS, and the employee portal your client's staff would use» | `/clients/<id>/payroll`, then `/portal/employee` | **Inputs**, **Register**, **Release**, **Outputs** | PF, ESI and the §192 withholding are worked out per employee. Open a month that ended before 21 November 2025 (section 6). Then the employee's own sign-in: payslips, the tax declaration and the §192 projection. |
| 4 | «A trial balance, and the Schedule III statements that come out the other end» | `/clients/<id>/accounting`, then `/accounting/schedule-iii` | **Trial Balance**, **Balance Sheet**, **Verify Books** | The trial balance foots, the balance sheet is the Schedule III presentation read from the same ledger, and Verify Books names anything that does not add up. |
| 3 | «What it does, what it does not» | `/clients/<id>/compliance/gst` | On the approved GSTR-1 row, **Walk through the portal (demo)**; then **Mark as filed** | Read the walk-through's banner aloud: «Demonstration — no return is being filed». It walks the portal's real sequence and transmits nothing. Say the sentence from section 2 here. Then show the **Mark as filed** dialog: you file on the portal, record the acknowledgement here, and the period locks. Cancel it unless this is the last thing you will do on that client, because recording the filing really locks the period. |
| 3 | «what moving across from Tally or ClearTax would actually involve» | `/migration`, then `/clients/<id>/accounting`, then `/accounting/trial-balance-import` | **New Import**; then **Opening Balances** | Customers, vendors, what each owed with their unpaid bills, and the stock come across from a Tally XML export, with a preview before anything is written. Other ledgers, their balances and journals are read and checked but not written: those balances go in as a trial balance. PracticeSync runs alongside Tally: keep Tally as long as you like, and nothing is exported back to it. |

## 5. Questions that will come

- "Does it file?" and "Can I use this for my practice tomorrow?" Section 2, word for word.
- "Where is our data?" The database is in Supabase's Mumbai region (the owner read the region in the
  Supabase dashboard on 16 November 2026; read it again before each pricing or security review). The server that does the computing runs in Singapore. The AI features send content
  to AI providers outside India: Groq for text and for PDFs with a text layer, Google Gemini for photographs
  and scanned pages. In a chat, anything shaped like a PAN or a GSTIN is replaced before the request leaves;
  names typed into a chat, and documents sent for reading, go as they are.
- "Is our clients' data used to train a model?" "Gemini, which reads scanned and photographed bills, is on
  Google's paid terms, which say Google does not use the documents or prompts to improve its products and
  keeps them only for a limited time to check for abuse. Groq, which answers questions and reads PDFs, has
  zero data retention switched on for our account. Both are outside India." (Read from the providers' own
  pages on 16 Nov 2026; docs/compliance/06, section 8.)
- "Will the portal take the GSTR-1 and GSTR-3B files?" "We have uploaded none, so I cannot say the portal takes them. In December
  2026 we ran the GST department's own two offline tools on them, and every month of four demo companies that had anything to
  declare came back with the same figures." (The run: `apps/api/tests/fixtures/gstn_tools/README.md`. The GSTR-1 tool checks
  almost nothing of a file it opens, so do not call this an acceptance.)
- "Can it connect to our bank?" "A statement comes in as an uploaded file, and the machine proposes the
  coding. There is no live bank feed."
- "Does it replace Tally?" "It runs alongside Tally on one ledger. Keep both as long as you like."
- "Can I decide what each of my staff sees?" "Yes. On the Team screen (`/team`) a Partner opens a person and
  ticks what they may open, laid out under the menu's own names, and the screen shows that person's menu
  before anything is saved. A role only sets where the ticks start. Somebody who opens a screen they were not
  given is told that it «is not part of your access» and can ask for it from that notice; the request goes to
  the Partners on Approvals (`/approvals`), and nobody decides their own. My practice is a Partner's alone
  and no tick opens it." Shown with stand-in data only so far: walk it once on the seeded firm, signed in as a
  second member of staff, before showing it.
- "Where do I find something?" "Where is…? on the top bar. Ask in your own words and it names the screen and
  opens it. It offers only the screens that person may open." See step 4 of section 1 before relying on it.
- "Can it raise our own fee bills, and bill our time?" "The practice's own billing is in My practice: a
  billing schedule prepares a draft bill in the firm's own books. Time recorded as billable is listed under
  Unbilled work on the Time screen (`/time`); a Partner presses Bill this time on a client's row, ticks the
  entries, names the practice's service and the rate of GST, and a draft invoice is made for a Partner to
  review and issue. Nothing is issued or sent by itself, and no rate of GST is assumed." The seeded firm's
  hours are not billable (it bills a fixed fee), so that list is empty on it: record one billable entry
  before the day if you mean to show this.
- "Our fee is quoted inclusive of GST." "On an invoice line, the calculator beside the rate takes a price that
  includes GST, and the taxable rate is worked back by the server, not by the screen."

## 6. Avoid or explain

The Decision column was decided on 6 December 2026 under the owner's standing rule that Claude decides an open
question; the owner may still overwrite any cell. Each row cites the open item that, once
done, lets the row go. The row that steered round anything dated FY 2026-27 went the same day: that year's
income-tax and TDS rates were read against the Finance Act 2026 and the Income-tax Act 2025 and are marked
verified. **avoid** means do not
open it and do not volunteer it; if a CA opens it, say the line. **explain** means open it if asked and say
the line. A row whose register row is marked unsafe (the screen's words overstate what it does) is always
avoid: a screen that overstates is steered round, not explained away.

| Decision | Screen or claim | The line to say if it comes up | Held by |
|---|---|---|---|
| avoid | The ECR file under Payroll, File | "The file is produced from the payslips and its columns follow EPFO's own manual. No file has been uploaded to the portal yet, so I will not call it ready to upload." | POST-C-128 |
| avoid | Importing a real AIS | "The importer's field names have not been checked against a real portal download." | POST-C-074 |
| avoid | Uploading a CA's own Form 26AS | "It reads tab or pipe separated text and refuses anything else in words naming the lines it skipped. It has not been run on a real file from the portal." | POST-C-080, POST-B-138 |
| explain | `/practice/profitability` on the seeded firm: pick Financial year 2025-26 (the seeded books' year) | "Revenue is the fee before GST on invoices that are issued; cost is the seeded member's cost per hour, a figure the demo data supplies and not a real rate, times the hours recorded. Realization is a dash because the demo's hours are not billable: this practice bills a fixed fee. Nothing here has been walked on the live deployment yet." | PRE-B-008 |
| explain | The IMS, DSC and MCA-signatory sentences in the filing walk-throughs | "They are worded as reported in the department's own notes and say to confirm on the portal. Treat them as a guide to the sequence, not as the rule." | POST-B-258 |
| explain | Payroll for a state other than Maharashtra, Karnataka or West Bengal | "Three states' professional-tax rates are built in. For any other state that charges it the run reports a gap instead of deducting, unless the practice has entered that state's rates. The seeded employees are in Mumbai, so it will not show unless you ask." | POST-C-134 |
| avoid | The s.89 relief worksheet for arrears before FY 2023-24 | "The relief compares years at their own rates, and the rate tables hold FY 2023-24 to FY 2026-27, so an earlier year is refused." | POST-C-136 |
| explain | "Nothing files, so it is not finished" | The sentence in section 2, and the banner on the walk-through. | COMING-010 |
| explain | The walk-throughs (Walk through the portal (demo)) for GSTR-1, GSTR-3B, GSTR-9 and the ITR, and what each says changes when filing is real | "Nothing is transmitted. At the end the screen says which registration would change it, and that the signature stays the taxpayer's." | COMING-010, COMING-011, COMING-012, COMING-013, COMING-015 |
| explain | Why there is no walk-through for a TDS statement, the PF return, the ESI payment or an MCA form | "No software can file those: there is no route for it. The product prepares them, shows you how each is filed from the texts it has read, you file on the portal and record it here." | POST-A-476 |
| avoid | Pay Now in the client portal, the payment link on an invoice and the Pay Now button in an emailed invoice | "Online payment is not switched on yet: it needs a payment gateway account that the owner holds. I will not click it." | COMING-001 |
| explain | Settings, Scheduled Reports | The screen says «Plan which report of which client is prepared, and when. You check it and send it.»: a schedule prepares its report early on its due day as a PDF and a spreadsheet, and nothing is mailed until someone opens it and presses Send on the prepared-reports list. While the practice's own mail is switched off, Send is not offered and the screen says so; the files can still be opened. | COMING-005 |
| explain | Work, Workflows | New workflow builds one from what really happens (a deadline coming up, a document uploaded, a new client and the rest of the list) or on chosen days, and its steps make a task, tell a colleague, ask the client for a document or write to them, wait, or check something first; a save that would not run as it reads is refused in words. A new firm has the six CA starters, paused, and Install the starter workflows adds any that are missing. They run on the same server as the screens, one after another; a queue of their own comes later. | POST-B-058 |
| explain | A client sending a file through the portal | "A client sends a PDF, a photo or an Excel file against what you asked for, up to 10 MB; it lands in their folder with you and you are told. It is checked for being what its name says; it is not scanned for viruses." | POST-B-030 |
| explain | Mail that does not leave: letters, invoices, statements, reminders, staff notices and sign-up links | "Mail needs a verified sending address that the owner has not set up yet, and the screens say when email is switched off." | COMING-005, COMING-006, POST-B-053 |
| explain | The assistant, the copilot and invoice reading when a key is not set | "Without its key the screen says the assistant is not configured and names the setting." | COMING-007, POST-B-081 |
| explain | Settings, Multi-currency, and books kept in a currency other than rupees | "Rupee books that deal in foreign currency are supported and the platform setting is off for this deployment. Keeping the books themselves in another currency is not built." | COMING-008, COMING-009 |
| explain | Edges a CA reaches only by looking: an LLP's Form 11 and Form 8, registrations that file other returns, the parts of Form 3CD clauses 35 and 40 the form does not define (the percentage of yield, the material-consumed ratio), a professional-tax challan | "Each of these refuses, or leaves the work to the CA, in words on the screen. None is on the run of show." | COMING-020, COMING-023, COMING-026 |
| explain | Settings, Email Templates | "Three of the four templates say they are not applied yet, because no mail uses the wording written there." | COMING-027 |
| explain | The Tally import | "It brings customers, vendors, what each owed, their unpaid bills and the stock across. Other ledgers and journals are read and checked, not written." | COMING-028 |

## 7. Switched off until the owner supplies something

Each of these is built and shown, and is held off by something only the owner can supply. Every row is a
`switch` row in the register; the register names the setting.

| What is off | What it means on the day | Held by |
|---|---|---|
| Mail: the business mailbox and the final domain | Mail leaves from a temporary demo domain; the website's demo form takes no requests until a business mailbox exists. | COMING-005, COMING-006, POST-B-053 |
| Online payment: a payment gateway account | Pay Now cannot take a payment. Do not click it. | COMING-001 |
| A fallback AI model | Both keys are set and answered on 16 Nov 2026; no fallback model is set, so if a provider retires its model the assistant stops until the setting changes. | COMING-007, POST-B-081 |
| The multi-currency platform setting | The settings screen shows it off and does not offer it. | COMING-008 |

Registrations are not a switch and are not in this table. A GSP, an ERI and NIC credentials are the owner's
to start, after the demo (D17), and until they are held the answer is the sentence in section 2.

## 8. Never say

The first nine lines are the product's own list of phrases that claim a regulatory standing PracticeSync does
not have (`apps/api/domain/filing_posture.py`, FORBIDDEN_REGISTRATION_CLAIMS), held once. A test fails the day
a phrase is added there and not here.

```
in progress
under way
underway
applied for
pending approval
awaiting approval
registered gsp
we are registered
coming soon
replaces Tally
files for you
accepted by GSTN
encrypted
trained on
```

Why the others are on the list:

- The first nine would claim a regulatory standing PracticeSync does not have (D17). Direct submission is
  planned, and that is the only word for it.
- "Replaces Tally": it runs alongside Tally on one ledger.
- "Files for you", and anything like "filed through PracticeSync": nothing is transmitted to a government
  portal.
- "Accepted by GSTN", and "the offline tool took it": no accepted-upload record exists.
- "Encrypted", and the words near it (secure, compliant, certified): nothing in the repository cites or
  checks the claim.
- "Trained on", and "not trained on": say what each provider's terms say, in their words (the answer in
  section 5); the privacy notice that will state it is not written yet (POST-B-259).

## 9. After the demo

- Write down, in the CA's words, every question this script did not answer.
- Write down every screen that failed. A server error ends with a reference code; keep it, and
  `docs/operations/finding-one-request.md` says what to do with it.
- Ask which states their payroll staff are in (the owner said on 30 November 2026 that the practising CA
  attending is in Maharashtra, which is modelled; POST-C-134 adds a state), how many CAs attended and whether
  any wants to try
  their own client's data (PRE-C-001).
- Write down which registrations they asked about and whether the sentence in section 2 was enough or was
  challenged.
- Overwrite the Decision column in section 6 with what the owner decides, and edit this file for anything that
  changed.
- Record the session in section 10 with its date, and remove the warning at the top of this file only when
  every row there holds a date.

## 10. Rehearsal record

| Pass | Result | Date | Notes |
|---|---|---|---|
| R1. A read-through with the console open (PRE-B-008) | not run | | |
| R2. A timed run on the demo company | not run | | |

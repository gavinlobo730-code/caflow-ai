# The filing access table: what would let software file each return, and what never will

Drafted on 16-12-2026 (IST) for POST-A-476, after the eight filing walk-throughs were checked one at a time
against primary sources (the walk-through check of 16-12-2026, recorded in `docs/open-items/checked-closed.md`
under POST-C-214, with every correction in POST-A-733). It replaces nothing: `08-government-api-access-the-verified-position.md`
(11-09-2026) stays the long paper; this is the one table the owner reads to decide what the product may promise.

**How to read the grades.** Every cell that matters says where it comes from:

- **READ** — a primary source read on or before 16-12-2026 and stored or cited in `sources/README.md`.
- **SEPT** — the September research in `08`, graded there `[S]` or `[P]`, **not re-read**. Under the owner's rule of
  15-12-2026 (nothing assumed) a SEPT cell is a question, not a fact; nothing is built or promised on it.

## The table

| Output | Class | What would let software transmit it | Who can obtain it | Cost and time as recorded | Signature, by law | What the product says today | Ledger |
|---|---|---|---|---|---|---|---|
| **e-invoice IRN** | Direct API | NIC production credentials for the IRP: client credentials go to GSPs, ERPs and ECOs, and a taxpayer of any turnover may connect through an ERP (READ: NIC's developer portal, 16-12-2026) | the product's company as an ERP, after sandbox testing through the taxpayer's accounting application (READ) | no fee named; about 4-5 days to verify the test report and whitelist at most four Indian static IPs (READ) | none: the IRP signs the IRN (SEPT) | records an IRN the CA obtained; prepare-only rails | POST-B-112, POST-C-174 |
| **e-way bill** | Direct API | NIC production credentials (SEPT) | as for the IRN (SEPT) | as for the IRN (SEPT) | none (SEPT) | prepare-only rails | POST-B-113, POST-C-174 |
| **GSTR-1, GSTR-3B, GSTR-9 (and 9C)** | Partner | a GST Suvidha Provider: the portal lists GSPs (READ: Help and Taxpayer Facilities, seen by the owner 16-12-2026); the route for a start-up is an ASP contract under a GSP; GSP empanelment closed with the 5th batch on 25-07-2024 and no 6th is announced (READ: gstn.org.in, 16-12-2026) | the product's company, by contract with a GSP (SEPT) | ASP per-call pricing from one undated source; weeks (SEPT) | the taxpayer's DSC or EVC on the portal (READ: GSTN's GSTR-1, 3B and 9 manuals); Rule 26 no longer requires a company to use DSC (READ: Notification 32/2021) | walk-through (simulation) behind a **Walk through the portal (demo)** button on the GSTR-1, GSTR-3B, GSTR-9 and GST workspace screens (renamed from File (demo) on 17-12-2026) | POST-B-247, POST-B-248, POST-C-173, POST-C-181, POST-C-169 |
| **ITR-1 to ITR-7** | Approval | ERI registration (READ: the e-filing portal's ERI page: PAN or TAN registered on the portal; Type 1 attaches an undertaking and a bank guarantee, Types 2 and 3 also an audit report; the Registrar approves) | a company incorporated in India with Rs 1 crore net worth, a firm of CAs, CSs or advocates, or a CA, CS, advocate or tax return preparer (READ: Notification 70/2009 amending the 2007 scheme) | the registration page names no fee (READ); the bank guarantee's amount and the time are not published | the taxpayer verifies (s.140; Rule 12(3): a company always by DSC, a firm, LLP or other ITR-5 filer audited under s.44AB by DSC, an audited individual or HUF by DSC or EVC) (READ); e-verify within 30 days or the return is furnished on the day it is verified (READ: Notification 05/2022) | walk-through (simulation) behind a **Walk through the portal (demo)** button on the client's tax filing screen (renamed 17-12-2026); no ITR JSON file is produced | POST-B-247, POST-C-168 |
| **ITR file itself (prerequisite)** | Approval | the Software Provider Id (SW########) every ITR JSON must carry (READ: the stored ITR schemas' CreationInfo) | the product's owner, by the self-service Third Party Software Utility Developer registration: PAN, product name, documents, the Department's approval, then an email with the id and a secret key (READ: the portal's manual) | no fee in the manual; days (SEPT) | n/a | the file is refused without the id | POST-C-179 |
| **TDS and TCS statements** (Forms 138, 140, 144, 143 from TY 2026-27; 24Q, 26Q, 27Q, 27EQ before) | No route confirmed | none known; one open lead that CPC-TDS publishes statement-filing APIs (SEPT) | n/a | n/a | electronic under DSC, or with Form 27A or electronic verification (Rule 31A(3), READ); prepared with the RPU, validated by the FVU, which generates Form 27A, and taken at a TIN-FC for a provisional receipt (READ: Protean's pages); upload on the e-filing portal under the TAN login, and the CSI check, NOT confirmed | no walk-through: retired with its button on 17-12-2026; the upload pack is still to be built; the statement file itself is deliberately not built | POST-C-171, POST-A-727 |
| **Form 141** (challan-cum-statement for property, rent by individuals, contractors and VDA, events from 01-04-2026) | No route confirmed | none known | n/a | n/a | filed by the deductor on the e-filing portal; the portal has a Form 141 user manual (READ: the Department's TDS Compliance FAQs; the manual itself not read) | not built | POST-A-727 |
| **Form 16 / 16A** (130 / 131 under the 2025 Act) | Never | none: certificates are generated by TRACES from the filed statement (SEPT) | n/a | n/a | n/a | the TDS certificate screen records a register row and says the certificate comes from TRACES | — |
| **MCA: AOC-4, MGT-7, MGT-7A, ADT-1** | No route confirmed | none known (SEPT) | n/a | n/a | the annual return is signed by a director and the company secretary, or a CS in practice, and certified by a CS in practice for listed and prescribed companies (s.92(1), (2), READ); the DSC class and who certifies AOC-4 NOT confirmed | no walk-through: retired with its buttons on 17-12-2026; the upload pack is still to be built | POST-C-209, POST-C-191, POST-C-170 |
| **EPFO ECR** | No route confirmed | none known; EPFO's circular, FAQs and manual describe only the establishment login on the unified portal (READ) | n/a | n/a | the employer approves the return on the portal, then pays by TRRN (READ: EPFO's FAQs) | no walk-through (retired 17-12-2026); the ECR text file is produced | POST-A-522 |
| **ESIC monthly contribution** | No route confirmed | none known (SEPT) | n/a | n/a | the employer's portal login (SEPT) | no walk-through (retired 17-12-2026); the contribution file is produced | POST-C-127, POST-C-149 |
| **Professional tax** | No route confirmed | none known, state by state (SEPT; the count of states that levy it is itself unconfirmed) | n/a | n/a | the employer, on each state's system (SEPT) | four states modelled, the rest named as gaps | — |

## What the table means

1. **Two outputs could be completed end to end by software**, the e-invoice IRN and the e-way bill, and only on facts
   graded SEPT (that the IRP signs, and that NIC grants production credentials to a software provider). Read NIC's
   own pages before anything is promised (POST-C-174).
2. **GST returns and ITRs can at most be transmitted by software**, after a commercial contract (GST) or a
   registration (ITR), and the taxpayer still signs or verifies on the portal. The product prepares; it never completes.
3. **Six outputs have no route anyone can buy today**: TDS and TCS statements, Form 141, MCA forms, the ECR, ESIC and
   professional tax. Form 16 and 16A never will have one. For these the honest promise is a prepared file and evidence,
   and the CA files on the portal.

## The owner's decisions (16-12-2026)

1. **Where a route exists** (the e-invoice IRN, the e-way bill, GST returns, ITRs), the product is to file like other
   software does once the route is obtained; until then the walk-through stays, its button renamed **"Walk through the
   portal (demo)"**.
2. **Where no route exists** (TDS and TCS statements, Form 141, MCA forms, the EPFO ECR, ESIC, professional tax), a
   simulation of filing has no point and is **not shown**: the TDS, PF ECR, ESI and MCA walk-throughs and their
   "File (demo)" buttons are retired. In their place the product **spoon-feeds** the CA: the return prepared to the last
   click (the upload file where the portal takes one, its figures checked against what the portal will check, the
   challan amount, the due date and any fee, the portal's own steps in order with where each figure goes), and a place
   to record the acknowledgement back so the period locks.
3. **CLAUDE.md's goal** now reads: not complete until real filing works wherever the government offers a route, and
   every other return prepared to the last click.
4. **No registration until the company is registered**, the software id included (POST-B-247, POST-C-179).

The build follows the credits reset (POST-A-476).

## What this table does not settle

Every SEPT cell. In order of what would change the most: NIC's e-invoice and e-way production terms (POST-C-174), the
ERI eligibility and fee (POST-C-168), the GSP/ASP position (POST-C-173, POST-B-248), and the CPC-TDS lead (POST-C-171).

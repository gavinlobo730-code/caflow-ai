# Registrations and outside services: what the product needs, and what each one takes

Drafted on 16-12-2026 (IST) at the owner's request, so that everything is ready to apply for once the company is
registered (the owner's decision of 16-12-2026: no registration before then) and can be shown to anyone who asks. It
lists every outside registration, approval, contract or service the product needs: the filing routes and the other
services (payments, mail, messaging, verification, signing, hosting). It decides nothing. Money is the owner's to decide
and each money item stays on `docs/open-items/money-later.md`; the filing position is `09-the-filing-access-table.md`;
the long playbook is `07-getting-permission-to-file.md`.

**The rule for every time and cost below.** A figure appears only where an official page or document states it and it
has been read. Otherwise the entry says **not published**, **quote needed** or **not read yet**, and never a guess. The
grades:

- **READ**: a primary source read on or before 16-12-2026, stored or cited in `sources/README.md`.
- **SEPT**: the September 2026 research (`07`, `08`), graded there `[S]` or `[P]`, not re-read. A question, not a fact.
- **NOT READ**: nothing has been read yet.

Each entry gives: what it unlocks; who issues it; whether the company must exist first; what it asks for; the steps;
the time; the cost; what continues after it is granted; where it stands today; the source; and the open-items lines.

---

## A. What has to exist first

### A1. The company itself

- **Unlocks:** every registration below that names an applicant entity: the income-tax software id, an ERI
  registration, a GSP or ASP contract, NIC production credentials, the payment gateway, a sending domain.
- **Issued by:** the Registrar of Companies (incorporation), then the Income Tax Department (the company's PAN and TAN)
  and GST (the company's own GSTIN, if it must register).
- **The Registrar's registration fee (READ, the Table of Fees under the Companies (Registration Offices and Fees)
  Rules 2014, I.A(I)):** none for a company with a nominal share capital of Rs 10 lakh or less, whether or not it is
  a One Person or small company. Above Rs 10 lakh, a small company or OPC pays Rs 2,000 plus Rs 200 for every Rs 10,000
  up to Rs 50 lakh, and any other company Rs 36,000 plus Rs 300, Rs 100 or Rs 75 for every Rs 10,000 in the bands up to
  Rs 50 lakh, Rs 1 crore and above, the additional fees capped at Rs 2.5 crore.
- **Steps (READ, MCA's SPICe+ instruction kits, Part A of 10-04-2023 and Part B of 13-02-2026):** (1) reserve the name
  on SPICe+ Part A (fee Rs 1,000; the name is held for 20 days from approval; it can be extended to 40 or 60 days for
  Rs 1,000 to Rs 3,000; payment within 7 days of the SRN); (2) file SPICe+ Part B, which in one go asks for the CIN,
  DINs for directors who have none, the company's PAN and TAN, GSTIN, ESIC and EPFO numbers, professional tax
  (Maharashtra, Karnataka, West Bengal), shops and establishments registration (Delhi, Mumbai) and a bank account;
  (3) file the linked e-MoA, e-AoA, INC-9 and AGILE-PRO-S as applicable; (4) every signatory affixes a DSC registered on
  the MCA portal; (5) upload within 15 days of the SRN and pay within 7 days of the upload, or the SRN is cancelled; a
  defect sent back must be resubmitted within 15 days; (6) the certificate of incorporation, PAN, TAN and CIN arrive
  by email and the stamp duty on the e-MoA and e-AoA is acknowledged.
- **The form's own fee (READ, Part B kit, Table 1):** none up to Rs 15 lakh of nominal capital, Rs 500 above; the kit
  says the system computes the fees from the authorised capital.
- **Stamp duty (READ, Part B kit, Annexure B):** by state, on the SPICe+ form, the MoA and the AoA; for example,
  Maharashtra Rs 100 on the form, Rs 200 on the MoA and Rs 1,000 on the AoA for every Rs 5 lakh of authorised capital
  (maximum Rs 50 lakh); Delhi Rs 10, Rs 200 and 0.15% of authorised capital (maximum Rs 25 lakh). A few cells print
  two figures and are not read as either. The full table is stored.
- **Not read:** the cost of the directors' DSCs (each Certifying Authority sets its own). The name is screened
  (POST-C-225: UniFirmX, pending the owner's father's agreement); the MCA name check and the trademark filing are the
  owner's.
- **Note for the ERI route (B3):** a company qualifies as an ERI only with a net worth of Rs 1 crore or more, a figure
  set by its capital and reserves, not by this fee.
- **Where it stands:** not started. **Source:** the owner's decisions of 16-12-2026. **Ledger:** POST-C-225, POST-B-053.

---

## B. Filing routes: where the government offers one

### B1. GST returns (GSTR-1, GSTR-3B, GSTR-9): software as an ASP under a GSP

- **Unlocks:** sending a client's GST returns and fetching their GST data through a GSP's APIs; the taxpayer still files
  with a DSC or an EVC on the portal (READ, the GSTR manuals).
- **Issued by:** a GSP, by commercial contract. GSTN itself empanels GSPs in batches; the 5th batch closed on 25-07-2024
  with thirteen selected and no 6th is announced, so becoming a GSP is not open (READ, gstn.org.in, 16-12-2026).
- **Company first:** yes.
- **Asks for:** whatever the chosen GSP's contract asks; not published by GSTN. Each client must turn on API access on
  the GST portal for a duration they choose and give the ASP an OTP consent (READ, GSTN's advisory of 29-09-2025).
- **Steps:** (1) shortlist GSPs from GSTN's empanelled list; (2) written quotes asking the API version matrix, whether
  GSTR-9 can be filed and not only fetched, GSTR-9C, and the bulk GSTR-2B path; (3) contract; (4) integrate on the GST
  sandbox; (5) each client's OTP consent.
- **Time:** not published. **Cost:** quote needed (GSTN's pages name no fee for an ASP; GSP pricing is not published).
- **After it is granted:** the GSP's contract terms; the client can see the ASP's active consent, revoke it at any time
  and see a log of every access (READ, advisory of 29-09-2025), so a revoked consent must fall back to the manual path.
- **For reference, if GSP empanelment ever reopens:** batch 5 asked Rs 50 lakh average turnover over the last three
  years (relaxed for an MSME), three years' audited accounts, a technical demonstration on the GST sandbox, backend
  infrastructure in India, capacity for one lakh transactions a month, a published privacy policy, IT Act security, an
  affidavit not to use GST data to sell financial products, and MPLS connectivity within 60 days (READ).
- **Where it stands:** not started. **Source:** `sources/gstn-partner/`, `sources/gstn-faqs/`.
  **Ledger:** POST-B-248, POST-C-173, POST-C-181, POST-C-169.

### B2. Income-tax returns, step 1: the Software Provider id (`SW########`)

- **Unlocks:** an ITR JSON file the portal accepts; every ITR schema carries the id (READ, the stored schemas).
- **Issued by:** the Income Tax Department, through the e-filing portal's Third Party Software Utility Developer
  registration (READ, the portal's manual).
- **Company first:** yes, under the owner's decision; the manual also admits an individual applicant.
- **Asks for:** a valid PAN; the organisation's PAN and the principal contact's PAN, identity and address proof; the
  software's name; the forms it is to be approved for; attested scanned documents in one ZIP (READ).
- **Steps:** register on the portal, upload, wait for the Department's approval, receive the id and a secret key by
  email (READ). **Time:** not published. **Cost:** the manual names no fee (READ).
- **After it is granted:** the id goes into every ITR file; nothing else is stated.
- **Where it stands:** not started. **Source:** `sources/income-tax/efiling-third-party-software-utility-developer-manual.txt`.
  **Ledger:** POST-C-179.

### B3. Income-tax returns, step 2: e-Return Intermediary (ERI), Type 2

- **Unlocks:** sending a client's ITR to the portal through the ERI APIs (add client, prefill, validate and submit,
  e-verify, acknowledgement); the taxpayer verifies (READ, the ERI API Specification v1.1).
- **Issued by:** the Income Tax Department's Registrar of ERIs, on the e-filing portal (READ).
- **Company first:** yes.
- **Who may apply (READ, the scheme of 2007 as amended by Notification 70/2009 with effect from 27-07-2007):** a public
  sector company, a company in which the public are substantially interested or a subsidiary of either; **a company
  incorporated in India, including a bank, with a net worth of Rs 1 crore or more**; a firm of chartered accountants,
  company secretaries or advocates; an individual chartered accountant, company secretary, advocate or tax return
  preparer; or a government DDO. So the product's company qualifies only with Rs 1 crore of net worth; otherwise a CA
  firm or a CA applies, and whoever applies holds the client consents (POST-B-251).
- **Asks for:** a PAN or TAN already registered on the portal; an undertaking, a bank guarantee and an audit report
  (READ, the registration page); at least a Class II DSC and security, archival and retrieval policies to the
  e-Return Administrator's satisfaction, and no conviction for misconduct or fraud (READ, the scheme). The bank
  guarantee's amount is NOT READ.
- **Steps:** register as an ERI on the portal; the Registrar approves, asks for defects to be cured, or rejects; then
  the API-gateway credentials (client id, secret, ERI user id and password) and the ERI's own DSC to sign payloads (READ).
- **Time:** not published. **Cost:** the scheme leaves the application fee to the e-Return Administrator and the
  registration page names none (READ); the bank guarantee's amount is not read.
- **After it is granted:** valid for two years, extendable by two; keep each return's data for one year after the
  assessment year and keep client information confidential (READ, the scheme); no static IP or UAT is stated for ERIs
  (READ, POST-C-092).
- **Where it stands:** not started. **Source:** `sources/income-tax/efiling-eri-registration-help.txt`,
  `efiling-eri-api-specification-v1.1.txt`, `cbdt-notification-210-2007-eri-scheme.txt`, `cbdt-notification-70-2009-eri-scheme-amendment.txt`. **Ledger:** POST-C-168, POST-C-177, POST-B-251.

### B4. e-invoice IRN: NIC's Invoice Registration Portal, directly, as an ERP

- **Unlocks:** generating the IRN from the software. A taxpayer of any turnover may reach the IRP through an ERP; only
  direct access by the taxpayer itself is limited by turnover (READ, NIC's access table).
- **Issued by:** NIC. Client credentials go to service providers, GSPs, ERPs and ECOs (READ).
- **Company first:** yes. The sandbox registration asks for the category, a PAN or GSTIN, and the mobile number and
  email registered on the GST portal, then an OTP (READ).
- **Asks for (production):** a test summary report in NIC's format, from tests run through the taxpayer's ERP or
  accounting application; at most four Indian public static IP addresses to whitelist; the project manager's and
  technical contact's details; TLS 1.2; Government of India IT security standards and the IT Act 2000, s.43A included;
  a pre-production system (READ).
- **Steps:** register on the sandbox; build and test every case; send the report to NIC's API support address; request
  production credentials on the einvoice1 portal with the IP addresses; each taxpayer then creates its own user name
  and password on the production portal and chooses the ERP (READ).
- **Time:** about 4-5 days for NIC to verify the report and whitelist the addresses (READ). **Cost:** NIC's pages name
  no fee (READ); the fixed Indian address (D6) is a cost.
- **After it is granted:** NIC may block or suspend for malicious traffic; MPLS links may later replace the internet;
  the page says the service provider is not supposed to store the taxpayer's request and response, a point to settle
  before the build because the product is the taxpayer's own books (READ).
- **Where it stands:** not started. **Source:** `sources/e-invoice/nic-api-onboarding-page.txt`,
  `nic-api-credentials-page.txt`, `nic-api-faqs-page.txt`. **Ledger:** POST-C-062, POST-C-180, POST-C-174, POST-B-112,
  POST-B-114, POST-B-062.

### B5. e-way bill: NIC's e-way bill system

- **Who may connect directly (READ, NIC's e-way bill developer portal):** a GSP, or a taxpayer or transporter that
  generates or updates around 10,000 transactions a month per GSTIN; the pages name no ERP category, unlike the IRP
  (B4). Others reach it through a GSP, choosing the GSP under 'For GSP' on the e-way bill portal.
- **Steps (READ):** be short-listed by GSTN; ask NIC's e-way bill API helpdesk by email for sandbox credentials; test;
  send the test summary report and complete IP whitelisting (at most 3 Indian static IPs); then create API logins under
  'For API' on the e-way bill portal.
- **For invoices:** the IRP's own API derives an e-way bill from an IRN (`sources/e-invoice/eway-bill-schema-to-api-mapping.txt`),
  so an ERP connected to the IRP (B4) may not need the e-way bill system's own access for those; that is a reading of the
  stored IRP documents to confirm before the build.
- **Time / cost:** not published.
- **Where it stands:** not started. **Source:** `sources/e-invoice/eway-bill-api-prerequisites-and-onboarding.txt`.
  **Ledger:** POST-B-113, POST-B-116.

---

## C. Returns with no route for software

There is nothing to apply for. The product prepares each return to the last click and the CA files on the portal
(the owner's decision of 16-12-2026; `09`).

| Return | Why there is no route | Ledger |
|---|---|---|
| TDS and TCS statements (Forms 138, 140, 144, 143; 24Q, 26Q, 27Q, 27EQ before) | none known; one open lead that CPC-TDS offers APIs (SEPT) | POST-C-171, POST-A-727 |
| Form 141 | filed by the deductor on the e-filing portal (READ) | POST-A-727 |
| Form 16 / 16A (130 / 131) | generated by TRACES from the filed statement (SEPT) | — |
| MCA forms | no programme to join (READ: the rules name no channel but the portal) | POST-A-734 |
| EPFO ECR | only the establishment's login on the unified portal (READ) | POST-A-522 |
| ESIC | the employer's portal login (SEPT) | POST-C-127 |
| Professional tax | each state's own system (SEPT) | — |

---

## D. Services the product itself uses

### D1. Payment gateway (firms paying their subscription; clients paying invoices online)

- **Unlocks:** online payment. The code has a Razorpay adapter that is not live, and the screen offers online payment
  only where a real gateway is set up.
- **Issued by:** the gateway company, after its own KYC of the merchant. **Company first:** yes.
- **Asks for / steps / time:** NOT READ.
- **Cost (READ, razorpay.com/pricing as served in India, saved by the owner on 16-12-2026; Razorpay's own published
  rates, not read as anyone else's):** a platform fee of 2% + GST on each successful domestic payment, by UPI, cards,
  netbanking, wallets, EMI or Pay Later; 2.15% + GST for a RuPay credit card on UPI; no setup fee and no annual
  maintenance charge; standard settlement T+2 working days, with same-day and instant settlement subject to eligibility
  and fees; a limited 0% offer for the first 90 days, on its terms; custom pricing above Rs 5 lakh a month. The page's
  answers on whether ordinary UPI and RuPay debit payments carry a fee are folded away and NOT READ, and no other
  gateway's rates are read. (Fetched from this container, the same address served the United States page instead.)
- **Where it stands:** a money decision; the product's adapter is Razorpay's. **Ledger:** POST-B-195.

### D2. Sending email (invitations, statements, reminders)

- **Unlocks:** mail sent in the product's name from its own domain. The code sends through Resend today.
- **Company first:** a sending domain needs the domain (D5).
- **Cost (READ, resend.com/pricing, 16-12-2026, in US dollars, monthly plans only):** Free, $0 a month: 3,000 emails a month,
  100 a day, 3 domains. Pro, $20 a month: 50,000 emails a month, $0.90 for each further 1,000, 10 domains, no daily
  limit. Scale, $90 a month: 100,000 emails a month. A dedicated IP is an add-on at $150 a month.
- **Where it stands:** in use; which plan is a money decision. **Ledger:** POST-B-053.

### D3. WhatsApp Business (chasing clients, document intake)

- **Unlocks:** messages and document intake over WhatsApp. **Issued by:** Meta, through a Business Solution Provider,
  after business verification (SEPT). **Company first:** yes.
- **Cost (READ, Meta's WhatsApp pricing page, 16-12-2026):** Meta charges per message, by category (marketing, utility,
  authentication, service), at published rates; each business number gets 1,000 free service messages a month, and
  messages in the free window after a user replies to an ad are free. A business sold to in India is billed in rupees
  from 01-01-2026, and from 01-01-2027 Meta stops delivering an eligible customer's non-rupee account; the Indian
  rupee rates are revised on 01-01-2027 with no change for messages to India. The rupee rate card (READ, Meta's 'INR
  list rates' file, labelled effective 01-01-2027 and saved by the owner on 16-12-2026) charges, per message to India,
  Rs 0.8631 for marketing, Rs 0.115 for utility, Rs 0.115 for authentication, Rs 0.115 for service (after the free
  1,000) and Rs 2.4971 for authentication-international, with volume tiers for utility and authentication; the file
  says nothing of GST, and a Business Solution Provider's own fee is NOT READ.
- **Time:** NOT READ. **Where it stands:** not started. **Ledger:** POST-C-183, POST-B-322, POST-C-026.

### D4. PAN verification and DigiLocker

- **PAN verification (Protean) (READ, Protean's Online PAN Verification page saved by the owner on 16-12-2026):** open
  only to listed entities (banks, NBFCs, insurers, mutual funds, depositories, GSTN, government agencies and the like,
  and a company or government deductor filing TDS/TCS returns with more than 500 deductees a quarter); a software
  provider is not one, so the product checks a PAN's form only. For an eligible entity: Rs 12,000 a year plus GST
  (Rs 14,160), 750 free verifications a day, per-PAN charges above. POST-C-189 is closed.
- **DigiLocker, as a Requester (READ, DigiLocker's Partner Organisation Onboarding SOP of 05-06-2024 and its Terms of
  Use for Requester of 02-06-2025, both linked from API Setu's DigiLocker page and fetched by Claude on 16-12-2026):**
  - **Who may apply:** an organisation registered in India (private and public companies, partnership and
    proprietorship firms, societies and trusts are listed) with demonstrable experience of online services to Indian
    citizens, a working website describing them, digital infrastructure in India, its own digital signature for API
    calls and an official-domain email (SOP 3, 5). One condition, "an authorization from the appropriate governmental
    regulatory bodies to issue and authenticate documents" (SOP 3(iv)), reads as an issuer's, and the SOP does not
    say whether it binds a Requester: open, asked in Email 6.
  - **Steps:** the authorised person registers on the partner portal through their own DigiLocker account; the
    entity is verified by the nodal officer's Aadhaar OTP, with its CIN, GSTIN, PAN and Udyam number checked; the use
    cases are submitted; a telephone call verifies the request; the business development manager and a committee
    approve, and the CEO gives final approval; the Terms of Use are signed; technical integration follows, with a demo
    flow and test data shown before going live (SOP 4 to 6). No temporary access for testing is given; an unverified
    account is deleted three months after approval and an inactive one disabled after three months (SOP 5).
  - **Cost:** "Currently, there are no platform charges applicable"; a future charge is announced in advance and is
    prospective (Terms 9). The terms require an **annual compliance audit by a CERT-In empanelled auditor** (Terms 15),
    and the SOP asks for an **STQC audit report** with the periodic usage reports, which are quarterly (SOP 4(vii),
    6(viii)). The auditors' fees are not read and are a money decision.
  - **Rules that shape the build:** a document is fetched only with the person's explicit, informed consent and a
    stated purpose; no document is stored, cached or reproduced outside the transaction except where a law requires
    it (Terms 4(d), 6(b)), and which law would let the product keep one is to be read when it is built; **data is
    not stored or sent outside India without authorization** (Terms 18), so the call cannot run through the API in
    Singapore and needs an Indian host (D6); a breach is reported to DigiLocker within 24 hours (Terms 4(e), 13);
    DigiLocker's branding is kept (Terms 3).
  - **Time:** NOT READ (neither document states one). **Where it stands:** waits on the company (the entity check
    reads its CIN, GSTIN, PAN and Udyam number); built only after eligibility is answered. **Ledger:** POST-C-188.

### D5. The domain and the brand

- **Unlocks:** the product's own web and mail addresses; HSTS beyond 30 days waits on it.
- **Cost:** a money decision; the name is screened (POST-C-225); the domain is not bought until the name is final.
- **Ledger:** POST-B-053, POST-C-225, POST-B-034.

### D6. An India-hosted fixed-IP hop for government calls

- **Unlocks:** calls from a fixed Indian address, which NIC's production access requires: at most four whitelisted Indian
  static IPs (READ, B4). Income-tax filing does not need one on any ERI document read (READ, POST-C-092).
  DigiLocker's Requester terms keep data in India (READ, D4), so a DigiLocker call needs an Indian host too.
- **Cost:** a money decision. **Ledger:** POST-B-062, POST-B-249.

### D7. Hosting and the platform's own accounts

- **The database (READ, supabase.com/pricing, 16-12-2026, US dollars):** Free, $0, with projects paused after a week of
  inactivity, 500 MB of database and 5 GB egress; Pro from $25 a month for the first project (additional from $10),
  100,000 monthly active users, 8 GB disk a project, 250 GB egress, 100 GB file storage, daily backups kept 7 days and
  $10 a month of compute credit, enough for one Micro instance; Team from $599 a month, with backups kept 14 days.
- **The API server (READ, render.com/pricing saved by the owner as a PDF on 16-12-2026, SHA-256 86a658ba1c8eab8d…, US dollars;
  the page refuses this container):** a workspace plan plus compute for each service, prorated to the second: Hobby $0,
  Pro $25 a month, Scale $499 a month, Enterprise custom, each "+ compute"; a Pro or Scale workspace with no services
  and no activity in a month is not charged for it. A web service's compute: Free ("limitations apply") $0 with 512 MB;
  under one CPU $7 a month with 512 MB; one CPU $25 a month with 2 GB; two CPUs $85 a month with 4 GB. On Hobby: 5 GB of
  bandwidth a month, then $0.15 a GB; 500 build minutes a month, then $5 per 1,000; logs kept 7 days; one seat; no
  dedicated IPs. The saved comparison shows the Hobby column only, so which plan offers dedicated IPs, and which regions
  are offered, are NOT READ; the page does not state the free plan's limits (the product's wake-up job exists because
  today's free instance sleeps).
- **Cloudflare:** a card for the gate in front of the platform administration site.
- **All three are money decisions on the owner's list.** **Ledger:** POST-B-058, POST-B-347, POST-C-220.

### D8. AI providers

- **Groq** (text) and **Gemini** (reading scans): the keys are the backend's alone; Gemini is on Google's paid terms
  since 16-11-2026. **Where it stands:** in use.

### D9. e-sign and digital signatures

- **Unlocks:** a client signing through a licensed e-sign provider. **Held** by the owner until real filing starts; the
  product never stores a DSC's private key. **Ledger:** POST-B-031, POST-B-257.

### D10. Account Aggregator (live bank feeds)

- **Closed:** no licence fits a CA firm keeping a client's books; statement upload stays the way in. Kept for the
  owner's research, last in the order. **Ledger:** POST-B-245, POST-B-228, POST-C-162, POST-C-163, POST-C-166.
- **Re-read on 16-12-2026 (READ):** RBI's Account Aggregator Directions of 28-11-2025, in full
  (`docs/compliance/sources/rbi-account-aggregator/`): a Financial Information User must be "an entity registered with
  and regulated by any financial sector regulator" (RBI, SEBI, IRDAI, PFRDA or the Department of Revenue), so the
  finding stands. The five purpose codes (101 to 105) are confirmed on ReBIT's and Sahamati's pages, none for keeping
  another's books. **Cost, for the record:** since 01-12-2026 a published fee per successful fetch per account, paid by
  the FIU (for a bank account, Rs 8.64 to Rs 9.60 for 13 months of data, about Rs 1 for one month, before GST), under
  Sahamati's Schedule of Fees; 16 AAs, 177 FIPs and 1,212 FIUs as of 30-10-2026. Sahamati became the RBI-recognised
  SRO on 05-06-2026.

---

## E. What to read next, in order

1. The ERI bank guarantee's amount and the undertaking's terms (B3), from the application itself or the Department.
2. The TRACES developer lead (C), which cannot be read from this container.

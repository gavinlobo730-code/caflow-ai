# ICAI publications read for the build (cited, not reproduced)

These are the Institute of Chartered Accountants of India's own publications, downloaded by Claude from ICAI's file server on
**14-12-2026 (IST)**. Each carries ICAI's copyright notice ("All rights reserved. No part of this publication may be reproduced ...
without prior permission"), and this repository is public, so **their text is not stored here**. What is kept is enough to fetch
the same file again and prove it is the same: the title, the edition, the address, the SHA-256 and size of the PDF, and the
paragraphs a build relies on, cited by number where the code uses them. Statutory texts are different: an Act, a rule or a
notification may be reproduced (Copyright Act 1957, s. 52(1)(q)) and those are stored in full in the other directories.

| Publication | Edition | Address | SHA-256 | Size | Pages |
|---|---|---|---|---|---|
| Compendium of Accounting Standards | as on 1 July 2019 (ICAI Accounting Standards Board) | https://resource.cdn.icai.org/56169asb45450.pdf | `3c2aeeeb5c129fbf26474b6e3ba93a6326b96141b590f1d46845ee9878c10788` | 7439893 bytes | 777 |
| Guidance Note on Tax Audit under Section 44AB of the Income-tax Act, 1961 | Revised 2023 | https://resource.cdn.icai.org/75812dtc61332.pdf | `b7ae746d6199a84aea5b66db2de956a3d5782f7acfbd310e96759d334a1c7426` | 6797070 bytes | 388 |

## What was read, and for which item

- **AS 11, The Effects of Changes in Foreign Exchange Rates (revised 2003)**, in the Compendium: initial recognition (paragraphs
  8 to 10), reporting at later balance sheet dates (11 and 12), recognition of exchange differences (13 to 16), classification of
  foreign operations (17 to 20) and non-integral foreign operations (24 to 32). For POST-A-617 (a bank line on a foreign-currency
  account at a rate, with the exchange difference) and POST-B-191 (translation of a foreign operation).
- **AS 21, Consolidated Financial Statements (revised 2016)**, in the Compendium: for POST-B-191 (consolidation).
- **AS 10, Property, Plant and Equipment (revised 2016)**, in the Compendium: for S32 (POST-A-113). It does not settle that
  question alone; Schedule II to the Companies Act is still needed, and only the owner can fetch it (India Code refuses this
  environment).
- **The Guidance Note on Tax Audit (Revised 2023), paragraph 72.2**, on clause 35: it says the information about "yield",
  "percentage of yield" and "shortages/excess" is also required to be given, and **gives no method for taking the percentage**.
  So S55 (POST-A-659) is not settled by the Guidance Note and stays for a practising CA. Paragraph 72.4 adds that "principal
  items" are normally those over 10% of the aggregate value of purchases, consumption or turnover.
- **The same Guidance Note, paragraphs 78.1 to 78.9**, on clause 40 (read 18-12-2026 from the same file, checksum matched): every
  ratio is "to be calculated in terms of value only" (78.2); material consumed includes "stores, spare parts and loose tools" (78.5);
  the value of finished goods produced is raw material consumption, stores and spare parts consumption, wages and other
  manufacturing expenses excluding depreciation, plus opening and less closing stock in process (78.6); ratio 5 need not be given by
  a trading concern, and a service provider gives only ratios 1 and 3 (78.1). The clause 40 sentence cites these (POST-A-659); the
  yield in clause 35 stays the CA's, the CA choosing on screen (no CA to ask, the owner, 14-12-2026).

## The notified text

For a company the Accounting Standards in force are the ones notified in the **Companies (Accounting Standards) Rules, 2021**
(G.S.R. 432(E) of 23-06-2021), a government text that may be stored; AS 1 and AS 2 from it are in `../accounting-standards/`. A
build that rests on AS 10, AS 11 or AS 21 for a company cites the Rules' text where it differs from the Compendium's; the Gazette
copy of the Rules has to be fetched again by the owner, since India Code refuses this environment.

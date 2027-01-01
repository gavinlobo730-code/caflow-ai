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
| Ind AS 32, Financial Instruments: Presentation (the Institute's educational leaflet) | as published | https://resource.cdn.icai.org/74520bos60448-indas32.pdf | `73ffb5c1a5a14eb4ef2a55b1c16e4897ced9ace74e9e420597b0b6deaab5bda5` | 1102615 bytes | 11 |
| Study material chapter on the presentation of financial statements (Ind AS 1 and Schedule III Division II) | as published | https://resource.cdn.icai.org/67242bos54140cp2u1.pdf | `8450879c7f4acff0acb1e531503a7dff7c2fb91e02d79e1ab2aeddc694957eca` | 859943 bytes | 71 |
| Guidance Note on Division I – Non Ind AS Schedule III to the Companies Act, 2013 | Revised January 2022 | https://resource.cdn.icai.org/68981clcgc55147-gnd1.pdf | `5286ad98addc9eb34b20cc6de6433d471541e5dc20c68cfa2819ddeeb70d9b1c` | 1818317 bytes | not counted |
| Peer Review Guidelines 2022 (Peer Review Board) | November 2022 | https://resource.cdn.icai.org/72010prb57960-peer-review-guidelines-2022.pdf | `37914da405a0ed408e8c12ac9c54789a6ca8d3424a3694bdaae273e01844a9a6` | 3560591 bytes | 112 |
| Study material, Advanced Accounting (Intermediate), chapter 10 unit 1: AS 21, Consolidated Financial Statements | as published, read 31-12-2026 | https://resource.cdn.icai.org/87719bos-aps2158-ch10u1.pdf | `54a4deaf2c946da62744494f0154131ceb3e04b98cbd890e3b4f129ee0ce73a6` | 2049837 bytes | 109 |
| Study material, Advanced Accounting (Intermediate), chapter 15: Accounting for branches including foreign branches | as published, read 31-12-2026 | https://resource.cdn.icai.org/87728bos-aps2158-ch15.pdf | `fc2447912f2ec40e3b5f09c371cb74b3858b464ec909fb38bfcbed45fb9489d0` | 2077355 bytes | 121 |
| Study material, Advanced Accounting (Intermediate), chapter 10 unit 2: AS 23, Accounting for Investments in Associates | as published, read 1-1-2027 | https://resource.cdn.icai.org/87720bos-aps2158-ch10u2.pdf | `274a7b1d2101f34a710d74842c31fbed05be427a3e73cfb97500b95a094013e1` | 1062615 bytes | 24 |
| Study material, Advanced Accounting (Intermediate), chapter 10 unit 3: AS 27, Financial Reporting of Interests in Joint Ventures | as published, read 1-1-2027 | https://resource.cdn.icai.org/87721bos-aps2158-ch10u3.pdf | `d2b720e9b2b77170ab03b5ce9550394f783d37f44442c5cc80224ec370a7c15b` | 1399672 bytes | 50 |

## What was read, and for which item

- **AS 11, The Effects of Changes in Foreign Exchange Rates (revised 2003)**, in the Compendium: initial recognition (paragraphs
  8 to 10), reporting at later balance sheet dates (11 and 12), recognition of exchange differences (13 to 16), classification of
  foreign operations (17 to 20) and non-integral foreign operations (24 to 32). For POST-A-617 (a bank line on a foreign-currency
  account at a rate, with the exchange difference) and POST-B-191 (translation of a foreign operation).
- **AS 21, Consolidated Financial Statements (revised 2016)**, in the Compendium: for POST-B-191 (consolidation).
  The same standard as notified (G.S.R. 432(E), 2021) is stored in `../accounting-standards/as-21-and-as-27-from-the-2021-rules.txt`, with the same paragraph numbers, and is what the code cites.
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
  a trading concern, and a service provider gives only ratios 1 and 3 (78.1). Read again on 23-12-2026 from the same file for POST-A-750:
  net profit is taken before tax (78.3), stock-in-trade is the closing stock of finished goods, without raw materials, stores or work in
  progress (78.4), and the working is to be stated (78.7). Fetched again on 25-12-2026 (checksum matched) for POST-A-732: the preceding year's figures come from that year's audit
  report "or the reinstated figures to make the ratios comparable with current year", and nothing is given where it was not audited (78.9). Clause 40 is computed on all of these (`domain/income_tax/form_3cd_clause_40`); the
  yield in clause 35 stays the CA's, the CA choosing on screen (no CA to ask, the owner, 14-12-2026).
- **The two Ind AS files** (read 23-12-2026 IST, for POST-B-342): the Institute's teaching material, which is a secondary source and not the
  standards. Nothing in the build rests on them: every line, order and caption is from Schedule III Division II itself, which is stored in
  full. They were read to see whether they settle an account the Schedule leaves open, and they do not, so such an account waits for the CA.
- **The Guidance Note on Division I of Schedule III** (read 15-12-2026 and 25-12-2026 IST, for POST-A-732): paragraph 8.6.1.2 (loans
  payable on demand are short-term borrowings), which the placing of a company credit card says it infers from; paragraphs 8.4.2 to
  8.4.4 on the trade payables ageing, which do not say on which row a medium enterprise sits, so the product reads the row with the
  balance sheet's own line (micro enterprises and small enterprises); and the ratio formulas in its annexure, where debt service is
  interest and lease payments plus principal repayments, which is why the debt service coverage ratio asks for the principal repaid.
- **The Peer Review Guidelines 2022** (read 25-12-2026 IST, for POST-A-732): paragraph 2(24) defines the UDIN as the 18-digit number
  generated through the UDIN Portal by the member for each document certified. It is the only text of the Institute's read for the
  UDIN; the split of the 18 characters into a year, a membership number and ten characters is not in it (POST-A-743 item (62)).

## The notified text

For a company the Accounting Standards in force are the ones notified in the **Companies (Accounting Standards) Rules, 2021**
(G.S.R. 432(E) of 23-06-2021), a government text that may be stored; AS 1 and AS 2 from it are in `../accounting-standards/`. A
build that rests on AS 10, AS 11 or AS 21 for a company cites the Rules' text where it differs from the Compendium's; the Gazette
copy of the Rules has to be fetched again by the owner, since India Code refuses this environment.
- **The study-material chapters on group accounts and branches**: the figures of seven worked illustrations of AS 21 and two of an integral foreign branch, which hold POST-B-191's engine
  (`apps/api/tests/test_a_group_is_added_up_as_the_institutes_examples_are.py`). Neither works a non-integral operation's translation reserve. Units 2 and 3 of chapter 10
  (AS 23 and AS 27) hold POST-A-982's in the same file: two illustrations and a case of an associate, and one of a joint venture. Neither works a consolidated cash flow statement.

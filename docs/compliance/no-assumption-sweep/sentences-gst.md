# GST: the rule sentences, checked one by one (POST-A-732)

Started 24-12-2026 (IST). The first pass of this sweep sampled eighteen of the sentences that state a rule to a person. This
file is the full pass for GST: every sentence a GST module can show a person, each read against a text stored under
`docs/compliance/sources/`, area by area.

## How it is made

- The candidates are every string a GST module can put on a screen, in an answer or in a refusal: the literals of
  `apps/api/domain/gst/`, the GST services and routers and the filing walk-throughs, and the GST screens of `apps/web`
  (docstrings and comments are not candidates; nobody is shown them). About 1,430 in all.
- A candidate that states no rule (a plain message such as "period month must be 01-12") is set aside and not counted.
- Each sentence that states a section, rule, notification, form or table, a figure, a rate, a date or a number of days is
  read against the stored text and put in exactly one column:
  - **right**: the stored text confirms every point in it;
  - **corrected**: the text contradicts it, or it said "not verified" of a point a stored text settles; the correction is
    listed below, with a test where a figure or a date the product works out was wrong;
  - **says it is unconfirmed**: the sentence itself tells the reader the point is not settled or is a reading, and no stored
    text settles it. The document that would is named.
- A count is of sentences as written in the code; a sentence built from parts counts once.

## The tally

| Area | Sentences that state a rule | Right | Corrected | Says it is unconfirmed |
|---|---|---|---|---|
| 1. Late fees, interest, due dates, the three-year bar, correction windows, composition, GSTR-4, GSTR-8, quarterly returns and the IFF | 100 | 88 | 4 | 8 |

The due dates the calendar works out were read with area 1 and are all right: GSTR-1 on the 11th and, for a quarterly
filer, the 13th (Notification 83/2020-Central Tax as amended); GSTR-3B on the 20th, and the 22nd or 24th by the State in
the Table to rule 61(1)(ii), whose two lists the engine's state codes match; PMT-06 on the 25th (rule 61(3)); the IFF by
the 13th (rule 59(2)); GSTR-9 on 31 December (rule 80(1)); CMP-08 on the 18th and GSTR-4 on 30 April, 30 June from
FY 2024-25 (rule 62(1) with Notification 12/2024-Central Tax); and the 30 November windows of sections 16(4), 34(2),
37(3) and 39(9).

## What was corrected

### Area 1

1. **A figure: the late fee on a GSTR-8 that was due before 1 October 2022.** The product priced a late statement of an
   e-commerce operator at Rs 200 a day (Rs 100 under each Act), capped at Rs 10,000, for every year from FY 2018-19.
   Section 47(1) named the statement under section 52 only from 1 October 2022: section 108(c) of the Finance Act 2022
   inserted "or section 52", and CBIC's consolidated Act dates it "w.e.f. 1st October, 2022 vide Notification No.
   18/2022 - CT". Before that day the sub-section charged a fee on the details under section 37 and the returns under
   sections 39 and 45 only. A statement due before that day is now refused in words and no fee is worked out; whether a
   fee runs from 1 October 2022 on a statement already late then is not settled by any stored text and is said so. Who it
   could have reached: an e-commerce operator's statement for October 2018 to August 2022 filed late. No screen asks
   this figure today (the function is reached only by its tests), so no client has been shown it.
   Test: `test_gstr8_due_before_section_47_named_section_52_is_charged_nothing`, with the Act's and the Finance Act's
   words held by `test_the_day_section_47_named_section_52_is_the_acts_own`.
2. **A date in a file: the period a quarterly GSTR-1 and GSTR-3B file carries.** A quarterly (QRMP) return's GSTN file
   carried the quarter's FIRST month in its period field, with a sentence saying this had not been checked against the
   offline tool. GSTN's Returns Offline Tool manual (stored) says: "You need to select the quarter ending month and include
   the invoices of the three months", and the portal's GSTR-3B manual: "you are required to file Form GSTR-3B for the last
   month of the quarter, example June, September". The first month is the period the Invoice Furnishing Facility for
   month 1 is filed under. The file now carries the quarter's LAST month; the return is still stored and locked under the
   first month, and the sentence says both. Who it could have reached: a quarterly filer whose CA uploaded the prepared
   file (no pilot firm uses the product yet). This settles POST-C-027.
   Tests: `test_the_gstr1_payload_covers_the_quarter_too`, `test_a_quarterly_return_carries_all_three_months`,
   `test_the_quarters_last_month_is_what_gstn_says_to_file_under`.
3. **A sentence that left a rule out: rule 59(3).** Every quarterly GSTR-1 said the Invoice Furnishing Facility is
   available, and did not say that "the details of outward supplies furnished using the IFF, for the first and second
   months of a quarter, shall not be furnished in FORM GSTR-1 for the said quarter" (rule 59(3)). The prepared quarterly
   return carries every document of the three months, because nothing records what was furnished through the facility. The
   sentence now says so and tells the CA to leave those documents out of what is uploaded. Recording what was furnished
   through the facility, so the quarterly return leaves it out by itself, is a build and is to be written into the ledger.
4. **Two sentences that named the old GSTR-8 years**: the source line under the GSTR-8 fee, and the refusal that lists
   which fees are held, now say "where it was due on or after 1 October 2022".

## What says it is unconfirmed, and the document that would settle it

### Area 1

| Sentence | What is not settled | What would settle it |
|---|---|---|
| The day interest starts on a rule 37 reversal made from 1 October 2022 (two figures are shown, neither is chosen) | Rule 37 as substituted states no day; the sentence quotes the old sub-rule (3) and cites a Delhi High Court judgment and a GST Council agenda that were read on 15-12-2026 and are not stored | Notification 19/2022-Central Tax (or rule 37 as it stood before), *Om Shankar Metal* (Delhi HC, 09-10-2026), the 47th meeting's agenda |
| Interest on a rule 37A credit not reversed, counted from 1 December | The proviso to rule 37A states no day; the sentence says so and calls the Council's record persuasive | The 48th GST Council meeting's agenda and minutes |
| The State half of the composition rate | Taken at the central rate of rule 7 | Each State's GST Rules |
| The State half of the tax an e-commerce operator collects (two sentences) | Taken at the central rate | Each State's notification under section 52(1) |
| Tax collected between two Union Territories without a legislature | Notification 13/2018-Union Territory Tax says one per cent and no 2024 change to it was found | CBIC's amendment history of 13/2018-Union Territory Tax |
| GSTR-4, the summary of outward supplies by rate (rows 7 to 12) | The offline tool's macros do not say what the rows mean | FORM GSTR-4 as notified |
| The IFF's "cumulative value" of fifty lakh rupees a month | Rule 59(2) does not define it; the invoice value is used and said to be a reading | No document found; a circular would |

Also noted and not a sentence on a screen: Notifications 15/2024-Central Tax, 01/2024-Integrated Tax and 01/2024-Union
Territory Tax are dated 10 July 2024 and come into force "from the date of its publication in official gazette"; the stored
copies do not print the Gazette date, and the product says "from 10 July 2024".

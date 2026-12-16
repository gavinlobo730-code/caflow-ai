# Bank data — the Account Aggregator

Confidence grades and the sourcing caveat: see `00-how-to-read-this.md`.
**No primary source was read directly.**

---

## 0. The finding that changes the existing plan — VERIFIED

`CLAUDE.md` → **"Bank data — the Account Aggregator is the only way in"** instructs, as step one of this work:

> **Register as an FIU** (Financial Information User). … Go via a TSP (Setu,
> Perfios, Finbox, Digio) rather than building FIU plumbing directly.

**VERIFIED 2026-09-04: that is not achievable as written.** The verification
deliberately searched for the opposite — for any route letting an unregulated
SaaS company become an FIU. Every such search returned the same answer.

### The definitional text

From the **RBI (Non-Banking Financial Companies – Account Aggregator)
Directions, 2025** `[P via summary]`:

> **"Financial Information User"** means an entity **registered with and
> regulated by any financial sector regulator**.

> **"Financial Sector Regulator"** … shall mean the Reserve Bank of India,
> Securities and Exchange Board of India, Insurance Regulatory and Development
> Authority of India, Pension Fund Regulatory and Development Authority **and
> Department of Revenue, Ministry of Finance**.

**There is no FIU licence to apply for and no unregulated-FIU tier.**
Eligibility is *derivative*: you are an FIU **because** you already hold a
registration from one of those five. A company holding none of them cannot be
one, and **a TSP cannot confer it** — a TSP is itself unregulated and merely
builds the FIU module *for* a regulated FIU.

The framework is designed this way on purpose: it **never allows raw financial
data to flow to an unregulated party**.

### The Department of Revenue does not open a door

The 2025 Directions add DoR to the regulator list, which looks like a way in for
tax-adjacent software. It is not. DoR is there because:

> Department of Revenue shall be the regulator of **GSTN for this specific
> purpose**, and GST Returns, viz. Form GSTR-1 and Form GSTR-3B, shall be the
> Financial Information.

**GSTN is named as an FIP, not an FIU**, and DoR's inclusion is scoped to that.

### A CA firm does not qualify either

ICAI regulates chartered accountants professionally and ethically, but **it is
not one of the financial sector regulators**. A CA firm is therefore not
FIU-eligible in its own capacity. `[S — this was inference in the first pass and
is now sourced.]`

### The three real options, unchanged but now firm

| Route | What it means | Risk |
|---|---|---|
| **Partner with a regulated FIU** | An NBFC / bank / SEBI-registered adviser is the FIU; PracticeSync builds the product layer on top | The scrutinised pattern below |
| **Acquire a registration** | Most plausibly **SEBI Investment Adviser**; an NBFC licence is heavier and carries the reciprocity duty | Regulatory perimeter creep for duties unrelated to the product |
| **Do not consume via AA** | Statement upload stays the only path | Zero exposure — and coverage (§3) says this is the base case anyway |

The partnership route is explicitly the documented one: *"a pure-play fintech
startup without an NBFC licence, lending licence or investment advisory
registration has two options: obtain a licence, or partner with a regulated
entity that acts as the FIU while you build the product on top."* `[S]`

⚠️ **But the shell-FIU pattern is watched.** The question regulators ask is
*whether the regulated entity is using the information for its own regulated
activity, or whether its FIU status is enabling another business to access the
ecosystem*. There are documented instances of **AAs being barred by FIPs** after
market-facing TSPs built non-compliant journeys. `[S]` That is a supply-side
kill switch outside your control.

⚠️ **Reciprocity.** RBI circular of **26 October 2023**: a regulated entity
joining as an **FI-U must necessarily join as an FIP** where it holds financial
information. `[S]` The NBFC route therefore inherits an obligation to *publish*
into the ecosystem.

> ⚠️ **#102 found that the first two routes may both fail for a reason that has
> nothing to do with eligibility — see §2.** A purpose code is derivative of the
> FIU's own regulatory permission, so a partner FIU's permitted purposes come
> from *its* licence, and bookkeeping is not within an NBFC-lender's or an
> investment adviser's. Buying a SEBI RIA registration buys **CT004, Wealth
> Management and/or Advisory** — advising on investments, not writing up a
> ledger. **Read §2 before pricing either route.**

### 0a. Gate 1 route decision (task #104) — ROUTE 3, provisionally, and no counsel is engaged yet

**#104's own precondition was "only after #102 and #103 come back positive".
Neither did.**

| gate | result |
|---|---|
| **#102** | Provisionally **NO** — no purpose appears to cover third-party bookkeeping, and because a purpose is derivative of the FIU's own regulatory permission, that defeats the **partner** route too (§2) |
| **#103** | The client book is entirely the population AA serves worst — zero individual clients, every account Current, one of two banks a co-operative (§3a) |

So the honest answer to "choose one of the three routes" is available **without
spending anything**, because of an asymmetry worth naming:

> **Routes 1 and 2 require counsel. Route 3 does not.**
>
> Deciding to partner, or to acquire a registration, is a decision to spend —
> and both are the routes gate 0 argues against. Deciding *not to consume via
> AA* needs no legal opinion, costs nothing, and is **fully reversible**: it
> forecloses nothing, because statement upload is already built and already the
> base case.

**Chosen: route 3 — do not consume via AA — provisionally, pending #130.**

#### The written basis

1. **Purpose forecloses routes 1 and 2, not just route 2.** This is the finding
   that changed the shape of the decision. Buying a registration was always
   understood to be expensive; what §2 establishes is that *partnering does not
   avoid the problem*, because a partner FIU's permitted purposes come from its
   own licence and bookkeeping is not within an NBFC-lender's or an investment
   adviser's. Route 1 was the cheap escape hatch and it is not one.
2. **The registration that looks closest is the wrong one.** SEBI RIA maps onto
   CT004 *Wealth Management and/or Advisory* — advising on investments. It does
   not map onto keeping books. Acquiring it would buy a purpose the product does
   not want, plus duties unrelated to it.
3. **Coverage does not rescue the business case either.** Even granting
   eligibility and purpose, §3a found the one well-served AA case absent from
   this book entirely.
4. **The downside of choosing route 3 wrongly is small and recoverable.** If
   #130 comes back positive, nothing has been spent and gate 1 reopens with the
   brief below already written. The downside of choosing routes 1 or 2 wrongly
   is a legal engagement, a registration or a partnership contract bought
   against a purpose that does not exist.

#### What would reverse this

**One thing only: #130 finding that a purpose exists or can be added.** Not a
vendor's assurance, not a TSP's pitch, and not a larger client book — coverage
is the second-order question and cannot revive a foreclosed purpose. If #130
comes back positive, re-open gate 1 and engage counsel with the brief below.

#### The counsel brief — written now, because writing it is free

If gate 1 does reopen, money should be spent **once**, on the right questions.
This is what to put to counsel; it is not itself legal advice and nothing here
substitutes for it.

**On eligibility**

1. Confirm that under the RBI (NBFC–AA) Directions 2025 there is **no FIU
   registration to apply for**, and that FIU status is derivative of an existing
   registration with RBI / SEBI / IRDAI / PFRDA / DoR.
2. **The Department of Revenue trap.** DoR appears in the definition because it
   regulates GSTN *for the specific purpose of GSTN being an FIP*. Confirm this
   opens no door for tax or accounting software, which is the natural
   misreading.
3. **The ICAI trap.** Confirm that ICAI is not a financial sector regulator for
   this purpose, so a CA firm is not FIU-eligible in its own capacity, and that
   being the client's accountant confers nothing.

**On purpose — the question that now decides everything**

4. **Can a partner FIU lawfully declare a purpose that serves ITS CLIENT's
   business rather than its own regulated activity?** This is the crux from §2.
   If the answer is no, route 1 is closed regardless of any commercial terms,
   and route 2 is closed unless the registration acquired itself permits
   bookkeeping — which none of the five regulators appears to license.
5. Whether purpose limitation is breached by using data obtained under one
   declared purpose to produce a by-product the client also receives (books, as
   against the advice the purpose names).

**On the partner route specifically**

6. **The shell-FIU pattern.** Regulators ask whether the regulated entity uses
   the information for its *own* regulated activity, or whether its FIU status
   is enabling another business into the ecosystem. Ask where the line is, and
   what evidence of the partner's own use is expected. Note the supply-side kill
   switch: **FIPs have barred AAs** over non-compliant downstream journeys — an
   outcome entirely outside our control.

**On the registration route specifically**

7. **Reciprocity.** RBI's circular of 26-10-2023 requires a regulated entity
   joining as an FI-U to *also* join as an FIP where it holds financial
   information. **Does that duty bind an FIU that holds none?** If it does, the
   NBFC route carries an obligation to publish into the ecosystem that has
   nothing to do with the product.
8. What ongoing supervisory obligations the acquired registration brings that
   are unrelated to bookkeeping, and their annual cost.

**On the decision not to proceed**

9. Confirm that **continuing with statement upload creates no exposure** — that
   parsing a statement the client supplies is outside the AA perimeter
   entirely, and that nothing in the framework obliges a firm consuming
   customer-supplied statements to join it. This is the cheapest question in the
   brief and the one that protects the status quo.

### What this means for tasks #102–#107 — REWRITTEN (task #123)

Those six tasks were written on the assumption that registering as an FIU via a
TSP is the path. **#104 in particular — "complete FIU registration/onboarding
via the chosen TSP" — described something that does not exist.**

They are now sequenced as **three gates, cheapest-and-most-fatal first**. The
reordering is the substance, not the relabelling: two questions below are free,
and either can end the project before a rupee is spent.

**Gate 0 — free, and either answer can stop everything**

| | |
|---|---|
| ~~#102~~ | ~~Is there a lawful PURPOSE for a CA keeping a client's books?~~ **ANSWERED — provisionally NO. §2.** |
| ~~#103~~ | ~~What percentage of THIS firm's clients could AA actually reach?~~ **MEASURED — §3a. No honest percentage at n=7, and the composition is the worst case anyway.** |

**#102 is upstream of FIU eligibility**, which is the non-obvious part. Eligibility
is solvable with money — buy a registration, or partner with someone who has one.
Purpose is not. The consent artefact carries a `Purpose`, the FIP validates every
fetch against it, and purpose limitation is **enforced**. If no purpose honestly
covers third-party bookkeeping, then a fully licensed FIU still could not pull
this data for this use, and every rupee spent on eligibility is wasted.

> **#102 is now answered, provisionally, and it is worse than "not found".** No
> published purpose or Fair Use Template describes third-party bookkeeping, and
> the reason is structural: a purpose is derivative of the FIU's own regulatory
> permission, and bookkeeping is not a regulated financial activity under any of
> the five regulators. **That defeats the partner route as well as the
> registration route** — see §2. What is NOT settled is whether a purpose could
> be *added*, which only Sahamati can answer, so #103–#107 stay open pending
> that question and a reading of the actual taxonomy.

**#103 settles the commercial case independently.** §3 shows a CA's client base is
precisely the population AA serves worst. If most clients are unreachable, the ROI
question is answered before the legal one.

> **#103 is now measured — §3a.** The book is too small for a percentage (7
> clients, 2 accounts) and one is not invented. But the composition needs no
> sample size: **zero individual clients**, every account a **Current** account,
> and one of the two banks is **Cosmos Bank** — the co-operative this repository
> already named as its example of an AA gap. The one well-served case (savings,
> individual, singly held) does not appear at all. **Both gates now point the
> same way.**

**Gate 1 — paid, only if Gate 0 clears**

| | |
|---|---|
| ~~#104~~ | ~~Legal opinion on eligibility, then choose one of the three routes~~ **DECIDED — route 3, provisionally, §0a. No counsel engaged: its precondition ("only after #102 and #103 come back positive") was not met, and route 3 is the one route that needs none.** |
| ~~#105~~ | ~~DPDP obligations, incl. `DataLife` as a clock separate from consent expiry~~ **SPLIT — see `06`, §5e.** Its AA half is moot under route 3 by the task's own scoping line, and `DataLife`'s collision with the eight-year Companies Act period is written down there rather than built. **Its headline half was live all along**: the product has held bank data since migration 006 through statement upload, and the retention position had **no bank category at all**. It now has one, and the bank-account delete names the statute and the date. |

**Gate 2 — build, only once a route is chosen**

| | |
|---|---|
| ~~#106~~ | ~~The consent flow — approval happens **at the AA**, callback-driven, annual re-consent~~ **SHAPE WRITTEN, NOTHING BUILT — §6.** Its finding is that the "CA requests → client acts" shape is NOT new to this app (`engagement_sign_public.py` has it), so the design is *follow that*, and the one row that does not transfer is the approval itself. Six refusals recorded, incl. never render the approval and never declare 102 |
| ~~#107~~ | ~~Contract and pilot, shaped by whichever route #104 chose~~ **CLOSED — §7.** Route 3 has no counterparty, so there is no contract and nothing to pilot. Answered, not abandoned: §7 carries the whole position in one table and the single condition that would reopen it |

**Stopping is a real outcome.** If #102 finds no honest purpose, or #103 finds the
coverage is not there, the answer is to close #104–#107 and keep statement upload.
Per §3 that is the base case anyway, not a fallback.

> **That is where this now stands.** Both gate-0 questions came back against, and
> #104 has chosen route 3 on that basis (§0a) — provisionally, spending nothing,
> reversing nothing. **#107 is now CLOSED rather than pending — §7**: route 3 has
> no counterparty, so there is no contract and nothing to pilot, and §7 collects
> the whole position into one table so nobody has to reconstruct it from eight
> cross-references. **#105 and #106 turned out not to be quite like that.** #106's build is not started either — but its SHAPE is now
> written (§6), because the one thing that would be expensive to get wrong later
> costs nothing to record now, and recording it also corrected a claim this
> repository was repeating about its own code. **#105 was different again.** Its
> AA-specific parts are moot, but its headline obligation — DPDP
> duties for holding a client's bank data — never depended on AA at all, and
> checking it found bank data missing from the retention position entirely. That
> half is done; see `06`, §5e. The single thing that would reopen gate 1 is
> **#130** finding that a purpose exists or can be added, and the counsel brief in
> §0a is written and waiting for that.
>
> **#130 has since answered its first half — §2b — and it does not reopen
> anything.** The taxonomy was recovered: five purpose codes, each naming the
> class of licensee it serves, none of them an agent keeping another person's
> books. So "a purpose exists" is settled NO, from the source's own words rather
> than from its silence. Only "can one be ADDED" is still open, it is a person's
> email, and the channel for asking runs through FIU membership we cannot hold.

## 1. The ecosystem

**16–18 licensed AAs** (Sahamati reports 17 operating plus 1 in-principle; another
summary says 16 — use the band). `[P/S]` Named: OneMoney (FinSec), Finvu
(Cookiejar), CAMSfinserv, NADL, Anumati (Perfios), SurakshAA (Protean), Setu AA
(Agya), Saafe, INK, Tally Edge, Yodlee Finsoft, CRIF Connect, Cygnet, Digio, PB
Financial, ScoreMe, OMS Fintech. `[S — vendor listicles, not RBI's register.
Verify before contracting.]`

**PhonePe exited** — announced February 2025, registration cancelled by RBI **26
August 2025**, citing inability to onboard as many FIPs as planned. `[S]`

⚠️ **"17 licensed" overstates the real choice set by roughly 2.5×.** One source
puts meaningful traction at about **seven**; the rest are small-scale, still in
sandbox, or have no live FIP integrations. `[S]`

**Sahamati** became the RBI-recognised **SRO for the ecosystem on 5 June 2026**
`[S — recent enough to re-verify]`. It is **not a licensing authority**. It runs
the **Central Registry** (the directory of live entities, endpoints and public
keys), a **UAT registry**, the **Certification Framework**, the optional
**SahamatiNet Router**, the **Community Code of Conduct** and the **Fair Use
Template Library**.

## 2. Consent — the architecture, not a checkbox

The flow `[P — read from Sahamati's own repository]`:

1. `FIU → POST /Consent` — data types, duration, purpose.
2. **AA → customer**: the AA renders the request in *its own* app. **The customer
   approves at the AA, never at the FIU.**
3. `/Consent/accept` — the AA mints a **consent artefact**.
4. AA notifies both FIU and FIP; the FIP validates against the artefact on every
   later request.
5. `/Consent/revoke` — **by the customer, at any time**; access terminates
   immediately.

**Data fetch is asynchronous and two-legged**: `FIU POST /FI/Request` → AA → FIP
→ session id → FIP `POST /FI/Notification` when ready → `AA POST /FI/fetch` →
`AA POST /FI/Notification` to FIU → `FIU POST /FI/fetch`. **Anything built here
is callback-driven, not request/response.** API surface is ReBIT **v2.x**; v1 is
on a published deprecation calendar. Each hop verifies a **detached JWS**.

### The artefact's fields

`consentStart`/`consentExpiry`; `consentMode` (VIEW/STORE/QUERY/STREAM);
**`fetchType`** (ONETIME or PERIODIC); `consentTypes`
(PROFILE/SUMMARY/TRANSACTIONS); `fiTypes`; `Frequency {unit, value}`;
**`DataLife {unit, value}`**; `DataFilter`; `Purpose {code, refUri, text,
Category}`. `[S]`

> **`DataLife` is a separate clock from `consentExpiry`.** Expiry stops new
> fetches; data life obliges **deletion of what you already hold**.

### Fair Use Templates cap the parameters

Sahamati's library sets **outer bounds** per use case, and the Code of Conduct
binds members. Recovered examples `[P/S]`: **Spend and Investment Analytics —
≤ 45 data pulls, consent validity ≤ 1 year**; short-term loans — validity ≤ tenure
+ 3 months; and **a consent artefact can never be irrevocable**.

Monthly bookkeeping sits comfortably inside ≤45 pulls / ≤1 year — but **it forces
annual re-consent per client**, which is a renewal workflow, not a one-off
onboarding step.

### ⚠️ Purpose codes — ANSWERED, provisionally, and the answer is no (task #102)

**The question:** is there a lawful purpose under which a CA firm can pull a
client's bank data to keep that client's books? Purpose limitation is enforced —
the FIP validates every fetch against the artefact's `Purpose` — so if no purpose
honestly covers this, **no route works and no amount of spend fixes it.**

**Provisional answer: NO — and the reason is structural, not a gap in a list.**

> **Updated by §2b (task #130): no longer provisional on this question.** The
> taxonomy has since been recovered, and every one of its five entries names the
> class of licensee it is for. The structural claim below was an inference; it is
> now what the source itself says. What stays open is only whether a purpose
> could be ADDED.

#### What was found

The Sahamati **Fair Use Template Library** publishes 20+ templates. Those whose
identity could be confirmed from page titles `[P/S]`:

| ID | Use case |
|---|---|
| CT001 | Loan Underwriting |
| CT003 | Account Monitoring |
| CT004 | Wealth Management and/or Advisory Services |
| CT006 | Income Verification |
| CT042 | Employee/Vendor Monitoring |
| CT045 | Employee/Vendor Verification (one-time) |

The B2B half of the library covers *enterprise risk, compliance, operational
monitoring and onboarding* — employment disclosures, vendor onboarding,
compliance reporting, counterparty assessments, government programme
participation. `[S]`

**Every one of them is a data user assessing SOMEBODY ELSE'S risk.** That is the
wrong shape for this. A CA writing up a client's ledger is not assessing the
client as a counterparty; the client is the firm's **principal**, not its
subject. No template, and no purpose code, was found that describes maintaining
another person's books.

#### The structural reason — and it defeats the partner route too

This is the part that goes beyond "none published". Purpose codes are **not free
labels an FIU picks**. Sahamati's guideline **PC001** maps FIU use cases to
purpose codes *by type of use case*, and the guidance on purpose code 102
("Customer spending patterns, budget or other reportings", category *Personal
Finance*) says FIUs using it must ensure their implementation is **within the
scope of their regulatory permissions**. `[S]`

So a purpose is derivative of the FIU's own registration, exactly as FIU status
itself is (§0). Which means:

> **Partnering with a regulated FIU does not rescue purpose-fit.** A partner
> FIU's permitted purposes flow from *its* licence. Pulling a client's bank data
> so a third-party CA can write up their books is not within an NBFC-lender's or
> an investment adviser's regulatory permission. Option 1 of the three in §0
> solves eligibility and still fails here.

It also sharpens the SEBI-RIA idea floated in §0 as "most plausible". An RIA maps
onto **CT004, Wealth Management and/or Advisory** — advising on investments. It
does not map onto bookkeeping. Acquiring that registration would buy a purpose
the product does not want.

**Bookkeeping is not a regulated financial activity under any of the five
regulators.** That is why no purpose covers it, and it is not the kind of gap a
Fair Use Template can close — a template sets *bounds* on an existing purpose,
it does not create regulatory permission.

#### A near-miss to not repeat

ICAI's Code of Ethics bars a CA from listing on **service-marketplace
aggregators**. `[S]` That is a different word wearing the same clothes — nothing
to do with **Account** Aggregators, and it is not evidence either way here. It
surfaces on the obvious searches, so it is recorded to stop somebody citing it.

#### ⚠️ The sourcing limit, which is worse than last time

**Not one primary source could be read.** Every `WebFetch` in this session was
refused by the network egress proxy — `api.rebit.org.in`,
`specifications.rebit.org.in`, `sahamati.org.in`, and, on a control attempt,
**`en.wikipedia.org` as well**. The block is not specific to Indian government or
regulator hosts; **fetching is unavailable, full stop.** Search snippets were the
only channel.

So the purpose-code fragments remain contradictory and **must still not be
written down as a table** — an earlier round had `103` = loan application and
`104` = collection monitoring against another source's `101` = "Loan" (a
*category*, not a purpose). This round adds `102` = "Customer spending patterns,
budget or other reportings", *Personal Finance*. Three fragments, no authority.
`[U]`

> **SUPERSEDED by §2b (task #130).** The fragments later resolved: repeated
> independent queries returned one consistent set of five entries, each naming
> the licensee class it serves, and each of the contradictions above is explained
> there rather than merely replaced. The table is now written down — still `[S]`,
> because the page has never been opened. **The refusal above was right for the
> evidence it had**, which is why it is left standing rather than edited away.

#### What is settled, and what is not

The task's stop condition is *"no honest purpose exists **and** none can be
added"*. Only the first half is established, and only provisionally:

- **Established `[S, triangulated]`** — no published purpose or template
  describes third-party bookkeeping, and the framework's design explains why.
- **NOT established** — whether one could be added. **§2a refines this:** it is
  two questions, not one. A **Fair Use Template** (bounds on a use case) is
  Sahamati's; the **purpose code** itself is ReBIT's, and a template cannot
  create a purpose that does not exist. A TSP can answer neither and is paid to
  say yes.

**So #103–#107 are NOT closed on this evidence.** Two things must happen first,
and both are somebody with a browser rather than more research from here:

1. ~~**Read the actual taxonomy**~~ — **DONE, §2b.** It did not need a browser in
   the end: search recovered all five entries with their licensee classes, and
   nothing in them covers this. The offer above stands — if a purpose does cover
   it, everything here is wrong and cheaply corrected — but the taxonomy's own
   text is now against it rather than merely silent.
2. **Ask Sahamati directly** — still open, and now **narrower**: the "is there
   one?" half is answered, so what is left is whether a purpose can be ADDED for
   an agent acting on the customer's own behalf, and who owns that decision. The
   enquiry in §2a is drafted to that.

**If the answer is none and none can be added, close #103–#107 and keep
statement upload.** That remains a legitimate outcome: §3 already argues upload
is the base case rather than a fallback, because a CA's client base is precisely
the population AA serves worst.

### 2a. Gate 0a follow-on (task #130) — the question needed splitting, and the channel has a catch

**Neither half of #130 could be done from here, and that is now confirmed rather
than assumed:** `sahamati.org.in` and `api.rebit.org.in` were re-tested on a
second day and both are still refused by the egress proxy. Sending an enquiry to
an RBI-recognised SRO in the firm's name is a person's action in any case.

> **PARTLY OVERTAKEN by §2b.** The fetch block is real and still in force on a
> third day — but the *reading* half turned out not to need a fetch. Search
> recovered the whole taxonomy. Only the *asking* half is still a person's job,
> and it is now a shorter ask.

But searching — which does work — moved the question forward in two ways worth
recording before anybody spends time on it.

#### 1. "Can a purpose be added?" is TWO questions with TWO different owners

§2 asked Sahamati whether a purpose could be added. That slightly conflates two
things, and the distinction decides who to write to:

| | what it is | who governs it |
|---|---|---|
| **Purpose code** | the entry in the ReBIT taxonomy — `Purpose {code, refUri, text, Category}` | **ReBIT**, published at `api.rebit.org.in/purpose/` |
| **Fair Use Template** | the outer BOUNDS on consent attributes for a use case (pull count, validity, data range) | **Sahamati's Fair Use Committee**, proposed via User Councils |

**A Fair Use Template does not create a purpose. It constrains one that already
exists.** So even a successful FUT proposal would not answer §2's question — it
would cap the parameters of a purpose that still has to exist first. The
taxonomy question goes to ReBIT; only the bounds question goes to Sahamati.

#### 2. There IS a documented proposal process — and the channel runs through FIUs

Sahamati's own FAQ describes it `[S]`: *"If your use case is not listed, please
contact Sahamati by selecting the purpose field as 'Fair Use'. The team will
share a form for you to fill out and guide you on the next steps to propose
limits before the appropriate participatory governance forum."*

Governance is: **FIU User Councils propose → Sahamati's Fair Use Committee
reviews and approves.** The library was *"developed through a collaborative
effort by active Financial Information Users... via various User Councils"*.
`[S]`

> ⚠️ **The catch.** The proposal channel is populated by **FIUs** — and §0
> establishes that PracticeSync cannot be one. So the mechanism for adding a
> template appears to run through the very membership category we are excluded
> from. That is not conclusive: "mainly FIUs" is not "only FIUs", and Sahamati
> may well answer a non-member's question. But it means **the realistic asker is
> a partner FIU**, which folds back into route 1 — and route 1 is what §2 says
> purpose already forecloses.

#### The enquiry, drafted — and NOT being sent (owner decision, 2026-09-06)

> It is kept verbatim below rather than deleted. The decision not to ask is
> recorded in §7 with its reasoning, and the whole point of keeping the draft is
> that reversing that decision costs one email rather than an afternoon.

Contacts found `[S]`: **info@sahamati.org.in** (general), services@sahamati.org.in
(technical onboarding), and a contact form at `sahamati.org.in/contact/`.

Written out so the human step is sending it, not drafting it. **It asks two
questions of two bodies, per the split above.**

> **Subject:** Purpose code availability for a chartered accountancy firm
> maintaining a client's books of account
>
> We are a practice-management platform used by chartered accountancy firms in
> India. We are assessing whether the Account Aggregator framework can lawfully
> serve one specific use case, and would rather establish that before pursuing
> any commercial or registration route.
>
> **The use case:** a CA firm, engaged by its client, obtains that client's bank
> transaction data with the client's consent, for the purpose of **maintaining
> the client's books of account** — bookkeeping and statutory compliance work
> the firm performs on the client's behalf. The CA firm is the client's agent,
> not a lender, adviser or counterparty assessing the client's risk.
>
> **What we have already established, so as not to ask you for it.** We have
> read the published purpose codes (101–105) and the Fair Use Template library.
> Each purpose code names the class of licensee it serves — SEBI RIAs and stock
> brokers, PFRDA Retirement Advisors, lenders, insurers, insurance brokers — and
> the B2B templates describe an enterprise verifying or monitoring a third party.
> Our reading is therefore that **no existing purpose describes an agent
> maintaining the customer's own books**, and that code 102 in particular, despite
> its name, is scoped to financial advisory by SEBI- and PFRDA-registered
> advisers. We would rather be corrected than proceed on that reading, but we are
> not asking you to confirm what is on your own site.
>
> **Our question is whether a purpose can be ADDED for this relation**, and who
> owns that decision. We understand the Fair Use Committee governs the BOUNDS on
> a use case via the User Councils, while the purpose code taxonomy itself is
> published by ReBIT — so a new template would not help us if what is missing is
> a purpose. If a new purpose code is required, we would be grateful to be
> pointed to the right body.
>
> **The relation is the part we think is genuinely new.** Every published purpose
> describes a regulated provider acting towards its customer. Ours is the
> customer's own **agent**, engaged by them, acting on their instructions, with no
> assessment of them at all. If the framework has no place for an agent, that is a
> clear answer and we will stop.
>
> **A related question on eligibility**, since it may make the above moot: we
> understand from the RBI (NBFC–AA) Directions 2025 that FIU status is
> derivative of a registration with a financial sector regulator, and that ICAI
> is not one. If the only realistic route is a regulated partner acting as the
> FIU, we would like to understand whether such a partner may declare a purpose
> that serves **its client's** business rather than its own regulated activity.
>
> We are not seeking onboarding at this stage — only to establish whether this
> use case has a lawful home in the framework at all.

#### What this changes, and what it does not

**It does not change #104's decision.** Route 3 stands: nothing here supplies a
purpose, and the one channel discovered runs through a membership we cannot
hold. If anything the catch above narrows the opening. **§2b narrows it further**
— the taxonomy, once read, is affirmatively against this rather than silent on
it.

**What it changes is the cost of asking.** The question is now split correctly,
addressed to the right bodies, and drafted. Sending it would cost one email —
and **the owner has decided not to send it** (§7). The draft stays so that
staying closed and reopening are both cheap.

### 2b. Gate 0a follow-on, round 2 (task #130) — the taxonomy, READ, and it settles the question

**§2 refused to tabulate the purpose codes, and that refusal was right at the
time: three rounds of search had produced three mutually contradictory
fragments.** This round the fragments RESOLVED — repeated independent queries
against Sahamati's own site returned the same five entries with the same wording,
each carrying the class of licensee it is for. That last part is what makes them
usable, and it is what was missing before.

**Still not `[P]`.** `api.rebit.org.in` and `sahamati.org.in` were re-tested a
third time, on a third day, and both are still refused by the egress proxy —
along with `en.wikipedia.org` on the control, so it remains a blanket block
rather than anything about these hosts. What follows is `[S]`, from search
snippets of the publisher's own pages, and the page itself has never been read.

> **Read on 16-12-2026: the codes are now `[P]`, with one correction.** ReBIT's
> purpose page (`api.rebit.org.in/purpose`) and Sahamati's purpose-codes page were
> opened. Both list the same five codes and no sixth: 101 Wealth management service
> and 102 Customer spending patterns, budget or other reportings (category 01,
> Personal Finance), 103 Aggregated statement (02, Financial Reporting), 104 Explicit
> consent for monitoring of the accounts and 105 Explicit one-time consent for the
> accounts (03, Account Query and Monitoring). **Neither page names a licensee
> class**: the "who it is for" column below came from search snippets and is on
> neither page, so that column stays `[S]`. The conclusion does not rest on it: no
> description covers keeping another person's books, and the Directions define a
> Financial Information User as "an entity registered with and regulated by any
> financial sector regulator" (paragraph 8(12), read in full on the same day,
> `docs/compliance/sources/rbi-account-aggregator/`), the regulators being RBI,
> SEBI, IRDAI, PFRDA and the Department of Revenue (paragraph 8(10)).

#### The taxonomy

| code | name | who it is for | what it is for |
|---|---|---|---|
| **101** | Wealth Management | SEBI RIAs, stock brokers | facilitating investment transactions, one-time or recurring |
| **102** | Customer spending patterns, budget or other reportings | SEBI RIAs, PFRDA Retirement Advisors | financial advisory, typically recurring |
| **103** | Aggregated Statement | lenders, insurers, insurance brokers | underwriting and/or income verification, typically one-time |
| **104** | Explicit consent for monitoring of the accounts | lenders | continuous monitoring to assess repayment health |
| **105** | Explicit one-time consent for accounts | stock brokers | verifying an account exists and is active, at onboarding or profile change |

Five is what five separate queries returned, consistently and with nothing else;
whether the published page holds a sixth could not be confirmed, because it
cannot be opened. `refUri` takes the form
`https://api.rebit.org.in/aa/purpose/102.xml`. `[S]`

The two earlier contradictory fragments are explained rather than merely
displaced. *"103 = loan application"* and *"104 = collection monitoring"* were
loose paraphrases of the right rows. *"101 = Loan"* was the category-versus-
purpose confusion §2 suspected: 101 is Wealth Management, and "Loan" was never a
purpose at all.

#### What the taxonomy says that no amount of inference could

§2 argued that a purpose is **derivative of the FIU's own regulatory
permission**, and reached it by inference from one guidance note. **The taxonomy
states it in its own text: every single entry names the licensee class it is
for.** SEBI RIAs. Stock brokers. PFRDA Retirement Advisors. Lenders. Insurers.
Insurance brokers.

There is no entry for an agent maintaining the customer's own records, because
every entry describes **a regulated provider acting in its own regulated
capacity towards a customer**. A CA writing up a client's ledger is the opposite
relation: the client is the firm's **principal**, and the firm holds no financial
sector registration at all.

**So #102's answer is no longer provisional on the taxonomy question.** No
purpose code covers third-party bookkeeping. The structural reason is confirmed
from the source rather than inferred.

#### ⚠️ The near-miss is code 102, and its NAME is the trap

Read as a label alone, *"Customer spending patterns, budget or other
reportings"* sounds like it could cover bookkeeping — spending patterns and
reporting are, on the face of it, what a CA produces. **Its description rules it
out**: it is for *financial advisory use cases*, by *SEBI RIAs and PFRDA
Retirement Advisors*.

This is the near-miss §2 warned about in the abstract, now identified by number.
Anybody who reaches for a purpose code by scanning names will land on 102.

**And Sahamati's own guidance points that way.** Its purpose-codes page says
that where a new use case is discovered, *"the most appropriate purpose code is
expected to be used, based on judgement and aligned with the descriptions
above"*. `[S]` For a use case that genuinely has no home, "pick the nearest by
judgement" is an instruction to mislabel — and the label is not cosmetic: the FIP
validates **every fetch** against the artefact's `Purpose`, and a consent
obtained under a purpose that does not describe the actual use is a consent
defect, not a paperwork one.

> **Recorded as a rule, not an observation: if this is ever revisited, do not
> declare 102.** Not as a placeholder, not for a pilot, not "until a better one
> exists".

#### The B2B templates confirm the shape finding, by name

§2 said every B2B Fair Use Template is *"a data user assessing somebody else's
risk"*, from page titles. The process-based B2B set is now named `[S]`: **CT040**
Cross Validation, **CT042** Employee / Vendor Monitoring, **CT043** Employee
Compliance Reporting, **CT045** One-time Employee / Vendor verification, **CT047**
Government Scheme Beneficiary monitoring.

Every one is an enterprise checking a **third party** — an employee, a vendor, a
beneficiary. The one consumer-side template that surfaced, **CT008 Personal
Finance Management**, is first-party: an individual managing their own money.
Neither shape is an agent keeping another person's books. The finding holds under
its own names.

#### GSTN does not open a side door either

GST is an FI type (`GSTR1_3B`, GSTN as FIP), which looks promising for a CA
product. Sahamati's own framing of why GSTN joined is **cash-flow-based lending
to MSMEs** — *"help the MSMEs move from collateral based lending to information
based lending"*. `[S]` Even the one FI type a CA would most want is provisioned
for a lender assessing the taxpayer, not for the taxpayer's own accountant.

#### What this changes

**Half of #130 is now done, and it did not need a browser after all.** The
taxonomy has been read well enough to answer the question it was asked to answer.

| | |
|---|---|
| **Does a purpose exist?** | **Settled: no.** `[S]`, from the taxonomy's own text, no longer an inference from absence |
| **Can one be added?** | **Still open.** Two owners (§2a): ReBIT for the code, Sahamati's Fair Use Committee for the bounds — and the proposal channel runs through FIUs, which §0 establishes we cannot be |

**#104's route 3 stands and is stronger.** §0a named the one thing that would
reopen gate 1 — #130 finding a purpose exists or can be added. It does not exist,
and the reason it does not is now confirmed rather than inferred. Only the
"can it be added" half remains, and it faces the membership catch in §2a.

**The enquiry in §2a gets shorter, not longer.** Its Question 1 — "is there an
existing code that covers this?" — is answered, and asking an SRO a question the
answer to which is on its own website spends the ask badly. What is left is the
one thing only they can answer.

### FI types — and GST is one

**23 FI types** across banking, insurance, pension, investments and tax `[P/S]`.
Confirmed: `DEPOSIT`, `TERM_DEPOSIT`, `RECURRING_DEPOSIT`, `EQUITIES`,
`MUTUAL_FUNDS`, `INSURANCE_POLICIES`, `NPS`, **`GSTR1_3B`**. `[U for the full
enumeration.]`

**GST is an FI type.** Schema `gstr1_3b_v1.1.0.xsd`, GSTN as the FIP regulated
for this purpose by the **Department of Revenue**, carrying Profile,
BusinessDetails and returns data, with the **fetch window capped at 18 months**.
`[P/S]`

> Scope discipline: that is **filed-return data**, not the invoice-level 2A/2B
> data the product reconciles. And **no ITR / income-tax FI type exists** — no
> proposal to make e-Return Intermediaries FIUs was found. `[U]`

## 3. Coverage — which independently confirms CLAUDE.md

**Live and reliable:** all major public and private sector banks. `[S]`

**Patchy or absent:**

> "Cooperative banks, Regional Rural Banks, small finance banks largely not
> AA-enabled." `[S]`

**And patchy *within* live banks, by account type** — the subtler trap `[S]`:

| Account type | Coverage |
|---|---|
| Savings, individual, singly held | all ~72 banks |
| Current account, sole proprietor | ~65 of 72 |
| Fixed and recurring deposits | **only ~40% of banks** |
| Jointly held and non-individual | significantly worse |

Sahamati publishes the per-bank per-account-type matrix and the FIP↔AA matrix.
No AA covers all ~176–179 FIPs; live counts run **Anumati 80+, CAMS 70+,
OneMoney 65+, Finvu 60+, NADL 60+** — which is why FIUs contract with several.

> **A CA's client base is precisely the population AA serves worst**: partnership
> firms, private limited companies, HUFs, and current accounts at co-operative
> and regional banks. CLAUDE.md names Cosmos Bank as the example and it holds up.
>
> **Statement upload staying at parity for years is not a hedge. It is the base
> case.**

### 3a. Measured against the real client book (task #103) — the deliverable was a percentage, and there isn't an honest one

**Measured on production, 2026-09-05.** The whole book:

| | |
|---|---|
| firms | 2 |
| live clients | **7** |
| bank accounts | **2** |
| uploaded statements | 1 |
| bank transactions | 13 |

#### No percentage from this is honest

The task asked for *"a number — what percentage of this firm's clients could
actually be served"*. **At n = 7 clients and n = 2 accounts there is no such
number**, and computing one would be fabricated precision: a single account
either way moves "coverage" by fifty points. The composition below is a real
finding; a ratio drawn from it would not be.

#### But the composition answers the question anyway, and it does not depend on n

| entity type | clients |
|---|---|
| Private Limited | 4 |
| Proprietorship | 1 |
| LLP | 1 |
| Partnership | 1 |
| **Individual** | **0** |

| account | bank | AA status |
|---|---|---|
| Current | HDFC Bank | major private bank — live `[S]` |
| Current | **Cosmos Bank** | **co-operative — the example CLAUDE.md already names as a gap** |

Read that against the coverage table above:

> **The one well-served AA case — savings, individual, singly held, all ~72
> banks — does not appear in this book even once.**

Every client is a non-individual entity or a proprietorship. Every account is a
**Current** account, not savings. And one of the two banks present is a
co-operative that this repository had already picked, before any data was
looked at, as its example of an AA blind spot.

That is §3's argument confirmed from the firm's own data rather than from
national statistics — and it is the part that does not get better with a larger
sample, because it is about *what kind of clients a CA has*, not how many.

#### The re-runnable measurement

When the book is real, run this and the percentage becomes meaningful. It is the
half we own; the other half — which of these banks and account types each AA
actually reaches — still needs Sahamati's matrices, which could not be fetched
(§2's sourcing note).

```sql
SELECT entity_type, count(*) FROM public.clients
 WHERE deleted_at IS NULL GROUP BY 1 ORDER BY 2 DESC;

SELECT account_type, bank_name, count(*) FROM public.bank_accounts
 GROUP BY 1, 2 ORDER BY 3 DESC;
```

Cross the second against Sahamati's per-bank per-account-type matrix. **Count
non-individual and Current rows as unserved until proven otherwise** — that is
the direction the evidence points, and assuming the reverse is how a coverage
claim becomes a purchase.

#### The AA count is still unverified

The recorded figures — no AA covering all ~176–179 FIPs, live counts around
Anumati 80+, CAMS 70+, OneMoney 65+, Finvu 60+, NADL 60+, hence multiple AA
contracts and a cost multiplier the single-vendor pitch hides — **could not be
checked this session**: `sahamati.org.in` is blocked along with every other host.
Still `[S]`, still to confirm under #130's browser step.

#### What this settles

Gate 0b was meant to answer the commercial question independently of the legal
one. It does, and in the same direction:

- **Legal (#102):** no purpose appears to cover third-party bookkeeping, and
  that defeats the partner route too.
- **Commercial (#103):** the client base is entirely the population AA serves
  worst — zero individuals, all Current accounts, a co-operative bank in a
  two-account sample.

**Both gates point at stopping.** Neither is yet conclusive on its own — #102
awaits Sahamati, #103 awaits a client book big enough to divide — but nothing
found so far argues for spending on gate 1, and #104's legal opinion should wait
until #130 comes back.

## 4. Costs

**No published rate cards.** `[U]` Three models dominate `[S]`: per-consent
("a few rupees to tens of rupees per consent fulfilled"), subscription ("starts
in the lakhs per month"), or hybrid. All-in first-year **₹5–25 lakh+** — a single
blog's industry estimate, an order of magnitude, not a quote.

Model **per-client-per-month**, not per-fetch: a PERIODIC consent for monthly
bookkeeping is roughly 12–45 fetches per client per year.

> **Superseded on 01-12-2026 (read on 16-12-2026, Sahamati's Schedule of Fees and its
> press note of 03-12-2026):** a published fee matrix now applies to every successful
> data fetch, per account, under the Unified Reconciliation and Commercial Agreement.
> The FIU pays all three parts (the AA's utility fee, the FIP fee and an ecosystem
> management fee), in rupees before GST: for deposit accounts, a 13-month fetch costs
> Rs 8.640 to Rs 9.600, a 1-month fetch Rs 0.963 to Rs 1.010, a 1-day or profile-only
> fetch Rs 0.20; volume tiers from 1 million packets a month discount the AA's part;
> an FIU may not pass a direct charge to the customer; an AA's value-added services
> are priced apart. The "no published rate cards" line above is therefore out of date,
> and the first-year estimate stays one blog's guess. The note counts 16 AAs, 177 FIPs
> and 1,212 FIUs as of 30-10-2026.

⚠️ Several of the biggest TSPs **also own an AA** (Setu/Agya, Perfios/Anumati).
Buying both from one vendor is convenient and costs you leverage on FIP coverage.

## 5. Verify before relying on any of this

Each now has an owner in the rewritten sequence above, and the two free ones
come first:

| # | To verify | Task |
|---|---|---|
| 1a | ~~Whether any code fits third-party bookkeeping~~ — **answered provisionally NO, §2.** No published purpose or template describes it, and purposes are derivative of the FIU's own regulatory permission | ~~#102~~ **done** |
| 1b | ~~Read the actual taxonomy~~ — **DONE, §2b.** Codes 101–105 recovered with their licensee classes; none covers an agent keeping another's books, so §2's answer is settled rather than inferred. ~~Still to do: send the enquiry drafted in §2a~~ — **NOT being sent, owner decision 2026-09-06 (§7).** Nothing is outstanding on this row. Hosts re-tested 2026-09-06 and still blocked, so the taxonomy stays `[S]` | ~~#130~~ **closed** |
| 2a | ~~Coverage for the client types a CA actually serves~~ — **measured, §3a.** Composition is the worst case; no percentage is honest at n=7 | ~~#103~~ **done** |
| 2b | **Sahamati's per-bank per-account-type matrix and the FIP↔AA matrix** — blocked with everything else, so the AA counts and the per-account-type coverage remain `[S]` | **#130** (browser step) |
| 3 | **The FIU eligibility position, with a legal opinion**, and the full text of the NBFC-AA Directions 2025 (**the text is read and committed, 16-12-2026**; the opinion is not) | **#104** (gate 1) |
| 4 | Whether the reciprocity duty binds an FIU holding no financial information (**read 16-12-2026: the Directions' paragraph 29 binds an RBI-regulated entity that joins as an FIU to join as an FIP "if they hold the specified financial information and fall under the definition of Financial Information Provider"**) | **#104** (gate 1) |
| 5 | The complete FI-type enumeration | **Moot** — it belongs to a partner's integration, and §7 closes that line. Neither §6's shape nor anything built needs it |

Note the swap: items 1 and 2 were listed last in the first pass and are now
first, because they cost nothing and either can close the whole line of work.

## 6. The consent flow — the SHAPE, specified and NOT built (task #106)

### The concern, stated once

#106 is **gate 2** work, and §0a, the gate table above and CLAUDE.md all say the
same thing: *"#106 and #107 are not started and should not be — they specify work
under a route that has not been taken."* #104 chose **route 3**, and #130 has
since settled that no purpose code covers this.

So this section writes the **shape and nothing else**. **No table, no migration,
no endpoint, no screen, no model.** It follows the precedent #105 set with
`DataLife` (`06` §5e): write down the part that would otherwise be re-derived
badly or got wrong on the first attempt, and build nothing.

Everything below is `[S]` or reasoning over what earlier sections established.
Fetching is still refused from this environment, so no AA specification has been
read directly.

### 6a. A claim this repository repeats is wrong, and correcting it is most of the answer

CLAUDE.md says of the AA consent flow, and again of DSC/EVC filing:

> *"the flow is 'CA requests → client approves → CA sees data', with a re-consent
> path when it lapses. That is a different shape from every other screen in the
> app, where the CA acts alone."*

**The app already has that shape, and has had it for a long time.**
`apps/api/routers/engagement_sign_public.py` is a client-facing, no-login flow in
which the firm sends a tokenised link and the CLIENT acts:

- the token is `secrets.token_urlsafe(32)` — 256 bits, the bearer credential
  itself, and never reused or overwritten;
- there is no user JWT, so the route runs on the service-role client with **every
  query and update constrained to the token's own row**;
- the response is a deliberate **client-safe projection** — no firm ids, no lead
  ids, no sign token, no IP, no audit trail;
- expiry is a DATE reckoned in **IST**, because comparing against UTC would
  expire a letter up to 5.5 hours early;
- a backend failure returns **503 with the true cause logged**, distinct from the
  404 for a token that matches nothing — masking the two together is what once
  disguised a missing service-role grant as an "invalid link";
- acceptance is recorded as typed name + explicit consent + timestamp + IP, valid
  under **IT Act 2000 s. 10A**, and every step writes an engagement event.

That is a careful design and it is already load-bearing. **A consent-request flow
should follow it, not re-invent it** — and the claim that no such shape exists in
the app should stop being repeated, because it invites somebody to build a second
one.

**No gap follows from it either.** `engagements` is already inside the
`client_onboarding` category of the retention position (`06` §5b) — PMLA s. 12,
the firm's own duty — so the signer's name and IP, collected from someone who has
no login, are classified rather than unaccounted for.

### 6b. Where the precedent transfers, and the exact line where it breaks

| step | engagement letter | AA consent | transfers? |
|---|---|---|---|
| firm initiates a request for a named client | yes | yes | **yes** |
| a link is delivered to the client | tokenised, our domain | redirect/handle into the AA's journey | **yes, in shape** |
| the client is shown what they are agreeing to | our public page | the AA's page | **no** |
| **the client's approval is captured** | **on our page, by us** | **at the AA, by the AA** | **NO — this is the line** |
| the firm is told the outcome | our own status | AA callback, then the artefact | yes, in shape |
| it expires, and can be re-requested | yes | yes, and ≤ 1 year forces annual renewal | **yes** |

**One row breaks, and it is the row the task is named after.** An
engagement-letter-shaped implementation would put an "I agree" control on our own
page — and at that moment the consent is *ours*, collected by an unregulated
party, and worth nothing to an FIP that validates the artefact's signature. The
precedent is right for the request, the delivery, the expiry and the audit; it is
wrong for the one step in the middle.

### 6c. The refusals — six, each with the reason it exists

1. **Never render the approval.** No consent checkbox, no "I agree", no "confirm
   your accounts" in our UI. The approval is the AA's to collect; ours would be a
   second, invalid one.
2. **Never touch a credential or an OTP.** Not a field, not a proxy, not "just to
   pass it through". This is the same rule as *never screen-scrape net banking*,
   arriving from a different direction — an OTP box in our UI is a credential
   capture surface whatever it is labelled.
3. **A consent handle is not a consent.** Holding an id the AA gave us is not
   holding an artefact. Nothing may be fetched on the strength of a handle whose
   artefact we have not received and checked.
4. **Never treat ACTIVE as durable.** `06` §7 records that the client can revoke
   **without telling the CA**. So the design is *poll and degrade*: assume the
   consent may already be gone, discover it on the next fetch, and fail the
   engagement gracefully into the upload path — never surface a stale "connected"
   badge that is the last thing we were told rather than the current state.
5. **Never declare purpose 102.** §2b: its name reads like bookkeeping and its
   scope is financial advisory by SEBI- and PFRDA-registered advisers, and
   Sahamati's "use the most appropriate code, based on judgement" guidance points
   straight at it. The FIP validates **every fetch** against `Purpose`, so a
   wrong code is a consent defect, not a labelling one.
6. **`DataLife` is not consent expiry, and it collides with retention.** `06` §5e:
   `DataLife` caps how long the FIU may keep what it fetched (months, or a year),
   while Companies Act s. 128(5) requires the vouchers kept eight financial years.
   Both bind, so neither can be picked — **the raw fetched statement and the
   entries posted from it cannot share a lifecycle.** Any design that stores them
   as one thing is already wrong.

### 6d. The four clocks, restated because conflating them is the common error

From `06` §5e: `consentStart`/`consentExpiry` (how long the consent is valid),
`FIDataRange` (which period of data may be fetched), `frequency` (how often), and
`DataLife` (how long what was fetched may be kept). Four, not one. A design that
carries a single "expires on" column has lost three of them.

### 6e. What is deliberately NOT specified

The consent-artefact schema, the FIU-side plumbing, the TSP's API surface, and
the callback contract. All of them belong to a **partner** — and route 3 says
there is no partner. Specifying them now would be inventing an interface against
a counterparty that does not exist, which is the most expensive kind of design to
be wrong about.

### 6f. What this changes today

Nothing in the product. Two things in the record: the "no such shape exists in
the app" claim is corrected wherever it appears, and the shape lesson is written
down so that if gate 1 ever reopens, the first implementation does not put an
"I agree" button on the wrong page.

## 7. #107 — the line is closed, and the one thing that would reopen it

### The task answers itself

#107 is *"contract and pilot, under whichever route #104 chose"*. #104 chose
**route 3 — do not consume via AA**. Under route 3 there is no counterparty, so
**there is no contract, and there is nothing to pilot.**

That makes #107 **answered**, not *not started*. The distinction matters for the
record: leaving it "pending" for the rest of the project's life would imply
somebody still owes work, and marking it "cancelled" would throw away the reason.
It is closed, with the reason attached.

**Closing the task does not upgrade the decision.** §0a chose route 3
*provisionally*, with no counsel engaged and nothing spent, and that is still its
status. What is closed is the piece of work that would only have made sense under
routes 1 and 2.

### The final position, in one place

Four questions were asked across five tasks and eight sections. This is all of it:

| gate | question | answer | where |
|---|---|---|---|
| **0a** | Is there a lawful PURPOSE for a CA keeping a client's books? | **No.** The taxonomy names the licensee class each purpose serves; none is an agent keeping the customer's own books. Whether one could be ADDED is the only part still open | §2, §2b · #102, #130 |
| **0b** | What share of THIS firm's clients could AA reach? | **No honest percentage at n = 7** — but zero individual clients, every account Current, one bank a co-operative. The composition is the worst case and needs no sample size | §3a · #103 |
| **1** | Are we eligible to be an FIU, and by which route? | **Not eligible directly**; eligibility is derivative of a financial-sector registration. Three routes existed; **route 3 chosen**, because it is the only one needing no paid counsel and it forecloses nothing | §0, §0a · #104 |
| **1** | What DPDP duties follow from holding this data? | **Live TODAY under upload**, independent of AA — and the check found bank data missing from the retention position entirely. Now classified and wired | `06` §5e · #105 |
| **2** | What shape is the consent flow? | **Written, not built.** The "CA requests → client acts" shape already exists in `engagement_sign_public.py`; the one step that does not transfer is the approval | §6 · #106 |
| **2** | Contract and pilot | **This section.** No counterparty under route 3 | §7 · #107 |

### What was checked before closing, rather than asserted

A decision to stop is only safe if nothing is quietly half-built against it.
Verified 2026-09-06:

- **No AA code anywhere.** No client, no consent model, no callback route, no
  table, no migration, no dependency.
- **No configuration.** Nothing AA-shaped in `render.yaml` or `core/`, so there
  is no env var that could be flipped on.
- **One compliance marker**, in `domain/banking/normalizer.py` — the AA seam. It
  has been rewritten: it dated from 2026-09-04, before the decision, and read as
  *"findings worth reading before anyone starts an AA feature"*, which is how an
  answered question turns back into an open one. It now states the decision, puts
  **purpose first** (it was not even mentioned before, and it is the finding that
  decided the matter), and names the single reopening condition.

Two stale artefacts surfaced while checking, and both are fixed:

- **`CLAUDE.md:404` was cited four times** — in `05` §0, `README`, and `00`
  twice — and by now points at the Schedule III ageing paragraph, nothing to do
  with AA. All four now name the **section heading** instead. A line number into
  a living file is a pointer that rots silently, and this one had.
- **`00`'s "needs a legal opinion before CLAUDE.md is edited"** was overtaken:
  CLAUDE.md has been edited repeatedly since, and #104 decided without counsel on
  a stated asymmetry. It now records that the line closed on **purpose-fit, not
  eligibility** — which is the part a reader coming to `00` first would otherwise
  get backwards, because eligibility is the finding people reach first.

### The one thing that would reopen it — and the owner has decided not to ask

Not code, and not a change of mind:

> **A purpose code that covers an agent maintaining the customer's own books
> either exists, or can be added.**

That is one question to Sahamati and ReBIT, drafted in §2a and shortened by §2b
to the part they alone can answer.

> **OWNER DECISION, 2026-09-06: the enquiry is NOT being sent.** So this line has
> no open action and nobody is waiting on anybody. It is closed, not paused.

**That is a reasonable decision and it is worth writing down why**, because
"we never asked" reads like an oversight and this was not one. Three things had
to be true for the ask to be worth making, and only the first is:

1. *the answer could change the outcome* — yes, it is the one thing that would
   reopen gate 1;
2. *there is a realistic route to a yes* — §2a found the proposal channel runs
   through **FIU membership**, and §0 establishes we cannot hold one. The
   realistic asker is a partner FIU, which is the route purpose already
   forecloses;
3. *the answer arrives in a useful time* — a taxonomy change at an SRO is not a
   thing that happens on a product's timetable.

Two of the three fail. Against that, statement upload works today, is at parity,
and §3 argued before any of the gates were answered that it is the base case
rather than a fallback.

**Nothing is spent and nothing is foreclosed.** The draft stays in §2a exactly as
it is: if this is ever revisited the ask costs one email, and the counsel brief
in §0a is already written for the case where the answer comes back yes. Reversing
this decision costs the same as taking it did — nothing.

### What stays true regardless

- **Statement upload is the base case, not a fallback.** §3 argued this before
  the gates were answered, and every gate since has agreed with it.
- **The DPDP duties over bank data are live now** and are built — `06` §5e. They
  never depended on AA, which is the thing #105 discovered by checking.
- **§6's shape document survives the closure.** It costs nothing to keep and it
  exists precisely for the case where somebody picks this up later without
  reading the rest.
- **Never screen-scrape net banking.** Unchanged, and unrelated to any of the
  above — it is not a route that becomes attractive because AA was declined.

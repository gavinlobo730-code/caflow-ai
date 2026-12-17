# Demo (simulated) filing

A portal-faithful **walk-through** of each return that software could one day file
(the GST returns and the return of income), so the flow can be shown and rehearsed
before any real government integration exists.

**Only where a route exists** (the owner's decision of 16-12-2026, built on
17-12-2026 under POST-A-476; `docs/compliance/09-the-filing-access-table.md`).
The TDS statement, the PF return, the ESI payment and the MCA forms had
walk-throughs too, and they were **retired**: no software can file those, so no
simulation of filing them is shown. Each is prepared in the product and recorded
on its own screen after the CA files it on the portal, and the upload packs that
take their place (the file, the checks, the challan, the due date and fee, the
portal's steps) are still open work under POST-A-476.

> **Nothing is ever filed.** No demo path transmits anything. The preview writes
> nothing; the last step may record the return as filed in PracticeSync, through
> the module's own status door, under the honest `SIM-NOT-FILED` reference
> (POST-A-649). Every stage carries a DEMO banner, every reference is either the
> honest `SIM-NOT-FILED` or a realistic-looking one wearing a **SPECIMEN** badge
> at the point of display.

## There is one implementation

**`apps/api/services/filing_demo/`** builds each flow as a list of stages in a
small fixed vocabulary — summary, table, warning, declaration, signature, otp,
transmit, result — in the real portal's order for that filing.
**`apps/web/components/FilingDemoWizard.tsx`** renders whatever it is given. A
new statutory flow is a new server-side definition and zero new UI.

One flow per return with a route (`gstr1`, `gstr3b`, `gstr9`, `itr`), served by
`POST /api/filing-demo/{flow}/preview`, listed by `GET /api/filing-demo/capabilities`.
A screen labels the control **Walk through the portal (demo)** (it was "File (demo)"
until 17-12-2026, which a CA could read as "this will file").

### What each flow teaches beyond the ceremony

The walk-throughs exist so a CA recognises the sequence, so the steps that are
easy to skip are IN them:

| Flow | The step the walk-through exists to put in front of a CA |
|---|---|
| `gstr1` | The sequence lock both ways — Rule 59(6) and §39(10) — and that **GSTR-1A**, not the later-period amendment tables, is the only correction that still reaches this period's GSTR-3B now that its outward tables are locked. |
| `gstr3b` | **IMS**, between Table 3.1 and Table 4, because that is where Table 4(A) comes from: Accept / Reject / Pending, no action **deemed accepted**, draft GSTR-2B cut on the 14th but the operative deadline being the filing of the return — with a **recompute** in between. Then Table 6.1, the set-off, which is the screen the CA actually decides on. |
| `gstr9` | That the annual return is **up to two forms** — GSTR-9C above ₹5 crore, self-certified, filed with it, and the §47(2) late fee attaching to the complete package — and that filing early **shuts the correction window** early. |
| `einvoice` | **That nobody on the taxpayer's side signs it**: the IRP registers the invoice and signs it and the QR code, so there is no declaration, signature or OTP step. The IRP's own rules are applied to the invoice's data where the books can answer (number, date, HSN digits, units), and the two sets of credentials software needs are named. Ends at its result and records nothing: an IRN is the authority's (POST-A-739). |
| `eway` | **Part A set by NIC's mapping from the invoice and its IRN, Part B the conveyance**, and Rule 138(10)'s validity from the product's own arithmetic, with no date shown. Ends at its result and records nothing, for the IRN's reason (POST-A-739). |
| `itr` | **Why no return file comes out.** The Department's schemas are held and every field path verified; what is missing is the `SW########` provider id and the non-computed half of a return. Read out of `domain/income_tax/itr_json.py`, not restated. |

Every flow also carries a **"what changes when this is real"** note: the
registration that gates real transmission (an arrangement with a GSP; for an ITR, the
`SW########` id from the Third Party Software Utility Developer registration and
ERI registration, two different things, POST-A-733) and
what the CA will do differently the day it arrives. `common.envelope()` will not
build without one, so no walk-through can show a capability and stay silent about
its gate.

### Why one, emphatically

Two demos of one filing drift, and each needs its own safety argument. This has
already happened twice and been undone twice:

1. **A bespoke GSTR-3B simulation** at `POST /gst-workspace/gstr3b/{id}/simulate-filing`
   — the first built. Deleted when the shared framework replaced it, rather than
   left beside it.
2. **A browser-side simulation** — `components/DemoFilingModal` +
   `lib/filing/demoFiling` + `lib/data/demoFilings`, reachable from
   `/deadlines`. Deleted 2026-09-05, and it is worth saying exactly what was
   wrong with it, because it looked fine:

   - it generated the demo reference and ran the validation **in the browser**;
   - it wrote the result **straight to `demo_filings` over PostgREST**, so
     `rbac()` never ran and only RLS applied;
   - **it never called the server at all** — so it never asked
     `/api/filing-demo/capabilities`, and **`ENABLE_FILING_SIMULATION` did not
     reach it.** That flag is the kill switch. Setting it to `false` on a
     deployment that records real filings left this button still simulating
     filings and still persisting references.

   `apps/web/scripts/one-filing-demo-and-the-kill-switch-reaches-it.test.ts`
   is what stops it coming back: inverted assertions whose subject is code that
   must never exist again, plus its own negative control.

## Where a CA reaches it

On the screens where the return actually lives — each gated on
`fetchFilingDemoCapabilities()`, on the flow appearing in the flows the server lists, and on the status the flow itself needs:

| Screen | Flows | Offered when |
|---|---|---|
| `app/clients/[id]/compliance/gst/page.tsx` | `gstr1`, `gstr3b`, `gstr9` | the return is `ca_approved` |
| `app/gst/gstr1/page.tsx` (firm-level workspace) | `gstr1` | the return is `ca_approved` |
| `app/gst/gstr3b/page.tsx` (firm-level workspace) | `gstr3b` | the return is `ca_approved` |
| `app/clients/[id]/tax/filing/page.tsx` | `itr` | |
| `components/invoices/CompliancePanel.tsx` (the invoice drawer's IRN and e-way bill cards) | `einvoice`, `eway` | the IRN or e-way bill record is prepared and not yet recorded |

**Not from `/deadlines`.** A deadline row is a calendar obligation, not a saved
return, so there is nothing for a flow to walk through; the CA opens the client
and demos it where the figures are.

**The firm-level GST workspaces** (the primary screens for those returns, because compute, CA Approve, Download JSON and Mark
as Filed live there) were wired on 1-11-2026 (POST-A-003), with the TDS returns tab, the firm-level MCA tracker and the firm-level
payroll statutory tab, which lost their controls when those walk-throughs were retired on 17-12-2026. A guard
(`apps/web/scripts/one-filing-demo-and-the-kill-switch-reaches-it.test.ts`) reads that each screen that offers one probes the
server first and gates the control on the flow and on the status above, and that the TDS, PF, ESI and MCA screens offer none; the
scenarios driven in Chromium (`scripts/drive/scenarios/filingDemoWiring.mjs`) show the firm-level GSTR-1 workspace offering the
walk-through on an approved return only, none when the server switches it off, and none when the probe fails, and the firm-level
MCA tracker offering none at all.

## The kill switch

`ENABLE_FILING_SIMULATION` defaults **on** — an owner decision of 2026-08-29,
because demo filing is a core product capability and this deployment records no
real filings.

**Set it to `false` on any deployment that records real filings.** It gates the
capabilities probe and every preview endpoint, so every screen stops offering
the control rather than offering one that errors.

## What makes it safe

- **It cannot file.** There is no portal client behind it. The safety argument
  is the absence of the capability, not a check that could be bypassed.
- **Honest references.** `SIM-NOT-FILED`, or a realistic-looking one that always
  renders with its SPECIMEN badge and note. `FilingDemoWizard` has no code path
  that omits them.
- **The banner never scrolls away.**
- **The transmit stage says nothing is being sent, inside its own frame.** It is
  the stage that most resembles a real upload — ticks appearing one by one — and
  the one most likely to be screenshotted mid-play.
- **The success panel disowns its own heading.** `✓ Filing successful` is what
  makes the walk-through recognisable and it is the most dangerous string in the
  product, so it keeps its DEMO badge and now cannot render without the line
  under it: *that is what the portal would say; this is PracticeSync, nothing was
  sent.* The component renders it, so no flow can leave it out.
- **A credential is SHOWN and never TAKEN.** The OTP stage stays — the step is
  real, and it is how nearly every Indian return is signed — but it has **no
  input**, and the component holds no OTP state. CLAUDE.md: an EVC OTP field in
  this app is a credential-capture surface whatever it is labelled, and a demo
  that trains the habit is how the habit arrives. It is also the more faithful
  rendering: the code is typed on gst.gov.in or incometax.gov.in, never in the
  software that prepared the return, so a field here taught the step in the
  wrong PLACE. This is the ONE point where the walk-through is deliberately less
  imitative than the portal.
- **No dead controls.** A capability the server does not have is not offered;
  a probe that fails is treated as absent.

## When real filing is built

It is a **new endpoint**, and the simulation is **deleted** — never repointed at
a live portal. Everything that makes the demo safe is the fact that it cannot
file. See CLAUDE.md, "Filing to the government portals through the software".

## Leftovers

`demo_filings` (migration 087) has **no reader and no writer** since the browser
path was deleted, and **zero rows in production**. The table is left in place
rather than dropped: dropping it is a destructive production migration for no
functional gain, and nothing reads it, so it cannot mislead. If a deadline-level
demo is ever wanted, the storage is already there — but it would go through the
server like everything else.

## Tests

```bash
# the shared framework never files, and the flag really is a kill switch
cd apps/api && pytest tests/test_filing_simulation_never_files.py -v

# the framework's five rules, and every flow's own statutory specifics
cd apps/api && pytest tests/test_filing_demo_framework.py tests/test_filing_demo_*.py -v

# one implementation, the kill switch reaches it, and the wizard takes no
# credential
cd apps/web && node --experimental-strip-types \
  --test scripts/one-filing-demo-and-the-kill-switch-reaches-it.test.ts
```

`tests/test_filing_demo_framework.py` holds five rules for every flow at once,
including the ones written later. Three are shapes — writes nothing, honest
envelope, labelled realism — and two are refusals, which are the ones that
erode when a walk-through is made to look more like the real thing: a
credential is shown and never taken, and every flow says what changes when it
is real (`envelope()` will not build without it).

**The write scan walks every `*.py` in `services/filing_demo/`, deliberately.**
If an unrelated module is dropped into that directory it will fail the scan —
which is the scan working, not a false positive. Put it somewhere else.

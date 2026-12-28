// Colour and type size come from the token file, and neither budget may grow.
// Run with:
//   node --experimental-strip-types --test scripts/a-colour-and-a-type-size-come-from-the-token-file.test.ts
//
// ─────────────────────────────────────────────────────────────────────────────
// THE DEFECT
// ─────────────────────────────────────────────────────────────────────────────
// `tailwind.config.ts` has carried `brand`, `gold` and the `ps.*` scales since
// the product was built, and on 18 September 2026 the app still held **10,231
// raw hex literals across 65 values** against roughly a thousand token uses —
// about 9% of colour decisions going through the token layer. Type was worse:
// **2,252 arbitrary `text-[Npx]`**, 1,860 of them at 10px or 11px, which are
// BELOW Tailwind's smallest named size, so there was nothing to converge on
// even in principle.
//
// That is not a tidiness problem. The most-used colour in the product was
// `#94A3B8` — 1,567 sites, most of them at 10px or 11px — rendering at
// **2.56:1 on white**, well under WCAG 1.4.3's 4.5:1. A literal cannot be
// fixed centrally: the token moved and 1,567 places did not.
//
// ─────────────────────────────────────────────────────────────────────────────
// THE RULE, AND WHY IT IS A RATCHET RATHER THAN A BAN
// ─────────────────────────────────────────────────────────────────────────────
// A ban would fail on the first commit and stay failing, so nobody could land
// anything until the whole migration was done. A ratchet fails only on a
// change that makes it WORSE, which is the property that actually holds the
// line — the same shape as the reachability ratchet and the unreadable-
// references budget.
//
// Two budgets, both counted over `app/`, `components/` and `lib/`:
//
//   1. raw hex inside a Tailwind arbitrary value — `text-[#0F172A]` and friends
//   2. arbitrary font sizes — `text-[13px]`
//
// A bare "#0F172A" STRING is not counted: a chart series colour, a jsPDF
// setTextColor, an SVG attribute are not classes and have no token to use.
// What is counted is the bracket syntax, which is always a class.
//
// ─────────────────────────────────────────────────────────────────────────────
// AND A CLASS NAME IS NEVER BUILT
// ─────────────────────────────────────────────────────────────────────────────
// Tailwind scans SOURCE TEXT. `text-${color}-600` produces a class at runtime
// that was never emitted at build time, so the element silently gets no colour
// at all. `components/banking/BankBook.tsx` has recorded that rule in a comment
// since it was written; `components/payroll/PayrollWorkspace.tsx` broke it, and all
// four statutory-challan figures rendered in the inherited body colour with the
// colour coding a CA reads at a glance absent. The comment was not enough, so
// the rule is asserted here.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const ROOTS = ["app", "components", "lib"];

/** Every .ts/.tsx under the roots. */
function sources(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) {
      if (entry === "node_modules" || entry === ".next") continue;
      sources(path, out);
    } else if (entry.endsWith(".ts") || entry.endsWith(".tsx")) {
      out.push(path);
    }
  }
  return out;
}

const FILES = ROOTS.flatMap((r) => sources(r));
const BODIES = FILES.map((f) => ({ file: f, body: readFileSync(f, "utf8") }));

/** A hex colour used as a Tailwind arbitrary value: `border-[#E2E8F0]`. */
const HEX_CLASS = /[a-zA-Z][a-zA-Z-]*-\[#[0-9a-fA-F]{3,8}\]/g;
/** An arbitrary font size: `text-[13px]`. */
const PX_TEXT = /\btext-\[\d+(\.\d+)?px\]/g;
/**
 * A TAILWIND PALETTE COLOUR USED DIRECTLY — `text-amber-600`, `bg-slate-50`.
 *
 * ⚠️ THIS IS THE LARGEST COLOUR POPULATION IN THE PRODUCT AND IT HAD NO
 * RATCHET. `HEX_BUDGET` covers the arbitrary-value form, which G0/G1 drove from
 * 10,146 to 44; the NAMED form — nine times as many sites — was a number in
 * THE-PLAN's metrics table and nothing else, so it could grow on any commit
 * and only a hand-run `grep` would ever say so. It went 5,993 → 5,840 → 5,541
 * → 4,373 across three passes, every step measured by hand.
 *
 * The utilities and the families are the SAME LIST THE PLAN'S OWN METRIC
 * GREPS, deliberately: CLAUDE.md records that "a metric and the guard that
 * enforces it must count the same population", after a coarse `grep` reported
 * a 54-literal regression the guard could not see and an overnight run nearly
 * spent an hour hunting literals nobody had added. One list, one number.
 *
 * `black` and `white` are NOT here. They carry no numeric step, they are not
 * a palette ramp, and `text-white` on a navy button is the right class — a
 * token for it would name the absence of a hue.
 *
 * ⚠️ THE FAMILY LIST WAS ELEVEN OF TWENTY-TWO, AND THE ELEVEN IT OMITTED HELD
 * 216 SITES NOBODY HAD EVER COUNTED. Measured 25-09-2026: purple 69, indigo
 * 59, violet 56, cyan 16, sky 14, pink 2. The count everyone had been quoting
 * — this budget, and every "named-palette" figure in THE-PLAN — was therefore
 * 216 short of the truth, and could not have gone up when somebody wrote a
 * purple chip.
 *
 * Indigo is the one that stings. The token file's own comment names it as the
 * FOURTH PRIMARY in a product that already had three ("#4338CA in banking"),
 * and G0 converted 92 indigo sites on that argument — while 59 more sat in
 * families this regex could not see, so the pass could not have known whether
 * it had finished. Found by converting a compliance screen whose three
 * navigation cards were tinted green, blue and PURPLE: two of the three were
 * counted and the third was not.
 *
 * The list is now Tailwind's own, in full. A family cannot be omitted by
 * accident again, and the number below is the first honest one.
 */
const NAMED_COLOUR =
  /\b(text|bg|border|ring|fill|stroke|divide|from|to|via)-(slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-[0-9]{2,3}\b/g;

/** Comments stripped first — the SAME treatment the interpolation test below
 *  already gives its own scan, and for the reason recorded there: "a guard that
 *  fails on the documentation of its own rule is a guard nobody keeps."
 *
 *  This function did NOT strip, so a comment explaining WHY a token was used
 *  instead of `text-[9px]` counted as a `text-[9px]`. Found on 24-09-2026 by a
 *  chip that used the token correctly and still pushed the total one over
 *  budget — the fix for which would have been to raise the budget, hiding a
 *  real arbitrary value behind a prose one. The lesson was already written
 *  forty lines below and had not been applied to its neighbour. */
function count(re: RegExp): { total: number; byFile: Map<string, number> } {
  const byFile = new Map<string, number>();
  let total = 0;
  for (const { file, body } of BODIES) {
    const code = body
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .replace(/(^|[^:])\/\/[^\n]*/g, "$1");
    const n = (code.match(re) ?? []).length;
    if (n) { byFile.set(file, n); total += n; }
  }
  return { total, byFile };
}

// ── The budgets ─────────────────────────────────────────────────────────────
//
// LOWER THESE as the migration proceeds; never raise one. A number that goes
// up is the thing this file exists to refuse.
//
// 18 Sep 2026, before this pass:  hex 10,146   ·  arbitrary text size 2,265
// 18 Sep 2026, after it:          hex     116   ·  arbitrary text size 2,265
//
// 18 Sep 2026, after the T4 rename:   arbitrary text size 405
//
// The rename moved 1,855 sites — 994 at 10px and 861 at 11px — onto `text-3xs`
// and `text-2xs`. It is a PURE rename: both steps are bare font sizes, so
// `.text-\\[10px\\]{font-size:10px}` and `.text-3xs{font-size:10px}` are the
// same declaration, verified in the built stylesheet before and after.
//
// THE 405 LEFT ARE NOT RENAMES AND THAT IS WHY THEY ARE LEFT. `text-[12px]`
// (202) and `text-[14px]` (40) are exactly Tailwind's own `text-xs` and
// `text-sm` — but those set a LINE-HEIGHT as well (12px/16px, 14px/20px), so
// the substitution would change leading on 242 sites. `text-[13px]` (88) has
// no name at all, and `text-[9px]` (29) deliberately has none: it is below the
// size at which the remaining steps are distinguishable, and naming it would
// bless it. Each needs a decision, which belongs with the reference screens.
//
// 380 → 277 on 24-09-2026, AND THE REFERENCE SCREENS ARE WHAT DECIDED IT.
// 103 of the 380 — 27% — were in SIX files: login, signup, forgot-password,
// reset-password, portal/login and portal/activate, carrying 32/26/22/18/16/
// 14/13/12px. That is not sprawl, it is a family with its own ladder, written
// as arbitrary values because three of its steps (22, 26, 32) sit BETWEEN
// Tailwind's. They now take `text-xs`/`sm`/`base`/`lg`/`xl`/`2xl`/`3xl`, which
// moves those three by 2px each and pulls the leading in on every one — so
// this was decided by looking, not by arithmetic: the smoke walk was run
// before and after and the four observable screens read as neutral-to-better,
// slightly more compact, nothing broken. 13px and 14px both went to `text-sm`
// deliberately: they were never two steps, and collapsing them widens the gap
// to the 12px caption beside them from 1px to 2px.
//
// The other two screens could not be photographed at all, which is the half
// worth keeping: the walk SIGNS IN, so `/login` and `/login/forgot-password`
// bounced to `/`. `--anon` was added for exactly this and the pair was read
// before and after like the rest.
// 98 → 44 on 24-09-2026. The 54 removed were ONE colour family in five files:
// the indigo the config's own comment names as a rival primary — "#4338CA in
// banking" — carried by `components/ui/data-table.tsx` (18, every one of them
// the SELECTION affordance, so every screen using DataTable inherited it) and
// by the bulk-action bars three screens render beside it. The portal's tax tab
// held the OTHER two rivals, blue-700 as a primary and its own emerald for
// "ready". Mapped by ROLE — the accent to `brand`, its hover step to
// `brand-dark`, a white chip under the cursor to `ps-hover`, which is what
// that token means — never by nearest value.
// 44 → 0 on 30-10-2026 (POST-A-145). The last 44 sat in 16 files and were mapped BY ROLE, never by nearest value: the powder-blue
// `#EFF6FF` that is a highlighted option, a role chip or a quiet panel is `brand-surface` (8 sites, and the SearchModal's darker
// `#DBEAFE` highlight, which is the same role as the combobox's); three different navies that were the hover step of a `bg-brand`
// button are `brand-dark`, and the one that was a dark menu panel on the navy rails is `brand`; the amber and red INK of a note is
// `state-attention` / `state-problem` (`#92400E`, `#78350F` and `#991B1B` were each a darker private shade of them, all still above
// 4.5:1 on the surfaces they sit on); the pale green, red and amber fills and borders of the executive dashboard's tiles and rows are the
// `state-*-surface` / `-border` steps; the near-white panel fills of the GSTR-3B page are `ps-bg` / `ps-surface`; and the leftover
// indigo (the bulk-selection bar of the HSN library, a code chip, a note in the invoice editor) is the brand selection affordance the
// DataTable already uses (`border-brand-light bg-brand-surface`, text `brand-dark`). Two honest costs: the executive dashboard's two
// stat tiles are now the lighter `-surface` fills where they were the `-hover` steps, and the SearchModal's highlight is lighter.
// THE BUDGET IS NOW ZERO, so a new `bg-[#...]` fails here and is not a number to raise.
const HEX_BUDGET = 0;
// ── The named-palette budget ────────────────────────────────────────────────
//
// 4,373 on 24-09-2026, measured on `e7b5e9ed`. It was 5,993 before G0 and has
// only ever come down; this pins it so it cannot go back up while nobody is
// looking. LOWER IT as each module converts — never raise it.
//
// ⚠️ IT IS NOT A BAN AND MUST NOT BECOME ONE BY ACCIDENT. Unlike the hex form,
// a named palette colour is sometimes exactly right: a chart series, an
// illustration, a one-off diagram. What the ratchet buys is that a MODULE's
// conversion cannot be quietly undone by the next screen somebody writes, and
// that the plan's metric and this guard cannot drift apart. The end state is a
// number small enough to argue about entry by entry, not necessarily zero.
// 3,585 → 3,603 on 31-10-2026, AND THIS IS A CORRECTION OF THE MEASUREMENT, NOT PERMISSION TO GROW. `count` below removes comments
// with a regex that treats "/*" inside a LINE comment as the start of a block, and two screens had such a comment ("... outside
// /clients/[id]/**" in HealthDetailClient and EntityDetailClient), which hid 200 lines of each from this ratchet: 5 and 13 named
// palette colours that were always there. The comments were reworded (`no-comment-or-string-hides-code-from-a-guard-by-opening-a-block`
// holds that now) and the count is the true one. It may only come down from here.
// 3,603 → 3,116 ON 10-12-2026, TWO MOVEMENTS MEASURED APART. The new menu frame (POST-A-679, pull request 1492) took 248 out
// (3,603 → 3,355: the fourteen area lists drew grey and blue on white and now draw white on the navy, which is no named step)
// and did not lower this number; the leftover indigo folded into the navy and the link colour took 239 more (3,355 → 3,116):
// 48 indigo and violet sites (POST-B-283) and 191 blue ones that were a link or a button written as one, now `text-link` or,
// for an open tab, `text-brand` (POST-B-285).
// The blue that is not a link (265 `text-blue-*`: chips, panels, icons) is still counted here and is the named-palette pass's.
// 3,116 → 3,010 ON 10-12-2026, the client's Accounting screens and the shared accounting pieces (106 sites, POST-A-143), mapped by
// ROLE: a figure's sign is MONEY, not state (revenue, a cash inflow and an exchange gain in `money-in`; expenses, an outflow and a
// loss in `money-out`; a net loss, a position below zero, in `money-negative`), so a summary card is a plain white card as the bank
// book's are and only the unmatched-bank tile, which asks a person, is `attention`; the account TYPE is a category written in words
// and is one quiet chip (its red Expense and green Revenue said a problem and a go-ahead); a ledger's Dr/Cr side is said in words
// and its balance is `ps-ink`; a posted entry, a balanced trial balance and "no issues found" are `ready`; the row's Approve & Post
// is the brand primary (white on the old green-600 was 3.3:1); the Schedule III note is the quiet `brand-surface` panel.
// 3,010 → 2,864 ON 10-12-2026, the firm's own Accounting screens (146 sites, POST-A-143), the same rules: a decorative icon tile is
// the brand chip, as `components/stat-card.tsx` already records (four tiles in four hues is the multi-accent pattern), and an icon
// that means "due" or "overdue" is `attention`; receivables ageing is a LADDER and wears `sev.*` (current ok, then medium, high and
// critical, the oldest bucket critical with its border); a budget's favourable variance is `ready` and an adverse one `attention`;
// actual revenue and expenses and a profit or loss are money; Lock Year is the brand primary, not a red button, because locking a
// year is a deliberate close and not a failure; a category chip (loan type, the budget's account group) is the quiet grey.
// 2,864 → 2,592 ON 10-12-2026, the Relationships screens (272 sites, POST-A-143). The entity page still drew the dark theme the
// rest of the product left (gray-800 cards, white text) on the light page and now wears the light palette; an entity, property
// or role type is a category written in words and is one quiet chip (nine hues for nine types said nothing a word does not); a
// pending match is `attention`, a confirmed one `ready` and a rejected one `problem`; the Section 185 and 186 flags and the
// count of matches to review ask a person and are `attention`, not the red of a failure.
// 2,592 → 2,301 ON 10-12-2026, the Payroll screens, the firm's and a client's tab (291 sites, POST-A-143). One rule for every
// register: a deduction leaves the employee's pay (`money.out`) and the net reaches them (`money.in`), where the same screen
// had painted deductions red on one table, a different colour per scheme on the next and the problem red on the totals; PF,
// ESI, PT and TDS tiles, chips and challan figures are one ink, told apart by their labels; a run that is paid, finalised or a
// draft wears the tab's own status vocabulary. Two figures that failed contrast (an orange and an amber at about 3.5:1) went.
// 2,301 → 2,126 ON 10-12-2026, the GST screens, the firm's GST home, GSTR-1 and GSTR-3B and the GST pieces a client's tab
// shares (175 sites, POST-A-143). A return's state is the compliance tab's own vocabulary (validated `working`, approved and filed
// `ready`); the totals rows (output tax, 4(C) net credit) are the quiet `brand-surface` panel and the IGST, CGST, SGST and
// reverse-charge figures one ink, told apart by their labels; the challan figure is `brand`, because tax payable is the return's
// answer and not a failure, where it was drawn in the problem red; "Download JSON" is the brand primary and every "Confirm
// filed" button `ready`, both of which were white on a green under 4.5:1 (3.3 and 3.77); a supply, note or export type is a
// category, so it is the quiet grey or the brand chip and never a status hue.
// 2,126 → 1,946 ON 10-12-2026, the Health screens, the firm's list, its at-risk, critical, alerts and overrides pages, a client's
// detail and a client's Health tab (180 sites, POST-A-143). A score and its badge already came from `lib/health/vocabulary`;
// what was left wore Tailwind's greys and its own greens: the tiles count by the engine's grade and take that grade's tone
// (Critical `problem`, At Risk `attention`, Healthy `ready`), the At Risk badge beside the Critical one is `attention` as
// GRADE_TONE says and no longer orange, a trend arrow up is `ready` and down `problem`, and Recalculate and Acknowledge are
// the quiet brand outline, not a green that said "done" about a button.
// 1,946 → 1,839 ON 10-12-2026, the Settings screens (107 sites, POST-A-143). Every saved and failed message is `ready` and
// `problem` (white on the old green-600 was 3.3:1); a DSC's expiry is a LADDER and wears `sev.*` as receivables ageing does
// (expired critical, renew now high, renew soon medium, valid ok), where the 90-day tile showed a green tick beside "Renew
// Soon"; an invoice template's style is a category written in words and is one quiet chip; the audit log's action chips say
// added (`ready`), changed (`working`), removed (`problem`), approved (`brand`) and suspended (`attention`); a page's icon is
// the brand's.
// 1,839 → 1,742 ON 10-12-2026, the My practice screens, the practice's overview, compliance, collections, billing, receivables,
// revenue and instructions pages and the Partner-only guard (97 sites, POST-A-143). Nearly all of it was Tailwind's greys,
// mapped by role (a label `ps-label`, a hint `ps-hint`, a rule `ps-border`); a "—" and "0 overdue" drawn in gray-300 (1.5:1 on
// white) are `ps-hint` and readable now; an overdue figure is `problem`, the "due this month" count `working`, and a notice
// band is the brand surface.
// 1,742 → 1,578 ON 10-12-2026, a client's Tax tab (computation, 26AS, filing, 84 sites) and Year End tab (the engagement
// workspace, checklist, adjustments, notes, financial statements, review, exports and XBRL, 80 sites), POST-A-143. A refund is
// `ready` and tax payable `problem`, as the snapshot list already said; a notice is `attention` and its "I have read these"
// button the attention fill (white on #B45309, 5.0:1); a computation snapshot and an engagement go draft (grey), in review
// (`attention`), reviewed or approved (`ready`), finalised or locked (the brand), so the two tabs say the same states the same
// way; an adjustment's type and a note's source are categories written in words, one quiet chip, and a depreciation
// adjustment is no longer drawn in the error red; "Record as Filed" and the review's approve button are `ready` with white
// (the green-button guard's rule), and the review's progress line is the solid green with no words on it.
// 1,578 → 1,428 ON 10-12-2026, the memory screen (its triggers, client profiles and anomalies, 74 sites) and the TDS screens
// (the workspace, returns and the typed-deductions note, 76 sites), POST-A-143. A memory confidence bar and a profile's
// compliance score are a LADDER and wear `sev.*` (ok, medium, critical) as receivables ageing does; a recurring issue is
// `attention`, an anomaly's kind a category in one quiet chip, a spike `attention` and a drop `problem`; the TDS rate quote
// and every information panel is the brand surface with body text; TDS deducted is the brand and TDS deposited `ready`; the
// prepared JSON is light brand text on the brand's dark (not Tailwind's green on its near-black); Download, Approve and
// Record as Filed are `ready` with white, the green-button guard's rule.
// 1,428 → 1,317 ON 10-12-2026, the workflow screens (the list, its analytics and approvals, 56 sites) and the Team screens
// (members, the access grid, workload, login history, assignments, 55 sites), POST-A-143. A workflow's category and a
// member's role are categories written in words, one quiet chip, not eleven and three colours; a success rate and a
// workload bar are a LADDER on `sev.*`; a count of approvals waiting is the attention fill with white (white on orange-500
// was 2.8:1); the access grid's "set for this person" cell is the attention fill, so its white tick reads (3:1 is the
// floor for a mark that is not text, and orange-500 was under it) and the legend's word "amber" stays true; the stat tiles'
// icon boxes and a member's avatar are the brand, not four gradients; a destructive action is `problem`.
// 1,317 → 1,214 ON 10-12-2026, the pipeline board (51 sites) and a client's Lifecycle tab (52 sites), POST-A-143. The
// pipeline's six stage columns were six unrelated colours; a stage is now said once on one ladder, a lead and a draft grey,
// sent the brand, signed and accepted `working`, onboarding `ready`, and every column body is the page's own grey so only
// the header carries the stage; an entity type is a category in one quiet chip; "Convert to Client" is `ready` with white,
// "Start Onboarding" the brand fill, and the two quiet actions the brand outline; an estimated fee is ink, because a figure
// nobody has billed is not a colour of money arriving. A lifecycle task goes pending (grey), in progress (`working`), done
// (`ready`), skipped (`done`'s settled grey), and its progress bar is the solid green with no words on it.
// 1,214 → 1,126 ON 10-12-2026, the purchase components (payments, vendors, the bill editor, landed cost and both note tabs,
// 44 sites) and a client's Reports tab (ageing, trend and ratios, 44 sites), POST-A-143. A saved message is `ready` and a
// failed one `problem`; a delete is the `problem` fill; the TDS panel on a vendor and a trend's basis are the brand surface
// with body text; a vendor's TDS "Yes" is the brand and "Active" `ready`; total paid is ink, since an outgoing payment is not
// a colour of success; a trend's movement is `ready` when it is good for the business and `problem` when it is not, and
// stays neutral where the line can go either way; a reviewed-or-saved toggle and an HSN suggestion are the brand outline,
// whose white rest and brand-surface hover differ, which is what the two "raw, deliberately" notes were waiting for.
// 1,126 → 1,010 ON 10-12-2026, the engagements screen (40 sites), the bank screens (the accounts panel, the bank and cash
// books, the reconciliation and the match finder, 38) and a client's Fixed Assets tab (38), POST-A-143. A draft letter is the
// quiet grey and "Signed" `ready`; a signed letter's confirm is the `ready` fill, a rejection the `problem` fill and a fresh
// signing link the `attention` fill (#B45309, 5.0:1 with white, where the amber-600 it replaces was 3.2:1); a service type
// is a category in one quiet chip and "Default" `ready`; a bank line a reconciliation has claimed but not completed ("C")
// and a balance that differs from the statement ("≠") are `attention`; a matched line waiting to post is `working`; an
// account's delete and an asset's delete or disposal are the `problem` fill; a fixed asset's additions are `ready`, the
// reports' rule for a movement that is good for the business.
// 1,010 → 896 ON 10-12-2026, the clients list (33 sites), client onboarding (35), the firm's client documents (10), the task
// list (26) and task templates (10), POST-A-143. A client's avatar is the brand surface and an archived one the quiet grey;
// "active" is `ready` and "archived" the quiet grey; this month's payroll paid or finalised is `ready` and a draft run
// `working`; Archive is the `attention` fill, Restore the `ready` fill and a permanent delete the `problem` fill; an
// onboarding step and a workflow go `working` while in progress and `ready` when done, and "Stalled" is `attention`, its
// progress bar included; the task counts are grey, `working` and `ready`; a system template's chip is the brand, as the
// product's own; the quiet "Start", "Add" and "Create from template" actions are the brand outline.
// 896 → 760 ON 10-12-2026, notifications and WhatsApp (35 sites), a client's Relationships tab (35), the public signing
// page a client opens from an engagement letter (34) and the sales components (32), POST-A-143. A notification's severity
// is the sev ladder and "Unread" `working`; the open tab is the brand; a chosen template is the brand surface; "Open in
// WhatsApp" is the `ready` fill, where the green-600 it replaces put white at 3.3:1; the Relationships tab and the signing
// page are greys mapped by role, an accepted letter `ready`, a declined one `problem` and an expired one `attention`; a
// customer statement's debit closing balance is ink and a credit one `attention`, because money held for a customer is
// something to apply or refund; Pause is `attention` and Resume `ready`; a reversed receipt is `problem`. A cancelled
// credit note's badge stays raw, as its own note says.
// 760 → 639 ON 10-12-2026, a client's Compliance tab (GST, TDS and MCA, 31 sites), the firm's MCA screen (30), the CSV import
// dialog (30) and the filing walk-through (30), POST-A-143. A validated return is `working`; the monthly-or-QRMP chip and a
// company's category or form type are categories in one quiet chip; the summary panels and the "download the template" step
// are the brand surface; a credit carried forward is `ready`; the MCA "file" buttons are the `ready` fill, where green-600
// put white at 3.3:1; directors' KYC due is `attention`; an import's new, existing and failed counts are `ready`, `attention`
// and `problem`. The walk-through's DEMO and SPECIMEN badges are the `attention` fill with white, its banner keeps the amber
// it always had through `attention-hover` (the same #FEF3C7) with a solid `attention` rule beneath and its words in ink, and
// "Filing successful" sits on the `ready` surface with the "nothing was sent" lines in `attention`.
// 639 → 518 ON 10-12-2026, a client's Sales tab (29 sites), the firm's Reports page (29), the Home dashboard (27), the
// portal-management screen with the portal's activation page (29) and the calendar (7), POST-A-143. An overdue date is
// `problem`; a sent message `ready`; Send Invoice is the `ready` fill, Send Reminder the `attention` fill and a delete the
// `problem` fill, each with white at 4.5:1 or more; the quiet "Email" and "Resend Invoice" are the brand; the Sales tab's
// cards are outstanding `attention`, issued the `working` ink on the brand surface (the `working` surface, #DBEAFE, is a
// step heavier than its two neighbours and made one total shout) and paid `ready`. A report's totals rows are ink on the quiet grey,
// because revenue and expenses are not states, while net profit is `ready`, net loss `problem` and cash still payable
// `problem`; the compliance legend's dots are the states its badges show. Home's days-left badge and the dots beside the
// upcoming deadlines are a RANKED ladder, so they are the sev ladder from today to later, which moves the one-week step
// from amber to the ladder's orange; the counts' icons are the brand; a task's dot is its state. The portal screen's
// gradient banner is the brand surface, its label the brand at 9.6:1 where blue-500 on blue-50 was about 3.4:1. The
// calendar's six return-type colours stay raw: a return type is no state and no rank, and the palette holds no set of
// category colours yet.
// 518 → 383 ON 10-12-2026, the firm's setup wizard (25 sites), the migration screen (22), the firm's documents (20), the catalogue
// panel (19), time (17), risks (16) and a client's Overview tab (16), POST-A-143. An input in error takes the `problem` edge; the
// wizard's current step, its section icons and its HSN cards are the brand where violet was a colour of its own; the catalogue's
// main and Continue buttons are the brand where emerald was its own accent, a saved toast `ready` and a failed one `problem`; a
// live import and its "Proceed" are the `problem` fill; the timer's Start and its running card are `ready`; "Billable" is a brand
// chip, as a flag and not a state; a document's type is one quiet chip, where eight colours made a capital-gains statement red.
// The risks page's cards are the sev ladder its rows already used (all clear `ok`, low `low`, medium `medium`, high `high`, high
// and critical together `critical`); a register gap is `attention`. The Overview tab's overdue-filings card is `problem` once
// a filing is overdue, as overdue is everywhere else, and its dimension bars take their grade's colour from the health vocabulary, where a ladder of its
// own (80, 60, 40) drew a 78 yellow that the health page calls "Good"; the Python health guard now names that page and refuses the shape.
// 383 → 263 ON 10-12-2026, a client's Purchases tab (15 sites), billing (15), capital work in progress (14), the platform screen (14),
// the client form (13), approvals (13), the journal editor (12), deadlines (12) and the AI assistant (12), POST-A-143. A delete and
// the platform's permanent-delete buttons are the `problem` fill; a saved message is `ready` and a failed one `problem`; a bill read
// by AI is an `attention` chip, as a figure to check; billing's status bar is the four states (draft the strong border, issued
// `working`, overdue `problem`, paid `ready-solid`) and its ageing columns the sev ladder from 31 days on, because they rank how
// late; a project being built is `working` and a capitalised one `ready`; a posted journal is a `ready` chip and a line in error
// takes the `problem` edge; the deadlines counts are their states, with "Pending" the quiet grey because it is no state of its
// own; the AI assistant's mark and its suggestion hover are the brand; the information panels are the brand surface with ink.
// 263 → 158 ON 10-12-2026, the executive dashboard (11 sites), the client instructions (10), the stock count sheet (10), godowns
// and batches (10), the Work page (10), and nine each in the invoice editor, its compliance panel, the client timeline, the
// copilot and a client's Portal and Inventory tabs, POST-A-143. Posting a stock count is the `ready` fill and its result the
// `ready` surface with ink, a line that could not post `problem`; "Save & Send" is the `ready` outline; "Physical count" is the
// quiet brand action, because counting is no state; an unsaved change is an `attention` dot; a timeline's severity dots are the
// states (success `ready-solid`, warning `attention`, critical `problem`); an active portal contact or item is a `ready` chip; a
// godown's "default" is a brand chip, a flag and not a state; the section icons are the brand; a pinned note is `attention`.
// 158 → 25 ON 10-12-2026, the rest of the tree but three places, POST-A-143: the GST rate list's invoice states, a client's
// Knowledge and Documents tabs, the invoice view drawer, the knowledge base, the confirm dialog, the picker, unbilled work, the
// HSN lookup, the task form, the sign-in, sign-up and password pages, search, the e-invoice list, the account menu and the
// rest of the tail, 35 files and 133 sites in all. An invoice's states are the state set, and a cancelled one `done`, as a cancelled bill is on its
// drawer; a confirm button that destroys is the `problem` fill; a code's kind (HSN or SAC) and a document's version are quiet or
// brand chips, a category and a flag and not states; a sign-up or reset that worked is `ready` and one that failed `problem`;
// the dark account menu's role line and sign-out are white at 70% on the navy, where slate-500 was under 3:1. What is left is
// argued entry by entry: the calendar's 21 (six return-type colours, a category set the palette does not have, waiting for the
// owner's choice), the AIS screen's `explained` (2) and the sales credit note's `cancelled` (2), each with its reason beside it.
// 25 → 0 ON 10-12-2026, the calendar, POST-A-143, by the owner's choice (option B of three shown as pictures): a return's type is
// written on its chip in a short tag (GST, IT, TDS, MCA, PAY, Other) and takes no colour, because a type is a category and not a
// state; the chip's colour is its state (`problem` overdue, `attention` due within a week, the strong border to do, faded with a
// tick when every client has filed). Each type had a colour of its own, and GST's was the overdue red. And the last 4: the AIS
// screen's `explained` and the sales credit note's `cancelled` are `done`, settled and kept for the record, the way a cancelled
// invoice and bill already were (the note's red-600 on red-100 was under 4.5:1 and read as an error); a cancelled purchase and a
// cancelled IRN, drawn `problem`, follow them. ZERO: a named palette step is now a regression with nothing to argue it.
const NAMED_COLOUR_BUDGET = 0;
// 3,712 → 3,585 ON 28-10-2026. NINE OF THE 127 ARE THE CONVERSION AND 118 WERE SLACK. The `waiting` state (POST-A-137) took the
// five purple "waiting on somebody outside the firm" sites onto tokens (3,594 → 3,585, measured on the same tree before and after),
// and the budget is set to what is actually there, which is what the paragraph below it says every change does: the tree had
// fallen to 3,594 with the number still at 3,712, a slack that would have let a hundred raw colours in without a red.
// ⚠️ 3,833 → 3,712 IS A FALL OF 121 AND TWO MOVEMENTS OF DIFFERENT KINDS. The
// eleven families added above brought 216 previously-uncounted sites IN
// (3,833 → 4,049 on the same tree), and two module conversions took 337 out.
// Read as one number it looks like ordinary progress; it is not, and the
// direction that matters is that the count can now MOVE when somebody writes
// a purple chip. This is the first figure in this file's history measured
// over the whole palette.
// 4,043 → 3,972 across the tracks that landed on 25-09, then 3,972 → 3,833 on
// the invisible-divider sweep: 129 `border-gray-50` / `border-gray-100` /
// `divide-gray-*` edges in 50 files, 3 quiet row cards in the ownership map,
// and 4 `border-slate-100` the sweep only found because
// `a-divider-you-cannot-see-is-not-a-divider.test.ts` states the rule as a
// CONTRAST rather than as a list of spellings. That guard owns the divider
// half of this population now; this budget keeps counting it, which is the
// point — two guards over one population must not disagree about its size.
// 4,373 → 4,043 on 24-09-2026: the income-tax module converted by ROLE (202
// sites, 8 files), `StatCard` converted and its dead `gradient` prop deleted,
// and `text-red-500` swept app-wide (101 sites, 66 files) because it was one
// role — problem — wearing a value that fails WCAG 1.4.3 at 3.76:1, on the
// glyph that is the only indication a field is mandatory.
//
// ⚠️ SIX SITES WENT BACK, AND THE NUMBER IS 4,043 RATHER THAN 4,037 BECAUSE OF
// THEM. A module sweep can REVERSE a recorded decision as easily as it
// continues one, and this one did, twice: four inline links became brand navy
// although 1.3d deliberately left `text-blue-*` links alone ("a link in
// #182350 reads as body text" — measurably so beside `ps.ink` #0D1635, and the
// app-wide convention is still `text-blue-600` at 64 sites), and the AIS
// badge's `explained` branch became a brand chip although the palette says in
// its own words that a status rendered in the brand has spent the product's
// one loud colour on a state. `explained` needs a word the set does not have —
// settled by a human explanation, as distinct from `ready` ("Agreed", the
// figures match) and from `done`, whose surface and ink are within a shade of
// the `ps-muted`/`ps-label` pair the "Not reviewed" branch uses, so *settled*
// and *nobody looked* would render alike. Left raw, the way 1.3c left
// `waiting_client` and `queued`. (`waiting_client` has had its own token since 28-10-2026,
// POST-A-137; `queued` is still raw because it is used in one place.)
// 392 → 289 on 24-09-2026, the auth family converted (see above). Lowered to
// what is actually there each time, because a budget with slack in it is a
// budget that permits a regression.
//
// ⚠️ THE 289 WAS NOT 277, AND THE 12 WERE A FINDING. `PX_TEXT` matches a
// DECIMAL (`\d+(\.\d+)?px`) and the census everyone had been quoting —
// including THE-PLAN's own DONE WHEN — greps `text-\[[0-9]+px\]`, which does
// not. So thirteen `text-[12.5px]` were invisible to every count taken so far,
// and twelve were in ONE family: `ActivityRail` and the seven panels of
// `ContextPanel`, the navigation chrome on every screen in the product. A HALF
// PIXEL is not a step of any scale — it is what you write when you are nudging
// one label against another. THE-PLAN's metric was corrected to this regex:
// a metric and the guard that enforces it must count the same population,
// which this file's own history already records going wrong once.
//
// 289 → 277, that family converted to `text-xs`. It shows on 90 of the 160
// routes, which is what a shell change means, and the walk was run before and
// after on all of them: the rail and the context panel come out a shade
// tighter (Tailwind's 16px leading in place of the ~19px these inherited) and
// nothing else moves.
//
// 277 → 187, PAYROLL — 90 sites in five files, the largest module left. Same
// mapping as the auth family (12→xs, 13 and 14→sm), plus two one-offs decided
// per site rather than by rounding: the page's `text-[15px]` h1 goes UP to
// `text-base`, because `text-sm` would make the heading the same size as the
// body under it; and the one `text-[9px]` chip takes `text-3xs`, the smallest
// step there is, on T3-a's recorded decision that 9px gets no name of its own.
//
// ⚠️ ONLY ONE OF THE 160 ROUTES MOVED, AND THAT IS A LIMIT OF THE WALK RATHER
// THAN OF THE CHANGE. 71 of the 90 sites are inside `EmployeeDrawer`,
// `StatutoryHandoff` and `ApplyStructureModal`, which open on a click and on
// data; the walk renders with neither. What the walk DID confirm is the
// negative: 159 routes byte-identical, so nothing leaked out of the module.
//
// **187 → 0 on 24-09-2026. D12 IS DONE AND THE BUDGET IS NOW A BAN.** The tail
// was 54 files with nothing left to group: 113 × 12px, 35 × 13px, 29 × 9px,
// 4 × 18px, 3 × 14px, 2 × 15px and the dashboard's one 22px greeting. The 29
// nine-pixel sites — chips, badges and micro-labels — take `text-3xs` (10px)
// rather than a token of their own, because naming 9px is the one thing T3-a
// decided against and it gave the reason: below that the remaining steps stop
// being distinguishable. The two 15px modal titles go UP to `text-base` for
// the payroll h1's reason.
//
// 149 of the 160 routes moved, which is what "the tail" means, and the eleven
// that did not are the ones with no arbitrary size left to convert. The
// biggest movers were read: the dashboard (greeting 22→20, card headings and
// deadline names 13→14, so the names read more clearly against their dates)
// and `/practice/compliance` (labels a shade larger, everything shifted a few
// pixels up, layout unchanged). Nothing needed a hand-set `leading-*`.
//
// A ZERO BUDGET IS A DIFFERENT THING FROM A SMALL ONE: there is no longer a
// number to raise. If a size is genuinely needed that the scale does not
// carry, the answer is a token in `tailwind.config.ts` with the reason beside
// it — which is how `3xs` and `2xs` came to exist — not an arbitrary value
// and a bigger budget here.
const PX_TEXT_BUDGET = 0;

// ── THE SECOND WAY TO WRITE A COLOUR, WHICH THIS FILE COULD NOT SEE ─────────
//
// `HEX_CLASS` matches a Tailwind ARBITRARY VALUE — `border-[#E2E8F0]`. A hex in
// a `style={{ backgroundColor: "#182350" }}`, an SVG `stroke=`, a prop default
// or a chart palette is the same defect and matched nothing, so a file could
// hold thirty raw colours and pass a guard whose own name is "a colour comes
// from the token file". Measured on 19 Sep 2026: 46 of them once comments and the
// allowlist below are taken out, in 3 files.
//
// FOUR OF THOSE FILES ARE LEGITIMATE and are allowlisted with their reason
// rather than counted, because a budget that includes sites nobody should ever
// convert never reaches nil and stops meaning anything:
//
//   app/global-error.tsx    the ROOT error boundary. It renders when the app
//                           itself failed, which may be before the stylesheet
//                           loaded, so a Tailwind class cannot be relied on.
//   app/layout.tsx          <meta name="theme-color"> takes no class.
//   components/LogoIcon.tsx the brand mark's own SVG.
//   app/settings/branding/  a colour PICKER — hex is its data, not its style.
//   app/sign/page.tsx       a print stylesheet injected as a string.
//
// The rest — the executive dashboard, copilot and workflows — thread colours
// through `style={{}}` and prop defaults, and every one of them maps to a token
// or a Tailwind palette class. Converting them is per-component work on three
// screens and it is what lowers this budget.
//
// ── 24 SEPTEMBER 2026: 46 → 0, AND WHAT MADE IT POSSIBLE ────────────────────
// The sentence above — "have no token to use" — was true and was the whole
// defect. `tailwind.config.ts` is a Tailwind config, so what it declares
// reaches a class and nothing else; a `style={{}}`, an SVG `stroke=` and a prop
// default had nothing to reach for, which is why three screens still held 46
// literals and one of them coloured an inactive icon **#94A3B8**, the very
// value this file records `ps.hint` moving OFF at 2.56:1.
//
// `lib/design/tokens.ts` is the token to use, pinned to the config in both
// directions by `one-palette-and-the-browser-reads-it.test.ts`. The three
// screens now import it and the counted population is nil.
const RAW_HEX = /#[0-9a-fA-F]{6}\b/g;
const HEX_OUTSIDE_A_CLASS_BUDGET = 0;
const HEX_LITERAL_IS_THE_POINT = [
  "app/global-error.tsx",
  "app/layout.tsx",
  "components/LogoIcon.tsx",
  "app/settings/branding/page.tsx",
  "app/sign/page.tsx",
  // The palette module itself. Hex is its DATA, the same exemption the colour
  // picker has — it is the one file whose job is to hold these values, and the
  // guard that checks it is a different one: every value here must equal what
  // `tailwind.config.ts` declares at its named path, asserted both ways.
  "lib/design/tokens.ts",
];

test("a colour is not written as a raw hex anywhere else either", () => {
  const byFile = new Map<string, number>();
  let total = 0;
  for (const { file, body } of BODIES) {
    if (HEX_LITERAL_IS_THE_POINT.some((a) => file.replace(/\\/g, "/").endsWith(a))) continue;
    // COMMENTS FIRST. `skeleton.tsx` documents its own palette in prose —
    // "slate: #F1F5F9 blocks, #E2E8F0 borders" — and counting that as a raw
    // colour puts a file in the worst list for explaining itself. Three of the
    // first draft's 50 were exactly that. Then strip the arbitrary-value
    // classes, because those are the budget above's population and counting
    // them twice would make one fix move two numbers.
    const src = body.replace(/\/\*[\s\S]*?\*\//g, " ").replace(/^\s*\/\/.*$/gm, " ");
    const n = (src.replace(HEX_CLASS, " ").match(RAW_HEX) ?? []).length;
    if (n) { byFile.set(file, n); total += n; }
  }
  const worst = [...byFile.entries()].sort((a, b) => b[1] - a[1]).slice(0, 6);
  assert.ok(
    total <= HEX_OUTSIDE_A_CLASS_BUDGET,
    `${total} raw hex colours outside a Tailwind class, budget ` +
      `${HEX_OUTSIDE_A_CLASS_BUDGET}. A style={{}} or an SVG attr is the same ` +
      `literal as border-[#…] and drifts the same way — #182350 IS brand and ` +
      `#DC2626 IS red-600, so both have a name.\n  worst: ` +
      worst.map(([f, n]) => `${f} (${n})`).join("\n         "),
  );
  // THE VACUITY FLOOR MOVED RATHER THAN BEING DELETED. It used to read
  // `total >= 1` — "a budget nothing can reach passes for ever" — which was
  // right while the budget was 46 and becomes self-contradictory at 0: the
  // assertion the ratchet exists to reach would fail the moment it was reached.
  //
  // The property it was protecting is that the PROBE still works — that
  // RAW_HEX still matches and the file walk still reads bodies — and the test
  // below already proves exactly that, on the allowlisted files, which hold a
  // literal by construction and always will. So the floor lives there now, and
  // deleting that test silently un-guards this one.
});

test("the allowlist names files that exist and still hold a literal", () => {
  // An allowlist entry for a file that moved, or that no longer has a hex in
  // it, is an exemption nobody is using and a reason nobody can check.
  for (const rel of HEX_LITERAL_IS_THE_POINT) {
    const hit = BODIES.find(({ file }) => file.replace(/\\/g, "/").endsWith(rel));
    assert.ok(hit, `${rel} is allowlisted and does not exist`);
    assert.ok(RAW_HEX.test(hit!.body.replace(HEX_CLASS, " ")),
      `${rel} is allowlisted and holds no raw hex — drop the exemption`);
    RAW_HEX.lastIndex = 0;
  }
});

test("a colour is not written as a raw hex class", () => {
  const { total, byFile } = count(HEX_CLASS);
  const worst = [...byFile.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
  assert.ok(
    total <= HEX_BUDGET,
    `${total} raw hex colour classes, budget ${HEX_BUDGET}. A literal cannot ` +
      `be fixed centrally — when #94A3B8 turned out to render at 2.56:1 the ` +
      `token moved and 1,567 sites did not. Use a token from ` +
      `tailwind.config.ts, and if none fits, add one there.\n  worst: ` +
      worst.map(([f, n]) => `${f} (${n})`).join("\n         "),
  );
});

test("a colour is not written as a named Tailwind palette step", () => {
  const { total, byFile } = count(NAMED_COLOUR);
  const worst = [...byFile.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
  assert.ok(
    total <= NAMED_COLOUR_BUDGET,
    `${total} named palette colours, budget ${NAMED_COLOUR_BUDGET}. This is a ` +
      `RATCHET: it may only come down. If a module was converted, lower the ` +
      `budget in the same commit; if a screen needs a palette step that no ` +
      `token names, say which in the commit message and why the token set is ` +
      `wrong.\nWorst files:\n  ` +
      worst.map(([f, n]) => `${n}  ${f}`).join("\n  "),
  );
});

test("a font size is not written as an arbitrary pixel value", () => {
  const { total, byFile } = count(PX_TEXT);
  const worst = [...byFile.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
  assert.ok(
    total <= PX_TEXT_BUDGET,
    `${total} arbitrary font sizes, and the budget is ${PX_TEXT_BUDGET}: the ` +
      `scale carries every size this product uses. It reaches below ` +
      `Tailwind's smallest — text-3xs is 10px, text-2xs is 11px — and if a ` +
      `step is genuinely missing, add a token in tailwind.config.ts with the ` +
      `reason, do not raise this number.\n  worst: ` +
      worst.map(([f, n]) => `${f} (${n})`).join("\n         "),
  );
});

test("a Tailwind class name is never built by interpolation", () => {
  // The utility prefixes that carry a value Tailwind has to have SEEN. A
  // template hole after one of them is a class that exists only at runtime.
  // THE PREFIX LIST IS DELIBERATELY NARROW. `to-${…}` is a gradient stop AND
  // the middle of `cash-flow-${a}-to-${b}.csv`; `p-`, `m-`, `w-`, `z-` are a
  // single letter before a hyphen and match prose constantly. A guard that
  // cries wolf is a guard somebody deletes, so this matches only prefixes that
  // are not words: the ones that actually carry a colour, a size or a span.
  // A gradient built by interpolation escapes it, and that is the trade — the
  // measured failures here are all colour.
  const BUILT =
    /\b(?:text|bg|border|ring|fill|stroke|divide|shadow|outline|decoration|accent|placeholder|rounded|grid-cols|col-span|row-span|opacity)-\$\{/;
  const offenders: string[] = [];
  for (const { file, body } of BODIES) {
    // Strip block and line comments first: BankBook.tsx states this very rule
    // in prose and quotes the shape it forbids, and a guard that fails on the
    // documentation of its own rule is a guard nobody keeps.
    const code = body
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .replace(/(^|[^:])\/\/[^\n]*/g, "$1");
    for (const [i, line] of code.split("\n").entries()) {
      if (BUILT.test(line)) offenders.push(`${file}:${i + 1}  ${line.trim().slice(0, 120)}`);
    }
  }
  assert.deepEqual(
    offenders,
    [],
    `A Tailwind class built by interpolation never reaches the stylesheet — ` +
      `Tailwind scans source text, so the utility is simply absent and the ` +
      `element renders unstyled. Spell each value out and pick between them ` +
      `(components/banking/BankBook.tsx's ALIGN map is the shape).\n  ` +
      offenders.join("\n  "),
  );
});

// ─────────────────────────────────────────────────────────────────────────────
// AND THE TOKEN A SCREEN READS HAS TO BE LEGIBLE
// ─────────────────────────────────────────────────────────────────────────────
// The whole point of migrating 10,030 literals onto the tokens is that a
// colour can then be fixed in ONE place. That cuts both ways: it can also be
// BROKEN in one place, and `ps.hint` spent the product's whole life at
// #94A3B8 — 2.56:1 on white — without anything noticing. Reverting it is a
// one-character edit that no test caught until this one.
//
// WCAG 2.1 SC 1.4.3 wants 4.5:1 for body text. Measured against the two
// grounds a token is actually rendered on: `ps.surface` (#FFFFFF) and the
// application background `ps.bg` (#F8FAFC).
const INK = {
  ink:   "#0D1635",
  body:  "#334155",
  label: "#475569",
  hint:  "#64748B",
  // `disabled` is DELIBERATELY not here. WCAG 1.4.3 exempts text in an
  // inactive control, and darkening it would stop it reading as inactive,
  // which is the one thing that token has to say.
};
const GROUNDS = { "ps.surface": "#FFFFFF", "ps.bg": "#F8FAFC" };

function luminance(hex: string): number {
  const c = hex.replace("#", "");
  const chan = [0, 2, 4].map((i) => {
    const v = parseInt(c.slice(i, i + 2), 16) / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * chan[0] + 0.7152 * chan[1] + 0.0722 * chan[2];
}
function ratio(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

const CONFIG = readFileSync("tailwind.config.ts", "utf8");

/** The value the CONFIG holds for an ink step, not a copy of it. A guard that
 *  reads its own table is the Schedule III caption mistake — it passes
 *  whenever both drift together, which is exactly when it is needed. */
function liveInk(name: string): string {
  const m = new RegExp(`\\b${name}:\\s*"(#[0-9A-Fa-f]{6})"`).exec(CONFIG);
  assert.ok(m, `ps.${name} is not declared in tailwind.config.ts any more`);
  return m![1].toUpperCase();
}

test("the ink values recorded here are still the ones the config holds", () => {
  // Its own test, so a moved value fails HERE and does not mask the contrast
  // or ordering checks below — which is what happened the first time this was
  // negative-controlled: collapsing two steps tripped the equality assertion
  // inside the contrast test and the ordering test never ran.
  for (const [name, expected] of Object.entries(INK)) {
    assert.equal(
      liveInk(name), expected.toUpperCase(),
      `ps.${name} moved to ${liveInk(name)}. If that is deliberate, update ` +
        `this table AND say in the token file why — every screen reads it.`,
    );
  }
});

test("every ink token is legible on both grounds", () => {
  const failures: string[] = [];
  for (const name of Object.keys(INK)) {
    const live = liveInk(name);
    for (const [ground, bg] of Object.entries(GROUNDS)) {
      const r = ratio(live, bg);
      if (r < 4.5) failures.push(`ps.${name} ${live} on ${ground} ${bg} = ${r.toFixed(2)}:1`);
    }
  }
  assert.deepEqual(
    failures, [],
    `An ink token below WCAG 1.4.3's 4.5:1. The product writes most of its ` +
      `text at 10px and 11px, so this is not a marginal call.\n  ` +
      failures.join("\n  "),
  );
});

test("the ink scale still has four distinguishable steps", () => {
  // Each step must be visibly darker than the one below it. The four exist so
  // an interactive muted text can darken ONE step on hover and still move —
  // 95 sites in the app take exactly that step. Collapsing two of them makes
  // those hovers silently do nothing, which no screenshot would show.
  const order = ["hint", "label", "body", "ink"];
  for (let i = 1; i < order.length; i++) {
    const lighter = luminance(liveInk(order[i - 1]));
    const darker = luminance(liveInk(order[i]));
    assert.ok(
      darker < lighter,
      `ps.${order[i]} is not darker than ps.${order[i - 1]} — the scale has ` +
        `stopped being a scale and every hover between them is now inert.`,
    );
  }
});

test("the scale reaches below Tailwind's smallest size", () => {
  // 1,860 sites write `text-[10px]` or `text-[11px]`, and T4's job is to
  // rename them. Both steps have to exist for that, and both must stay BARE —
  // a font size and no line-height, which is what `text-[10px]` already emits.
  // Tailwind's tuple form would pin a leading too, and a site nested inside
  // `text-sm` inherits 20px rather than 1.5 × 10px, so pinning one silently
  // changes the rendering of an unknown share of those 1,860 places.
  for (const [name, px] of [["3xs", "10px"], ["2xs", "11px"]]) {
    assert.match(
      CONFIG, new RegExp(`"${name}":\\s*"${px}"`),
      `fontSize.${name} (${px}) is gone from tailwind.config.ts. Without it ` +
        `there is nothing for the arbitrary sizes to be renamed TO, and the ` +
        `budget above can only ever hold — never come down.`,
    );
  }
});

// ─────────────────────────────────────────────────────────────────────────────
// A HOVER HAS TO GO SOMEWHERE
// ─────────────────────────────────────────────────────────────────────────────
// THIS RULE WAS LEARNED BY BREAKING IT. Migrating 10,030 literals onto the
// tokens collapses several spellings onto one name — which is the point — and
// where a hover pair used TWO spellings of one role, both sides land on the
// same token and the hover silently stops doing anything. `#0F172A` and
// `#1E293B` both resolve to the near-black ink, so five dark buttons written
// `bg-[#0F172A] hover:bg-[#1E293B]` came out `bg-brand-dark
// hover:bg-brand-dark` and no longer lightened under the cursor.
//
// The pre-migration check that missed it looked only at `text-` pairs. Three
// more were found by this rule and turned out to PRE-DATE the migration
// entirely — `text-red-600 hover:text-red-600` and friends, dead hovers
// nobody had noticed.
//
// An OPACITY MODIFIER counts as movement: `text-brand hover:text-brand/70` is
// a real hover and the seven sites writing it are correct. The token compared
// therefore includes any `/NN`.
test("no hover lands on the colour it started from", () => {
  const TOKEN = String.raw`([a-z0-9-]+(?:/\d+)?)`;
  const collapsed: string[] = [];
  for (const { file, body } of BODIES) {
    for (const m of body.matchAll(/"[^"]*"/g)) {
      const seg = m[0];
      for (const h of seg.matchAll(new RegExp(`hover:(bg|text|border)-${TOKEN}`, "g"))) {
        const [whole, prop, token] = h;
        const rest = seg.split(whole).join(" ");
        const base = new RegExp(`(?<![\\w:-])${prop}-${token.replace("/", "\\/")}(?![\\w/-])`);
        if (base.test(rest)) collapsed.push(`${file}  ${prop}-${token}`);
      }
    }
  }
  assert.deepEqual(
    [...new Set(collapsed)], [],
    `A hover that resolves to the colour beside it does nothing, and looks ` +
      `exactly like one that works. Pick the step above or below it in the ` +
      `scale.\n  ` + [...new Set(collapsed)].join("\n  "),
  );
});

test("the guards are not vacuous", () => {
  // Each of the three greps must be able to SEE something. A regex that
  // matches nothing passes every budget for ever, which is how a guard quietly
  // stops guarding — this file's own history in CLAUDE.md records four of them.
  assert.ok(FILES.length > 400, `only ${FILES.length} source files scanned`);
  // NOT "the codebase still has some" — that assertion goes vacuous on the
  // day the migration finishes, which is the day the guard matters most.
  // Assert the REGEX works, on a string written here.
  assert.ok(HEX_CLASS.test("border-[#E2E8F0]"), "the hex regex is inert");
  HEX_CLASS.lastIndex = 0;
  assert.ok(PX_TEXT.test("text-[13px]"), "the font-size regex is inert");
  PX_TEXT.lastIndex = 0;
  // And the interpolation regex must match a known-bad line when given one.
  const BUILT =
    /\b(?:text|bg|border)-\$\{/;
  assert.ok(BUILT.test('className={`text-${color}-600`}'), "the interpolation regex is inert");
  // The collapsed-hover rule, on a string written here rather than on the
  // tree — which is clean, so a grep over it proves nothing.
  const probe = '"bg-brand-dark text-white hover:bg-brand-dark"';
  assert.match(probe, /hover:(bg|text|border)-([a-z0-9-]+)/, "the hover regex is inert");
});

// ── A COLOUR THAT MEANS SOMETHING MUST NOT MEAN THE OTHER THING ─────────────
//
// This file's own `money` tokens carry the rule in their comment: "Money
// DIRECTION is its own axis and gets its own tokens, so a figure's colour never
// accidentally says a CA has work to do." That was written about one direction
// of the confusion — a withdrawal painted as a problem. The OTHER direction is
// the same defect and was live: `app/team/page.tsx` painted three error bands
// in `text-money-out` and two READY states (a permission the role is allowed to
// reach, and an Active member chip) in `text-money-in` — a screen with no money
// on it at all, reaching for the money tokens because they were a red and a
// green. An error rendered in the debit colour is exactly what these two axes
// exist to keep apart.
//
// WHAT MAKES IT CHECKABLE IS `role="alert"`. Everywhere else, whether an
// element is a status or a decoration is a judgement and not a regex — T4-b's
// whole difficulty. But an element that declares itself an alert has ANSWERED
// that question, out loud, to a screen reader. So the rule below is asked only
// of those, and it is exact rather than approximate.

/** `role="alert"` and the two lines under it — the band, its icon and its
 *  text. Anything deeper is a judgement again. */
function alertWindows(body: string): string[] {
  const lines = body.split("\n");
  const out: string[] = [];
  lines.forEach((l, i) => {
    if (l.includes('role="alert"')) out.push(lines.slice(i, i + 4).join("\n"));
  });
  return out;
}

const MONEY = /\b(text|bg|border|ring|fill|stroke)-money-(in|out|negative)\b/;
const RAW_STATUS = /\b(text|bg|border)-(red|amber|green|emerald|rose)-\d{2,3}\b/g;

test("a money-direction colour is never a status", () => {
  const offenders: string[] = [];
  for (const { file, body } of BODIES) {
    for (const w of alertWindows(body)) {
      if (MONEY.test(w)) offenders.push(file);
    }
  }
  assert.deepEqual([...new Set(offenders)], [],
    "an element that declares itself an alert is painted in a money-direction " +
    "token. `money.in`/`money.out` label which way an AMOUNT moved; a failure " +
    "is `state.problem`. See the `money` block in tailwind.config.ts.");
});

test("money direction is used where money has a direction", () => {
  // A location rule stands in for a meaning rule, and the budget is the honest
  // part: these are the banking module and the accounting statements, which is
  // where an amount has a direction. If another module genuinely shows a debit or a
  // credit, add it here WITH THE REASON rather than raising a number.
  const WHERE_MONEY_MOVES = [
    "components/banking/",
    // A client's Accounting screens (10-12-2026, POST-A-143): revenue against expenses on the summary cards, a net
    // profit or a net loss, and the cash flow statement, whose whole point is the direction of each line.
    "app/clients/[id]/accounting/page.tsx",
    // The client's statements and its ledger, moved out of that page unchanged on 11-12-2026 (IST) when every report moved to
    // Reports: a statement's lines and a ledger's debits and credits have a direction.
    "components/accounting/books/",
    "components/accounting/CashFlowSectionBlock.tsx",
    // The cash flow statement's matrix, moved out of that page unchanged by POST-A-678: an inflow and an outflow per line.
    "components/accounting/CashFlowMatrixTable.tsx",
    // An exchange revaluation's gain or loss on a foreign-currency balance: a movement of value, never a state.
    "components/accounting/FxRevaluationPanel.tsx",
    // The same client's foreign-currency reports (realised and unrealised gain or loss), moved from the Accounting
    // screen to its Reports page by POST-A-680 with the colours they had there.
    "components/reports/ClientFxReports.tsx",
    // The firm's budget against actuals (actual revenue, actual expenses, a budgeted or actual profit or loss) and the Schedule III
    // statement's profit before tax.
    "components/accounting/BudgetVsActuals.tsx",
    "components/accounting/ScheduleIIIStatements.tsx",
    // A payroll register (10-12-2026, POST-A-143): what is deducted leaves the employee's gross pay and the net is what reaches
    // them, the two directions of one salary, on the firm's registers and statutory summary and on a client's Payroll tab.
    "app/payroll/reports/page.tsx",
    "app/payroll/statutory/page.tsx",
    "app/payroll/page.tsx",
    "components/payroll/RunsTab.tsx",
    "components/payroll/ReportsTab.tsx",
  ];
  const stray = BODIES
    .filter(({ file }) => !WHERE_MONEY_MOVES.some((p) => file.includes(p)))
    .filter(({ body }) => MONEY.test(body))
    .map(({ file }) => file);
  assert.deepEqual(stray, [],
    "a money-direction token outside the module where money has a direction. " +
    "If this is a STATUS, use `state.*`; if it really is an amount, add the " +
    "path to WHERE_MONEY_MOVES with the reason.");
  // Not vacuous: the tokens are in real use inside that module.
  const inside = BODIES.filter(({ file, body }) =>
    WHERE_MONEY_MOVES.some((p) => file.includes(p)) && MONEY.test(body));
  assert.ok(inside.length >= 5,
    `only ${inside.length} banking files use a money token — the scan is wrong`);
});

test("an element that declares itself an alert carries no raw status colour", () => {
  // The inverse of the rule above, and the reason the conversion was possible
  // at all: `role="alert"` is the one place a scan can be certain the colour
  // is saying something rather than decorating. 59 lines across 29 files were
  // `text-red-600`, `bg-red-100` and `border-red-100` on bands whose SURFACE
  // was already `state.problem-surface` — half-converted, so one error band
  // was two different reds.
  //
  // AND IT IS AN ACCESSIBILITY FIX, WHICH IS NOT WHAT IT LOOKED LIKE. Measured
  // against `state.problem-surface` (#FEF2F2), the surface these bands already
  // used:
  //
  //     text-red-500  #EF4444   3.44:1   FAILS WCAG 1.4.3 (4.5:1)
  //     text-red-600  #DC2626   4.41:1   FAILS, just
  //     state.problem #B91C1C   5.91:1   passes
  //
  // So thirteen `text-red-600` and two `text-red-500` sites were error text —
  // the one message a reader has to read — below the contrast floor, on a
  // surface that was already the token's. One site went the other way and is
  // recorded rather than argued away: `text-red-800` was 7.60:1 and is now
  // 5.91:1, still passing, and one vocabulary is worth the step.
  //
  // ⚠️ AND THE WALK CANNOT SEE ANY OF THIS. An alert band renders only when
  // something has failed, and the smoke walk renders with no data and no
  // errors: 159 of 160 routes came back byte-identical. The verification here
  // is the contrast arithmetic above and the three negative controls below,
  // not a photograph — said plainly, because "no visual diff" would read as
  // evidence when it is the absence of it.
  //
  // ONE PAIR IS EXEMPT AND IT IS THE PAIR, NOT EITHER HALF. A dismiss ✕ is
  // `text-red-400 hover:text-red-600`: no token is light enough for the
  // resting step, and converting only the hover leaves a control that changes
  // HUE under the cursor rather than darkening. So the skip matches the exact
  // pair — a lone `text-red-400` on an alert still fails, which is the case
  // this carve-out must not quietly cover.
  const DISMISS_PAIR = /text-red-400\s+hover:text-red-600/;
  const offenders: string[] = [];
  for (const { file, body } of BODIES) {
    const code = body.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/[^\n]*/g, "$1");
    for (const w of alertWindows(code)) {
      const rest = w.replace(DISMISS_PAIR, " ");
      for (const hit of rest.match(RAW_STATUS) ?? []) offenders.push(`${file}: ${hit}`);
    }
  }
  assert.deepEqual(offenders, [],
    "a raw status colour inside an element that announces itself as an alert. " +
    "Use state.problem / state.problem-surface / state.problem-border.");
});

// ── THE SURFACE FOLLOWS THE INK ─────────────────────────────────────────────
//
// T4-b's difficulty is that whether a colour is a STATUS or a decoration is a
// judgement per site. `role="alert"` was the first place that judgement had
// already been made out loud (the rule above). This is the second, and it is
// bigger: **181 class-lists carried `text-state-*` beside a raw Tailwind
// surface** — `bg-red-100 text-state-problem`, `bg-amber-100
// text-state-attention` — because the hex sweep tokenised the INK and left the
// SURFACE where it was. The ink has already declared which of the four states
// this element is in, so the surface is not a judgement any more: it is
// determined by the ink sitting next to it.
//
// It was not cosmetic. The same filing status came out on two different
// grounds across the product — `Filed` was `bg-green-100 text-green-700` on
// the GST and MCA tabs and `bg-emerald-100 text-emerald-700` on GSTR-1 and
// GSTR-3B — and `Overdue` wore three different reds.
//
// WHAT COUNTS AS ONE CLASS-LIST is the whole difficulty of scanning this. A
// ternary — `ok ? "bg-green-50 text-green-700" : "bg-red-100
// text-state-problem"` — is TWO class-lists, and a scan that reads the
// template literal as one unit reports the green branch against the red
// branch's ink. The first version of this scan produced 24 such phantoms. So
// the leaves are: each quoted string, and each static run of a template
// literal between `${` and `}`.

/** The leaf class-lists in one line: quoted strings, and the static runs of a
 *  template literal with its `${...}` holes removed. A ternary's two branches
 *  are two leaves, which is the point. */
function classLeaves(line: string): string[] {
  const out: string[] = [];
  for (const m of line.matchAll(/"([^"\n]*)"|'([^'\n]*)'/g)) out.push(m[1] ?? m[2] ?? "");
  for (const m of line.matchAll(/`([^`\n]*)`/g)) {
    const inner = (m[1] ?? "").replace(/"[^"]*"|'[^']*'/g, " ");
    for (const chunk of inner.split(/\$\{|\}/)) out.push(chunk);
  }
  return out;
}

const PALETTE =
  "red|amber|green|emerald|yellow|orange|rose|blue|gray|slate|indigo|purple|" +
  "violet|teal|cyan|sky|lime|pink|fuchsia|stone|zinc|neutral";
const STATE_INK = /\btext-(?:state|sev)-([a-z]+)\b/;
const RAW_SURFACE = new RegExp(String.raw`\b(bg|border|ring|divide)-(${PALETTE})-\d{2,3}\b`, "g");
/** Which palette hues ARE that state's own. A `problem` ink on a green surface
 *  is a different kind of wrong from a `problem` ink on red-100, and only the
 *  second is this rule's to fix — so the families are named rather than the
 *  rule saying "any surface". */
const OWN_HUES: Record<string, RegExp> = {
  problem: /^red$/, attention: /^amber$/, ready: /^(emerald|green)$/, done: /^(slate|gray)$/,
  /* `working` is the fifth state (G1) — the blue every screen reached for
     when none of the four fitted. Its own hues are the three the product was
     already writing for "somebody is on it". */
  working: /^(blue|sky|indigo)$/,
  /* `waiting` is the sixth (POST-A-137): somebody OUTSIDE the firm has the ball. It is the purple the task board, the work list,
     a client's tasks and the dashboard were each writing for it. Purple is also used for other things (an entity type, a role, a
     filing kind) and none of those sits beside a `waiting` ink, so the family is claimed only here. */
  waiting: /^(purple|violet)$/,
  /* And the severity LADDER, whose steps are ranked rather than exclusive.
     `ok` and `critical` share their values with `ready` and `problem`, so
     they share their hues too. */
  ok: /^(emerald|green)$/, low: /^(blue|sky)$/, medium: /^(amber|yellow)$/,
  high: /^orange$/, critical: /^(red|rose)$/,
};

test("a surface beside a state ink comes from that state", () => {
  const offenders: string[] = [];
  for (const { file, body } of BODIES) {
    for (const line of body.split("\n")) {
      for (const leaf of classLeaves(line)) {
        const ink = STATE_INK.exec(leaf);
        if (!ink || !OWN_HUES[ink[1]]) continue;
        RAW_SURFACE.lastIndex = 0;
        for (const s of leaf.matchAll(RAW_SURFACE)) {
          if (OWN_HUES[ink[1]].test(s[2])) offenders.push(`${file}: ${s[0]} beside ${ink[0]}`);
        }
      }
    }
  }
  assert.deepEqual([...new Set(offenders)], [],
    "a raw palette surface sits beside a state ink that has already said what " +
      "this element is. Use `bg-state-<state>-surface` / " +
      "`border-state-<state>-border`, or `-hover` for a hover fill.\n  " +
      [...new Set(offenders)].join("\n  "));
});

// ── A MONEY TOKEN IS INK IN A CELL, NEVER A PILL ────────────────────────────
//
// The rule above this one — "a money-direction colour is never a status" —
// is asked only of `role="alert"`, and the one below it exempts
// `components/banking/` because that is where an amount genuinely has a
// direction. Between them they left ELEVEN sites uncovered, every one of them
// the defect both rules exist to stop: a `posted` chip, a `completed` chip, an
// "in force" chip, two "✓ the balances agree" notices and a "this mapping
// disagrees" band, all painted `text-money-in` / `text-money-out` because
// those were a green and a red to hand. The carve-out that made the location
// rule safe is exactly what hid them.
//
// What tells the two apart with no judgement: an AMOUNT is ink in a table
// cell and carries no background of its own. Give it a fill and it has become
// a chip or a band, which is a state.
test("a money-direction token carries no surface of its own", () => {
  const ANY_SURFACE = new RegExp(
    String.raw`\b(bg|border|ring|divide)-(?!transparent|current|inherit|white|black)[a-z]+-[a-z0-9-]+`, "g");
  const MONEY_TOKEN = /\b(text|bg|border|ring|fill|stroke)-money-(in|out|negative)\b/;
  const offenders: string[] = [];
  for (const { file, body } of BODIES) {
    for (const line of body.split("\n")) {
      for (const leaf of classLeaves(line)) {
        if (!MONEY_TOKEN.test(leaf)) continue;
        ANY_SURFACE.lastIndex = 0;
        for (const s of leaf.matchAll(ANY_SURFACE)) offenders.push(`${file}: ${s[0]}`);
      }
    }
  }
  assert.deepEqual([...new Set(offenders)], [],
    "a money-direction token on an element that also has a fill. An amount is " +
      "ink in a cell; once it has a background it is a chip or a band, and " +
      "that is a STATE — use `state.*`.\n  " + [...new Set(offenders)].join("\n  "));
});

// ── A BORDER TOKEN IS A HAIRLINE, NOT A FILL ────────────────────────────────
//
// `state.attention-border` (#FDE68A) is the one value in the state set that
// does NOT carry its own ink: `state.attention` on it is **4.03:1**, under
// WCAG 1.4.3's 4.5. It was being used as a chip fill in three places — the
// `in_progress` reconciliation badge, the `matched` bank-line chip, and the
// Executive role chip on the Team screen, which is a CATEGORY and had no
// business wearing a state token at all.
//
// The fix was not to darken the ink. `ready-hover` already existed and proved
// the shape the set was missing, so `problem-hover` and `attention-hover`
// joined it — and their values are the `-100` steps the product was already
// reaching for, which is why both clear 4.5 (5.30 and 4.51) where the border
// token does not.
test("a state's border token is a border", () => {
  const AS_FILL = /\b(?:[a-z-]+:)?bg-(?:state|sev)-[a-z]+-border\b/g;
  const offenders: string[] = [];
  for (const { file, body } of BODIES) {
    for (const m of body.matchAll(AS_FILL)) offenders.push(`${file}: ${m[0]}`);
  }
  assert.deepEqual([...new Set(offenders)], [],
    "`-border` used as a fill. It is the hairline value and does not carry " +
      "the state's own ink: attention-on-attention-border is 4.03:1. Use " +
      "`-surface` for a resting fill and `-hover` under the cursor.\n  " +
      [...new Set(offenders)].join("\n  "));
});

// ── A CHIP IS ONE STATE, AND BOTH HALVES OF IT HAVE TO SAY SO ──────────────
//
// The rule above catches a RAW surface under a tokenised ink, which is what
// the first conversion pass left behind. The second pass (G1) can leave the
// mirror image: a surface tokenised as one state in an earlier commit and an
// ink tokenised as another in a later one. `bg-state-problem-surface
// text-state-done` is a red pill with grey type, and neither half is raw, so
// every rule written so far reads it as clean. It happened once — a cancelled
// payment, called a failure by one pass and settled by the next.
const TOKEN_INK = /\btext-((?:state|sev)-[a-z]+)\b/g;
const TOKEN_SURFACE = /\b(?:bg|border|ring)-((?:state|sev)-[a-z]+)-(?:surface|border|hover|solid)\b/g;

test("a tokenised surface and a tokenised ink name the same state", () => {
  const offenders: string[] = [];
  for (const { file, body } of BODIES) {
    for (const line of body.split("\n")) {
      for (const leaf of classLeaves(line)) {
        TOKEN_INK.lastIndex = 0;
        TOKEN_SURFACE.lastIndex = 0;
        const inks = new Set([...leaf.matchAll(TOKEN_INK)].map((m) => m[1]));
        const surfaces = new Set([...leaf.matchAll(TOKEN_SURFACE)].map((m) => m[1]));
        if (!inks.size || !surfaces.size) continue;
        if ([...inks].some((i) => surfaces.has(i))) continue;
        offenders.push(`${file}: ${[...surfaces].join("+")} under ${[...inks].join("+")}`);
      }
    }
  }
  assert.deepEqual([...new Set(offenders)], [],
    "one element is painted as two different states. Decide which one it is " +
      "and move both halves — the surface and the ink are one decision.\n  " +
      [...new Set(offenders)].join("\n  "));
});

// ── THE PRODUCT HAS ONE PRIMARY AND IT IS THE BRAND ────────────────────────
//
// `tailwind.config.ts` claimed, in its own comment, that the brand token
// "closes all three" of the primaries that were in use. It did not: the token
// was added and the sites were never converted. Measured on 24-09-2026, before
// G0 — `bg-blue-600` 303, `bg-blue-700` 244, the navy 200, indigo 92 — so
// Tailwind blue was the de-facto primary 547 to 200, and a CA moving between
// two screens saw Save in two colours.
//
// **It was not three. Writing this rule found a FIFTH and a SIXTH**: the HSN
// library screen's buttons and focus rings were VIOLET and the treaty-rates
// screen's were SKY, neither of them in any measurement, neither in any
// palette. That is the argument for asserting the rule rather than converting
// a list — a list can only hold what somebody already counted.
//
// The rule is about a ROLE, not a hue: a SOLID fill at a primary shade, and a
// FOCUS indicator. An opacity-modified fill (`bg-blue-500/20`,
// `bg-blue-500/[0.08]`) is a tint, which is a different role and is out of it;
// so are the pale `-50` and `-100` panels.
const PRIMARY_HUES = "blue|indigo|violet|sky|cyan";
const PRIMARY_FILL = new RegExp(
  String.raw`\b(?:[a-z-]+:)?bg-(?:${PRIMARY_HUES})-(?:500|600|700|800|900)(?![\w/\[-])`, "g");
const PRIMARY_FOCUS = new RegExp(
  String.raw`\bfocus(?:-visible)?:(?:ring|border|outline)-(?:${PRIMARY_HUES})-\d{2,3}\b`, "g");

/** Each entry says what the colour is DOING there, because "it is on a list"
 *  is not a reason and the next reader has to be able to check it. */
//  Empty since 10-12-2026: its one entry, the calendar's map of a colour per
//  compliance area, is gone; the calendar writes the area as a tag and keeps
//  colour for state (POST-A-143). The next entry needs a reason as good.
const NOT_A_PRIMARY: Record<string, string> = {};

test("a primary action and a focus ring come from the brand", () => {
  const offenders: string[] = [];
  for (const { file, body } of BODIES) {
    if (NOT_A_PRIMARY[file]) continue;
    for (const rx of [PRIMARY_FILL, PRIMARY_FOCUS]) {
      rx.lastIndex = 0;
      for (const m of body.matchAll(rx)) offenders.push(`${file}: ${m[0]}`);
    }
  }
  assert.deepEqual([...new Set(offenders)], [],
    "a control is painted in a Tailwind primary rather than the brand. Use " +
      "`bg-brand` with `hover:bg-brand-dark` for a fill and `focus:ring-brand` " +
      "for a focus indicator — `focus:ring-brand` is 15.05:1 on white against " +
      "`ring-blue-500`'s 3.68:1.\n  " + [...new Set(offenders)].join("\n  "));
});

test("the not-a-primary allowlist names files that exist and still hold one", () => {
  for (const [file, why] of Object.entries(NOT_A_PRIMARY)) {
    const entry = BODIES.find((b) => b.file === file);
    assert.ok(entry, `${file} is allowlisted and does not exist`);
    PRIMARY_FILL.lastIndex = 0;
    PRIMARY_FOCUS.lastIndex = 0;
    assert.ok(PRIMARY_FILL.test(entry!.body) || PRIMARY_FOCUS.test(entry!.body),
      `${file} is allowlisted and no longer holds a primary — remove the entry`);
    assert.ok(why.length > 40, `${file}'s reason is too short to be one`);
  }
});

// ── A LADDER SPEAKS ONE VOCABULARY ─────────────────────────────────────────
//
// `sev` is four ranked steps; `state` is five exclusive ones. A map that
// borrows from both looks harmless because `sev.ok` and `sev.critical` hold
// the SAME hex values as `state.ready` and `state.problem` — and it is not,
// because the two middles do not line up. Measured on 24-09-2026, before this
// rule: `app/risks` painted `critical` and `high` both `state-problem`, and
// `app/work` and `app/tasks/templates` painted `high` and `medium` both
// `state-attention`. Two RANKED steps rendering identically is the one thing
// a severity chip may not do, and it is invisible in review — each line reads
// fine on its own.
function objectLiterals(body: string): { line: number; text: string }[] {
  const src = body.split("\n");
  const out: { line: number; text: string }[] = [];
  for (let i = 0; i < src.length; i++) {
    if (!/(?:=|:)\s*\{\s*$/.test(src[i])) continue;
    let depth = 1;
    const held: string[] = [];
    let j = i + 1;
    while (j < src.length && depth > 0 && j - i < 40) {
      depth += (src[j].match(/\{/g) ?? []).length - (src[j].match(/\}/g) ?? []).length;
      if (depth > 0) held.push(src[j]);
      j++;
    }
    out.push({ line: i + 1, text: held.join("\n") });
    i = j - 1;
  }
  return out;
}

test("a map paints with the severity ladder or the state set, never both", () => {
  const offenders: string[] = [];
  for (const { file, body } of BODIES) {
    for (const lit of objectLiterals(body)) {
      if (/\bsev-[a-z]+\b/.test(lit.text) && /\bstate-[a-z]+\b/.test(lit.text)) {
        offenders.push(`${file}:${lit.line}`);
      }
    }
  }
  assert.deepEqual(offenders, [],
    "one map mixes the ranked ladder with the exclusive state set. `sev.ok` " +
      "and `sev.critical` share their values with `state.ready` and " +
      "`state.problem`, so the mixture renders plausibly and collapses two " +
      "ranked steps onto one colour in the middle.\n  " + offenders.join("\n  "));
});

test("the four rules above are not vacuous", () => {
  // Each on a string written HERE, not on the tree — the tree is clean now,
  // so a grep over it proves nothing. This file's own history records four
  // guards that went quietly inert.
  const ternary = 'x ? "bg-green-50 text-green-700" : "bg-red-100 text-state-problem"';
  const leaves = classLeaves(ternary);
  assert.equal(leaves.length, 2, "a ternary must read as TWO class-lists");
  assert.ok(STATE_INK.test(leaves[1]) && !STATE_INK.test(leaves[0]),
    "the ink must be found in the branch that carries it and not the other");
  RAW_SURFACE.lastIndex = 0;
  assert.ok(RAW_SURFACE.test("bg-red-100 text-state-problem"), "the surface regex is inert");
  assert.ok(/\b(bg|border|ring|divide)-(?!transparent|current|inherit|white|black)[a-z]+-[a-z0-9-]+/
    .test("bg-green-100 text-money-in"), "the money-surface regex is inert");
  assert.ok(/\b(?:[a-z-]+:)?bg-(?:state|sev)-[a-z]+-border\b/.test("hover:bg-state-attention-border"),
    "the border-as-fill regex is inert");
  assert.ok(/\b(?:[a-z-]+:)?bg-(?:state|sev)-[a-z]+-border\b/.test("bg-sev-high-border"),
    "the border-as-fill regex does not reach the severity ladder");
  // The two-states-on-one-element rule, on the pair that actually occurred.
  {
    const leaf = "bg-state-problem-surface text-state-done";
    TOKEN_INK.lastIndex = 0;
    TOKEN_SURFACE.lastIndex = 0;
    const inks = [...leaf.matchAll(TOKEN_INK)].map((m) => m[1]);
    const surfaces = [...leaf.matchAll(TOKEN_SURFACE)].map((m) => m[1]);
    assert.deepEqual(inks, ["state-done"], "the token-ink regex is inert");
    assert.deepEqual(surfaces, ["state-problem"], "the token-surface regex is inert");
    assert.ok(!inks.some((i) => surfaces.includes(i)), "the agreement test is inert");
  }
  // And every token the two passes rest on must actually exist in the config.
  for (const t of ["problem-hover", "attention-hover", "ready-hover", "working",
                   "working-surface", "working-border", "working-hover",
                   "waiting", "waiting-surface", "waiting-border", "waiting-hover"]) {
    assert.match(CONFIG, new RegExp(`"?${t}"?\\s*:`), `state.${t} is missing from the config`);
  }
  for (const t of ["ok", "low", "medium", "high", "critical"]) {
    for (const step of ["", "-surface", "-border"]) {
      assert.match(CONFIG, new RegExp(`"?${t}${step}"?\\s*:\\s*"#`),
        `sev.${t}${step} is missing from the config`);
    }
  }
  // The one-vocabulary rule, on a literal written here.
  {
    const mixed = objectLiterals('const M = {\n  critical: "text-sev-critical",\n' +
                                 '  high: "text-state-problem",\n}');
    assert.equal(mixed.length, 1, "the literal walker found no literal");
    assert.ok(/\bsev-[a-z]+\b/.test(mixed[0].text) && /\bstate-[a-z]+\b/.test(mixed[0].text),
      "the mixed-vocabulary test is inert");
  }
});

// ── THE SHARED ERROR STATE (found by the nightly walk, 18–30-10-2026) ─────────────────────────────────────────────
// `ErrorState` is what every screen shows when a read fails. It painted its message `text-red-600` (#DC2626) on its own
// `bg-state-problem-surface` (#FEF2F2): 4.41:1, below WCAG 1.4.3's 4.5:1, so axe called /documents a NEW serious
// colour-contrast failure on the night the walk met it, and the walk has been red since. The `role="alert"` rule above did
// not see it because it reads only `role="alert"` and the three lines under it, and the message is nine lines down; widening
// the window to twelve lines flags twenty-four places, most of them legitimate (red on white, a button beside a band), so the
// rule stays a judgement and this component, the one that renders on every failed read, is pinned by name.
test("the shared error state words its failure in the problem token on the problem surface, never a raw status colour", () => {
  const states = BODIES.find((b) => b.file.endsWith("components/ui/states.tsx"));
  assert.ok(states, "components/ui/states.tsx is no longer scanned");
  const code = states.body.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/[^\n]*/g, "$1");
  const start = code.indexOf("export function ErrorState");
  assert.ok(start >= 0, "ErrorState moved");
  const next = code.indexOf("\nexport ", start + 10);
  const fn = code.slice(start, next < 0 ? undefined : next);
  assert.match(fn, /bg-state-problem-surface/, "ErrorState is no longer painted on the problem surface");
  const raw = fn.match(/\b(text|bg|border)-(red|amber|green|emerald|rose)-\d{2,3}\b/g) ?? [];
  assert.deepEqual(raw, [], "ErrorState uses a raw status colour; text on state.problem-surface is text-state-problem (5.3:1 and up)");
  assert.ok((fn.match(/text-state-problem/g) ?? []).length >= 3, "ErrorState's icon, title and message are not all in the problem token");
});

// ─────────────────────────────────────────────────────────────────────────────
// A FILL TOKEN IS NEVER A TEXT COLOUR (18-12-2026)
// ─────────────────────────────────────────────────────────────────────────────
// `ps.muted` is #F1F5F9, "a table header, a quiet fill". Four sentences on the dashboard and the next-due panel drew it as TEXT
// (`text-ps-muted`), 1.09:1 on white, so they were all but invisible; the nightly accessibility walk named the dashboard's. A fill used as
// a text colour is the mistake, whatever sentence it is on, so the rule is the class and not a list of places.
test("the fill token ps-muted is never used as a text colour", () => {
  const found = BODIES.filter(({ body }) => /\btext-ps-muted\b/.test(body)).map(({ file }) => file);
  assert.deepEqual(found, [], `text-ps-muted draws a fill colour as text (1.09:1 on white): use text-ps-label or text-ps-hint in ${found.join(", ")}`);
});

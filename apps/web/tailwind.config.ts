import type { Config } from "tailwindcss";

const config: Config = {
  /* THERE IS NO DARK MODE AND `darkMode: ["class"]` IS NOT HOW ONE WOULD BE
     ADDED. It sat here from the shadcn scaffold and was provably inert: zero
     `dark:` utilities in `app/`, `components/` and `lib/`, no `.dark` selector
     anywhere, and `globals.css` declares `html { color-scheme: light }`. Left
     in, it reads as a switch somebody could flip — and flipping it would emit
     a dark variant with nothing defined behind it, so the first `dark:` class
     written against it would be the only styled thing on an otherwise
     unchanged screen. A real dark theme is a second value for every token
     below, not a line here. */
  content: [
    "./pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    // `lib/health/vocabulary.ts` holds the badge, text and bar classes of every health grade, and a class that appears in no scanned
    // file is dropped from the stylesheet and renders with no colour at all. Only `lib/health` is named, not `lib/`: the wider glob
    // also emitted three classes of the sign-in splash in `lib/auth/AuthGuard.tsx`, restyling a screen this change does not own.
    // Guarded by `scripts/every-class-in-the-health-vocabulary-is-in-the-stylesheet.test.ts`, which builds the CSS.
    "./lib/health/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        input: "hsl(var(--input))",
        ring: "hsl(var(--ring))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        primary: {
          DEFAULT: "hsl(var(--primary))",
          foreground: "hsl(var(--primary-foreground))",
        },
        secondary: {
          DEFAULT: "hsl(var(--secondary))",
          foreground: "hsl(var(--secondary-foreground))",
        },
        destructive: {
          DEFAULT: "hsl(var(--destructive))",
          foreground: "hsl(var(--destructive-foreground))",
        },
        muted: {
          DEFAULT: "hsl(var(--muted))",
          foreground: "hsl(var(--muted-foreground))",
        },
        accent: {
          DEFAULT: "hsl(var(--accent))",
          foreground: "hsl(var(--accent-foreground))",
        },
        card: {
          DEFAULT: "hsl(var(--card))",
          foreground: "hsl(var(--card-foreground))",
        },
        /* ── PracticeSync brand tokens ── */
        brand: {
          DEFAULT: "#182350",
          light:   "#AFD2FA",
          dark:    "#0D1635",
          /* A tinted fill behind a brand-ish or ACTIVE mark — an icon chip, an
             empty state's medallion. Added 24-09-2026 while tokenising the
             three screens that thread colour through `style={{}}`; it is not
             an invented colour but the value those screens already wrote in
             three places for exactly this one role, which is the same method
             the ink steps below were fixed by.

             NOT `ps.hover`. That token means a row UNDER THE CURSOR, and a
             static fill borrowing it is the mistake the PDF palette recorded
             refusing: there the nearest hex to a "this reconciles" fill was
             `state.ready-hover`, which means a ready row being pointed at —
             something a printed page does not have. Map by ROLE, never by
             nearest value. */
          surface: "#EFF6FF",
        },
        /* ── Link ─────────────────────────────────────────────────────────────
           ONE COLOUR FOR A LINK (POST-B-285, the owner's decision of 1-12-2026).
           A link cannot be the navy: #182350 beside the ink #0D1635 reads as
           body text, which is why G0 left the `text-blue-*` links alone. So a
           link keeps the blue family under a name, and the 190-odd sites that
           were a link or a button written as one (an `<a>`, a `<Link>`, a
           button with an underline or a blue hover, "+ Add line") read it.
           #1D4ED8 and not the #2563EB most of them wrote: #2563EB is 4.47:1
           on `ps.hover` and 4.24:1 on `state.working-surface`, under WCAG
           1.4.3's 4.5:1 on two surfaces a link sits on, while #1D4ED8 is at
           least 5.49:1 on every surface in this file (6.70:1 on white). The
           hover goes one step darker (#1E40AF, 7.15:1 or better). It is the
           same value as `state.working` and means something else: a status
           chip carries its surface, a link does not. ⚠️ A link INSIDE a
           sentence still needs its underline: against `ps.body` the blue is
           only 1.55:1, short of 1.4.1's 3:1, so colour alone does not mark it.
           Blue that is not a link (a chip, a panel, an icon) is not this
           token: those are the named-palette pass's (POST-A-143), by role. */
        link: {
          DEFAULT: "#1D4ED8",
          hover:   "#1E40AF",
        },
        gold: {
          /* THE MAIN ACTION (POST-A-679, design E1d, chosen by the owner on 10-12-2026, IST): every main button is gold with
             `brand-dark` ink, 6.15 to 1, and darkens to `hover` on hover, 5.01 to 1. White on gold is 2.89 to 1 and fails, so a
             gold fill never carries white text. Gold also marks the open item in the menus. A SELECTION (the chosen tab, filter
             or month) stays navy: gold says "do this", navy says "this one is chosen". */
          DEFAULT: "#B9915E",
          hover:   "#A6824F",
          surface: "#FEFAEF",
        },
        /* ── PracticeSync surfaces, ink and state ────────────────────────────
           THE PALETTE EXISTED AND NOTHING READ IT. Before this, `brand`,
           `gold` and the four `ps` tokens below were declared here and used
           ZERO times in the banking module and barely anywhere else: the app
           carried 10,933 raw hex literals across 263 files, all of them
           shadcn's default slate, so the product looked like a template rather
           than like PracticeSync. That is the same failure this codebase keeps
           finding in its data layer — one authority, nothing reads it, copies
           drift — and the fix is the same: make the authority sufficient, then
           make everything read it.

           The set was not sufficient, which is part of why. `ps` had surfaces
           and no INK, so every screen reached for `text-[#0F172A]`; there were
           no STATE colours, so each screen picked its own emerald and amber;
           and there was no single primary, so three were in use at once —
           brand navy here, indigo #4338CA in banking, blue-700 on the Team
           screen.

           ⚠️ THAT SENTENCE USED TO END "What follows closes all three", AND IT
           DID NOT. The token was added here and the SITES were never
           converted, so for months this comment claimed something the codebase
           contradicted: measured 24-09-2026, `bg-blue-600` 303 and
           `bg-blue-700` 244 against this navy's 200 and indigo's 92 — Tailwind
           blue was the de-facto primary 547 to 200. G0 converted them (1,193
           utilities across 162 files) and, more to the point, put the rule
           under a guard, because writing the guard is what found there were
           not three primaries but FIVE: the HSN library screen's buttons and
           focus rings were VIOLET and the treaty-rates screen's were SKY,
           neither of them in any palette and neither in any count. A list can
           only hold what somebody already counted; a rule holds what nobody
           has looked at yet. */
        ps: {
          /* Surfaces, lightest to heaviest. */
          bg:      "#F8FAFC",   /* the application background */
          surface: "#FFFFFF",   /* a card, a row, a panel */
          muted:   "#F1F5F9",   /* a table header, a quiet fill */
          hover:   "#E9EFF6",   /* powder-tinted, not grey — it is the brand */
          border:  "#E2E8F0",
          "border-strong": "#CBD5E1",

          /* Ink, by ROLE rather than by number. A numbered scale is just slate
             with different names and gives the next author no guidance; a role
             says which one to reach for.

             FOUR STEPS, NOT THREE, and the hover pairs are why. The app had
             two hover conventions running side by side — 104 sites darkening
             hint->label and 67 darkening label->body — so a three-step scale
             collapsed one of them and the hover silently stopped changing
             anything. One convention now: interactive muted text darkens one
             step, and every existing pair still moves.

             The navy cast is deliberate. A pure slate grey beside a navy brand
             reads as unconsidered.

             ── THE TWO LIGHT STEPS MOVED DOWN, AND THE MEASUREMENT IS WHY ──
             The scale named four roles; the app wrote SEVEN greys, two or
             three spellings per role, and the token file had picked the
             LIGHTER spelling of each of the bottom two:

               role     spellings in the code            token held
               ink      #0F172A (801) #1E293B (333)      #0D1635 (13)
               body     #334155 (1,070)                  #334155  ✓
               label    #64748B (1,388) #475569 (894)    #64748B  ← lighter
               hint     #94A3B8 (1,567)                  #94A3B8  ← unreadable

             `hint` at #94A3B8 is **2.56:1 on white** — the single most-used
             colour in the product, far below WCAG 1.4.3's 4.5:1, and most of
             its 1,567 sites are `text-[10px]` or `text-[11px]`. `label` at
             #64748B is 4.76 on white and **4.34 on `ps.muted`**, so it failed
             on the very fill a table header uses it over.

             Each moves down ONE spelling, to a value the product already uses
             for the same role, so nothing is invented:

               label  #64748B → #475569   7.58 white · 7.24 bg · 6.92 muted
               hint   #94A3B8 → #64748B   4.76 white · 4.55 bg · 4.34 muted

             THE HOVER PAIRS ALL STILL MOVE, which is the invariant that had to
             hold and was checked over every `text-[#a] hover:text-[#b]` pair in
             the tree: the dominant one is #94A3B8 → #475569 (95 sites), which
             becomes hint → label with the TARGET unchanged and only the base
             darkened. The only pairs that collapse are seven already spelling
             #182350 → #182350 today.

             ⚠️ `hint` is 4.34 on `ps.muted` — below 4.5 — and 18 sites put it
             there. A hint belongs on white or on `ps.bg`, both of which it
             passes; those 18 want `label`. Named rather than solved, because
             solving it means a grey the product does not already use.

             `disabled` is deliberately left failing: WCAG 1.4.3 exempts text in
             an inactive control, and darkening it would stop it reading as
             inactive, which is the one thing it has to say.

             ⚠️ A PLACEHOLDER IS NOT TEXT IN AN INACTIVE CONTROL. The box it
             sits in is live and somebody is being asked to type into it, so
             1.4.3 applies in full and `disabled` (1.48:1 on white) is the
             wrong token for it. The exemption above reads like permission and
             was taken as some: fourteen inputs on the sign-in, sign-up,
             reset and portal screens wore it, and ten more wore gray-400
             (2.54:1) in two spellings for the same reason. A placeholder
             is `hint`, the lightest step that passes, and
             scripts/a-keyboard-user-can-see-where-they-are.test.ts holds it. */
          ink:      "#0D1635",  /* headings, figures, anything load-bearing */
          body:     "#334155",  /* body copy, and the hover target */
          label:    "#475569",  /* labels, secondary copy, quiet controls */
          hint:     "#64748B",  /* hints, placeholders, empty states */
          disabled: "#CBD5E1",
        },

        /* ── State, and why it is not the Tailwind palette ────────────────────
           A CA screen is read for STATE before it is read for text — is this
           line ready, does it need me, did something go wrong — so state is a
           first-class token rather than whichever green a given file reached
           for. `surface` is the row or chip fill, `ink` the text on it,
           `border` the hairline, `solid` a filled button.

           These are deliberately NOT the accent: the accent is the brand, and
           a screen that renders "ready" in brand navy has spent its one loud
           colour on a status. */
        state: {
          ready:            "#047857",  /* nothing left to do — act on it */
          "ready-surface":  "#ECFDF5",
          "ready-border":   "#A7F3D0",
          /* A fill with no words on it (a dot, a bar): white on it is 3.77:1, under
             the 4.5:1 a label needs, so a filled button that says something is
             `state.ready` (5.48:1) with `/90` on hover. Held by
             scripts/a-green-button-label-can-be-read.test.ts since 10-12-2026. */
          "ready-solid":    "#059669",

          attention:        "#B45309",  /* a person has to answer something */
          "attention-surface": "#FFFBEB",
          "attention-border":  "#FDE68A",

          problem:          "#B91C1C",  /* it failed, or it will */
          "problem-surface":"#FEF2F2",
          "problem-border": "#FECACA",

          /* ── The hover STEP, and why all three now have one ───────────────
             `ready-hover` was the only one, so a `problem` or `attention`
             control under the cursor had nowhere to go. Converting the
             surfaces (T4-b slice 2) made that visible twice over: a base of
             `bg-red-100` with `hover:bg-red-200` became surface-on-surface and
             the hover stopped happening at all, and a white button whose hover
             was `bg-red-100` lost most of its step, because `problem-surface`
             is #FEF2F2 against white.

             The values are the `-100` the product was already reaching for —
             which is the point: this step was in use and had no name, exactly
             as `text-[11px]` was. Both clear WCAG 1.4.3 with their own ink
             (problem 5.30:1, attention 4.51:1), which the BORDER token does
             not: `state.attention` on `attention-border` is 4.03:1, and it was
             being used as a chip fill in three places.

             There is deliberately no `done-hover`: `done-surface` is #F8FAFC,
             the same value as `ps.bg`, and a settled row is not a control. */
          "ready-hover":    "#DCFCE7",  /* a ready ROW under the cursor */
          "problem-hover":  "#FEE2E2",
          "attention-hover":"#FEF3C7",

          done:             "#475569",  /* settled, kept for the record */
          "done-surface":   "#F8FAFC",
          "done-border":    "#E2E8F0",

          /* ── THE FIFTH QUESTION, AND WHY THERE WAS NO WORD FOR IT ────────
             The four above answer: is it ready, does it need me, did it go
             wrong, is it settled. A CA screen asks a fifth constantly and
             the set could not say it — SOMEBODY IS ON IT. A task in
             progress, a return prepared but not filed, a statement
             importing, a reconciliation running, an invoice issued and
             unpaid. None of the four fits, so every screen reached for blue:
             measured on 24-09-2026, 51 of the 191 raw colours surviving
             inside maps that ALREADY spoke this vocabulary were that one
             meaning.

             The value is the `blue-700` those screens were already writing,
             so naming it changes nothing on screen — the method that gave us
             `problem-hover`. It stops colliding with the primary once the
             brand navy takes the buttons (D22), which is the other half of
             why blue was the largest colour in the codebase. */
          working:          "#1D4ED8",  /* somebody is on it */
          "working-surface":"#DBEAFE",
          "working-border": "#BFDBFE",
          "working-hover":  "#BFDBFE",

          /* ── THE SIXTH QUESTION: SOMEBODY OUTSIDE THE FIRM HAS THE BALL ───
             `working` says a person in the practice is on it. A task waiting
             on the CLIENT, on a bank or on a department is not that, and it
             is not `attention` either: nothing here has to be answered, and a
             screen that painted it amber would tell the CA to act on a thing
             they cannot move. Five screens already wrote this meaning in
             purple (the task board, the work list, a client's tasks and the
             dashboard's list and dot), and each wrote it from raw palette
             classes, so it is the one state the vocabulary had no word for
             that is used more than once.

             The values are the `purple-700` / `purple-100` / `purple-200` the
             task screens were already writing, which is the method that named
             `working` and `problem-hover`: naming it moves nothing on those
             three screens. The dashboard's lighter `purple-600` on `purple-50`
             becomes this pair and gets darker, not lighter. Ink on surface is
             5.92:1 and on white 6.98:1; the border is a hairline and, like
             every other `-border` here, never carries its own ink.

             `queued` ("nobody is on it yet", one site, the workflows page) is
             NOT added: a state that earns a word is used in more than one
             place, and that one is answered by `done`'s grey until it is. */
          waiting:          "#7E22CE",  /* somebody outside the firm has it */
          "waiting-surface":"#F3E8FF",
          "waiting-border": "#E9D5FF",
          "waiting-hover":  "#E9D5FF",
        },

        /* ── Severity, which is a LADDER and therefore not a state ───────────
           `critical / high / medium / low` is four RANKED steps and
           `Healthy / Good / Needs Attention / At Risk / Critical` is five.
           The state set has three severities and they are not ranked —
           `ready` is not "better than" `attention` — so painting a five-step
           health grade in three tokens either collapses steps a CA is meant
           to tell apart, or forces raw colours back in, which is how the 27
           orange and yellow entries got there.

           Five steps, in the colours those ladders already use, so nothing
           moves. `ok` and `critical` are deliberately the SAME values as
           `state.ready` and `state.problem`: the ends of a severity ramp and
           the two states mean the same thing to a reader, and giving them a
           second pair of near-identical greens and reds is what this file
           exists to stop. Every ink clears WCAG 1.4.3 on white and on its own
           surface (4.76 to 5.93).

           NO HOVER STEP: these are chips, not controls. A `-border` here is a
           hairline and never a fill — it does not carry its own ink (3.83 to
           4.47), which is the rule the T4-b guard already enforces. */
        sev: {
          ok:              "#047857",
          "ok-surface":    "#ECFDF5",
          "ok-border":     "#A7F3D0",

          low:             "#0369A1",
          "low-surface":   "#F0F9FF",
          "low-border":    "#BAE6FD",

          medium:          "#A16207",
          "medium-surface":"#FEFCE8",
          "medium-border": "#FEF08A",

          high:            "#C2410C",
          "high-surface":  "#FFF7ED",
          "high-border":   "#FED7AA",

          critical:        "#B91C1C",
          "critical-surface":"#FEF2F2",
          "critical-border": "#FECACA",
        },

        /* ── Money direction, which is NOT state ─────────────────────────────
           Found while tokenising the banking module: a first pass mapped
           "Deposits" to the ready green and "Withdrawals" to the problem red,
           because those were the greens and reds the file happened to use. Both
           are false signals. A withdrawal is not a problem — it is half of what
           a bank account does — and a deposit is not something to act on.
           Money DIRECTION is its own axis and gets its own tokens, so a
           figure's colour never accidentally says a CA has work to do.

           `negative` is a third thing again: a BALANCE below zero is a fact
           about a position, not a movement, and an overdraft is a legitimate
           one. It is emphatic without being alarming. */
        money: {
          in:       "#15803D",  /* received, deposited, credited */
          out:      "#9F1239",  /* paid, withdrawn, debited */
          negative: "#7F1D1D",  /* a balance below zero */
        },
      },
      /* ── The two steps below Tailwind's smallest ────────────────────────
         Tailwind stops at `text-xs` (12px). A CA screen does not: the product
         writes `text-[10px]` 999 times and `text-[11px]` 861 times — a detail
         line under a figure, a column header, a chip — because there was no
         name for either. 2,252 arbitrary `text-[Npx]` in all, against a scale
         with nothing at that end to converge on.

         DELIBERATELY BARE — a font size and NO line-height, which is what
         `text-[10px]` already emits. Tailwind's tuple form would pin a leading
         as well, and a site nested inside `text-sm` currently inherits 20px
         rather than 1.5×10px, so pinning one changes the rendering of an
         unknown share of 1,860 places. The rename has to be pixel-identical or
         it is not a rename. What the leading should be is a real question and
         it belongs with the reference screens, where it can be looked at.

         `text-[9px]` (29 sites) gets no name on purpose: it is below the size
         at which the remaining steps are distinguishable, and naming it would
         bless it.

         The steps from `xs` up are Tailwind 3's own, written out because Tailwind 4 gives them a line height as a RATIO: a 10px line inside a
         `text-xs` table inherits 16px of leading here, and would inherit 13px there, which moved 69 screens when it was measured. */
      fontSize: {
        xs: ["0.75rem", { lineHeight: "1rem" }],
        sm: ["0.875rem", { lineHeight: "1.25rem" }],
        base: ["1rem", { lineHeight: "1.5rem" }],
        lg: ["1.125rem", { lineHeight: "1.75rem" }],
        xl: ["1.25rem", { lineHeight: "1.75rem" }],
        "2xl": ["1.5rem", { lineHeight: "2rem" }],
        "3xl": ["1.875rem", { lineHeight: "2.25rem" }],
        "4xl": ["2.25rem", { lineHeight: "2.5rem" }],
        "3xs": "10px",
        "2xs": "11px",
      },
      /* ── How wide a page is, decided by what it HOLDS (D11) ──────────────
         59 pages rendered a DataTable or a <table> inside a centred container
         and did it at NINE different widths — from `max-w-xl` (576px, the
         payroll reports screen) to `max-w-[1400px]` — with `max-w-5xl` and
         `max-w-7xl` both common. Nobody chose that spread; each page picked
         one when it was written. A register squeezed into 576px on a 1440
         screen scrolls sideways or truncates every column, which is the one
         thing a CA reading a ledger cannot afford.

         ONE TOKEN, NAMED FOR THE ROLE rather than the number, so the value
         can move without 59 edits. 1600px is D11's own figure, and what it
         BUYS depends on the monitor, which is worth knowing before reading a
         screenshot: `AppShell`'s two rails take 272px and a page's own gutter
         another 48, so a 1440 laptop leaves ~1120px of content — narrower
         than `max-w-6xl` — and on that screen the change is invisible for
         every page that was already 6xl or wider, and moves only the ones
         that were 5xl (1024), 4xl (896) and 3xl (768). On a 1920 monitor the
         token binds just barely, which is the point: fill the space, stop
         before a row is too wide to track across.

         THERE IS DELIBERATELY NO `ps-read` TOKEN. D11 has a second half —
         prose, forms and single-column reads keep a 65-75 character measure —
         and it is ALREADY TRUE here: of 102 pages that centre a container,
         exactly ONE runs to a data width without holding data, and that one
         renders its rows through a custom component rather than a table, so
         it is a misreading of the scan rather than a defect. Declaring a
         token nothing reads is the shape this file already refuses twice
         below. */
      maxWidth: {
        "ps-data": "1600px",
      },
      /* ── The front door: what a person sees before they are inside ───────
         The blue-to-indigo wash the invitation page has carried since it was
         built, kept on the owner's word (15-11-2026) and now the one
         background of every page a person sees before they are inside the
         product: sign-in, sign-up, the password pages, the two portals'
         sign-in and first-visit pages, the engagement letter a client signs,
         the invitation, and the signed-out error and not-found pages
         (`components/FrontDoor.tsx`). NEVER behind a working screen, where it
         would compete with figures.

         The three stops are Tailwind's blue-600, indigo-900 and blue-400,
         which is what the invitation page wrote, so naming it moves nothing
         there. `to bottom right` puts the middle stop on the diagonal from
         the top-right corner to the bottom-left one, so the colour at a point
         is decided by (x/w + y/h) / 2 alone.

         ⚠️ ONLY THE TOP-LEFT THREE QUARTERS CARRY TEXT. White on this wash is
         better than 5:1 wherever (x/w + y/h) / 2 is at most 0.75, which is
         the whole top half and the whole left half; towards the bottom-right
         corner it falls to 2.5:1 on blue-400. So a word on it is white and
         sits above the card or in the left half (the wordmark, the sign-in
         page's left panel), and everything else is inside a white card.
         scripts/a-front-door-page-wears-the-front-door.test.ts computes both
         figures from the stops below, so moving a stop is checked. */
      backgroundImage: {
        "front-door": "linear-gradient(to bottom right, #2563EB, #312E81, #60A5FA)",
      },
      /* Tailwind 4 moved these names one step (its `shadow-sm` is what `shadow` was) and thinned its bare `ring`. They keep the size every screen was
         drawn with. */
      boxShadow: {
        sm: "0 1px 2px 0 rgb(0 0 0 / 0.05)",
        DEFAULT: "0 1px 3px 0 rgb(0 0 0 / 0.1), 0 1px 2px -1px rgb(0 0 0 / 0.1)",
      },
      blur: { sm: "4px", DEFAULT: "8px" },
      ringWidth: { DEFAULT: "3px" },
      ringColor: { DEFAULT: "rgb(59 130 246 / 0.5)" },
      borderRadius: {
        DEFAULT: "0.25rem",
        lg: "var(--radius)",
        md: "calc(var(--radius) - 2px)",
        sm: "calc(var(--radius) - 4px)",
      },
      /* NO ELEVATION TOKENS. `shadow-card`, `shadow-card-hover` and
         `shadow-modal` were declared here and used ZERO times — every card in
         the product writes Tailwind's own `shadow-sm` or a `shadow-[...]`
         arbitrary value. Three names nothing reads are three names the next
         author has to check before trusting, which is the `capital_wip` shape
         this codebase keeps finding. A real elevation scale is part of the
         reference screens, where it can be looked at against a card; declaring
         one here first would just re-create what was deleted. */
    },
  },
  plugins: [],
};
export default config;

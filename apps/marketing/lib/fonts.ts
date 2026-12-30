import localFont from "next/font/local";
import "@/typefaces/typefaces.css";

// The site's two typefaces (see tailwind.config.ts's fontFamily.display and
// fontFamily.manrope), applied through CSS variables.
//
// ⚠️ THE COMMENT HERE USED TO SAY "the rest of the site keeps the root
// layout's Inter untouched", and that was how it started: these were loaded
// for the cinematic homepage only. Every page sets them for itself now — the
// `(site)` group around its chrome, `/access` on its own root — and as of
// 18-09-2026 so does the ROOT layout, which had been loading Inter from Google
// and putting it on `<body>` for a fallback nothing should reach. That was a
// whole extra font file fetched on every page for a face the design does not
// use, and it had already caught someone out once: see the note in
// `(site)/layout.tsx` about the header and footer "silently falling back to
// the root layout's Inter".
//
// The files are our own (typefaces/), never read from Google while the site is built (POST-A-973): the build
// stopped when Google answered in a form the builder could not read. These are the English letters; the other
// scripts, the rupee sign among them, and the stand-ins are typefaces/typefaces.css; tailwind.config.ts names them.
export const instrumentSerif = localFont({
  src: [
    { path: "../typefaces/instrument-serif/instrument-serif-latin-normal.woff2", weight: "400", style: "normal" },
    { path: "../typefaces/instrument-serif/instrument-serif-latin-italic.woff2", weight: "400", style: "italic" },
  ],
  variable: "--font-instrument-serif",
  display: "swap",
  adjustFontFallback: false,
  declarations: [
    {
      prop: "unicode-range",
      value: "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD",
    },
  ],
});

// One file holds every weight. 400 to 700 is what the site has always asked for: a heavier class draws at 700.
export const manrope = localFont({
  src: "../typefaces/manrope/manrope-latin.woff2",
  weight: "400 700",
  style: "normal",
  variable: "--font-manrope",
  display: "swap",
  adjustFontFallback: false,
  declarations: [
    {
      prop: "unicode-range",
      value: "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD",
    },
  ],
});

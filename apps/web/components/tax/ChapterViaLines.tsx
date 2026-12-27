import { formatWhole } from "@/lib/money/format";

/** Chapter VI-A as the engine answered it. `restricted_paise` is what the section did NOT allow, which no total can show. */
export interface ChapterViaDeductions {
  chapter_vi_a_paise?: number;
  chapter_vi_a_lines?: {
    section: string;
    label: string;
    claimed_paise: number;
    allowed_paise: number;
    restricted_paise: number;
    basis: string;
    caveats: string[];
  }[];
}

/**
 * One line per section, with what was claimed, what was allowed and the sentence naming the ceiling that bit (IT-32).
 *
 * The figure this replaced was a single "other deductions" total: a CA defending the return could see how much had been
 * deducted and not under which section, nor how much a ceiling had withheld.
 */
export function ChapterViaLines({ deductions }: { deductions?: ChapterViaDeductions }) {
  if (!deductions?.chapter_vi_a_lines?.length) return null;
  return (
    <div className="mt-3 border-t border-ps-border pt-2 space-y-1.5">
      <p className="text-3xs font-semibold text-ps-ink">
        Chapter VI-A by section — {formatWhole(deductions.chapter_vi_a_paise ?? 0)} allowed
      </p>
      {deductions.chapter_vi_a_lines.map((ln, i) => (
        <div key={i} className="text-3xs">
          <p className={ln.allowed_paise > 0 ? "text-ps-ink" : "text-ps-hint"}>
            <span className="font-mono">§{ln.section}</span> {ln.label} — {formatWhole(ln.allowed_paise)} allowed
            {ln.restricted_paise > 0
              ? ` of ${formatWhole(ln.claimed_paise)} claimed, ${formatWhole(ln.restricted_paise)} withheld`
              : ""}
          </p>
          <p className="text-3xs text-ps-hint pl-3">{ln.basis}</p>
          {ln.caveats?.map((cv, j) => (
            <p key={j} className="text-3xs text-ps-hint pl-3">{cv}</p>
          ))}
        </div>
      ))}
    </div>
  );
}

/** The server's own sentence under a figure the Act rounds to the nearest ten rupees (POST-A-928). Nothing where the rounding changed nothing. */
export function RoundedNote({ text }: { text?: string }) {
  return text ? <span className="block text-3xs font-normal text-ps-hint">{text}</span> : null;
}

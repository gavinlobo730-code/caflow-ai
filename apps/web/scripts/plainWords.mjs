/**
 * What a screen shows a person that was written for a program (24-12-2026): a stored key ("TDS_SALARY_DEPOSIT", "partially_paid"), a record's id, a date in the
 * machine's order, or the word JavaScript writes for a value that is not there.
 *
 * WHY. Every one of these is a VALUE, so no rule over the source sees it and the stubbed walk, which has no values, cannot. The first look with real rows found them
 * on eight screens. One, a person's id where their name belongs, was the outside of a screen whose buttons had never worked.
 */

/** Screens where such words are what the screen is about, each with why. Anything else a person should be told in words. */
const SHOWN_ON_PURPOSE = [
  [/^\/accounting\/coa-import$/, /^[a-z_]+$/, "the column names a file must carry"],
  [/^\/(settings\/email-templates|notifications\/whatsapp)$/, /^[a-z_]+$/, "the placeholders a template may use"],
  [/^\/settings\/audit-log$/, /^[0-9a-f-]{36}$/, "the id of the record that was changed, which is what the log is evidence of"],
];

const WRITTEN_FOR_A_PROGRAM = /\b(?:[A-Za-z0-9]+_)+[A-Za-z0-9]+\b|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\bundefined\b|\bNaN\b|\[object [A-Z]\w+\]|\b\d{4}-\d\d-\d\d(?:T[\d:.]+Z?)?\b/g;

/** Each such word in `text`, once, that is not there on purpose on this screen. */
export function notInWords(route, text) {
  const meant = SHOWN_ON_PURPOSE.filter(([where]) => where.test(route)).map(([, what]) => what);
  return [...new Set(text.match(WRITTEN_FOR_A_PROGRAM) ?? [])].filter((word) => !meant.some((what) => what.test(word)));
}

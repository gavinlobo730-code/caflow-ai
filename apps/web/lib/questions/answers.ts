/**
 * Questions a practice sends its client, as the screens hold them (POST-A-207).
 *
 * WHICH QUESTIONS ARE ASKED, AND WHAT AN ANSWER MAY BE, IS THE SERVER'S RULE (`domain/practice/questionnaires.py`), which decides again when the answers are sent. The one
 * piece of it a form needs while somebody types, hiding a question whose condition is not met, is here too and is held to the server's by the same worked examples
 * (`shared/questionnaire-vectors.json`, read by both suites).
 *
 * Pure: no React and no request.
 */
import { paiseFromRupeeInput, rupeeInputFromPaise } from "../money/rupeeInput.ts";

export type QuestionKind = "yes_no" | "words" | "amount" | "number" | "date" | "choice" | "files";
export interface Question {
  key: string;
  kind: QuestionKind;
  words: string;
  required?: boolean;
  section?: string;
  help?: string;
  work?: string;
  choices?: string[];
  only_if?: { key: string; is: string };
}
export type Answers = Record<string, string | number | string[]>;
/** What stands in each box as it was typed. A list of files is not typed, so it is kept apart. */
export type Typed = Record<string, string>;

/** The questions asked, given the answers so far: one that depends on an earlier one is asked only where that one was asked and says so. */
export function askedQuestions(questions: readonly Question[], answers: Readonly<Record<string, unknown>>): Question[] {
  const keys = new Set<string>();
  return questions.filter((q) => {
    if (q.only_if && (!keys.has(q.only_if.key) || answers[q.only_if.key] !== q.only_if.is)) return false;
    keys.add(q.key);
    return true;
  });
}

/** The boxes as they stand for answers the server gave. */
export function typedFrom(questions: readonly Question[], answers: Answers): Typed {
  const out: Typed = {};
  for (const q of questions) {
    const value = answers[q.key];
    if (q.kind === "files" || value === undefined) continue;
    out[q.key] = q.kind === "amount" ? rupeeInputFromPaise(Number(value)) : String(value);
  }
  return out;
}

/** The answers to send, or which question's box cannot be read. An empty box is left out: it is not answered. */
export function answersFrom(questions: readonly Question[], typed: Typed, files: Readonly<Record<string, string[]>>): { answers: Answers } | { problem: string } {
  const answers: Answers = {};
  for (const q of questions) {
    if (q.kind === "files") {
      if (files[q.key]?.length) answers[q.key] = files[q.key];
      continue;
    }
    const text = (typed[q.key] ?? "").trim();
    if (!text) continue;
    if (q.kind === "amount") {
      const paise = paiseFromRupeeInput(text);
      if (paise === null) return { problem: `"${q.words}": type the amount in rupees, for example 1250 or 1,25,000.` };
      answers[q.key] = paise;
    } else if (q.kind === "number") {
      if (!/^\d{1,12}(\.\d{1,3})?$/.test(text)) return { problem: `"${q.words}": type a number, for example 120.` };
      answers[q.key] = text;
    } else answers[q.key] = text;
  }
  return { answers };
}

/** The questions under their headings, in order; a heading that comes back later starts a new group, as it was written. */
export function bySection<T extends { section?: string | null }>(rows: readonly T[]): { section: string | null; rows: T[] }[] {
  const out: { section: string | null; rows: T[] }[] = [];
  for (const r of rows) {
    const section = r.section ?? null, last = out[out.length - 1];
    if (last && last.section === section) last.rows.push(r); else out.push({ section, rows: [r] });
  }
  return out;
}

const STATES: Record<string, string> = {
  sent: "Sent, not started", started: "Started, not sent", answered: "Answered", answering_again: "Answered, and being changed", closed: "Closed",
};
export const stateWords = (state: string): string => STATES[state] ?? state;

/** A list's own words for the period it is about: a year or a month, from the "2026-27" or "2026-11" it is stored as. */
export function periodWords(period: string | null | undefined, purpose: string, monthOf: (ym: string) => string): string {
  if (!period) return "";
  return purpose === "gst" ? monthOf(period) : `FY ${period}`;
}

/** A question as the firm writes it, with a name of its own made from where it stands. */
export function newQuestion(existing: readonly Question[]): Question {
  let n = existing.length + 1;
  while (existing.some((q) => q.key === `q${n}`)) n += 1;
  return { key: `q${n}`, kind: "yes_no", words: "", required: false };
}

/** Take a question out, and every condition that hung from it: a question that depended on it is then always asked. */
export function without(questions: readonly Question[], key: string): Question[] {
  return questions.filter((q) => q.key !== key).map((q) => (q.only_if?.key === key ? { ...q, only_if: undefined } : q));
}

/** The questions as they are saved: an empty line typed among the choices is not a choice. */
export function tidied(questions: readonly Question[]): Question[] {
  return questions.map((q) => (q.kind === "choice" ? { ...q, choices: (q.choices ?? []).map((c) => c.trim()).filter(Boolean) } : q));
}

/** The earlier questions a question may depend on, each with what it may be answered. */
export function mayDependOn(questions: readonly Question[], at: number): { key: string; words: string; answers: string[] }[] {
  return questions.slice(0, at).filter((q) => q.kind === "yes_no" || q.kind === "choice")
    .map((q) => ({ key: q.key, words: q.words, answers: q.kind === "yes_no" ? ["yes", "no"] : (q.choices ?? []).filter((c) => c.trim()) }));
}

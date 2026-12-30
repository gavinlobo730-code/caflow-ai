import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { answersFrom, askedQuestions, bySection, mayDependOn, newQuestion, periodWords, tidied, typedFrom, without, type Question } from "./answers.ts";

const V = JSON.parse(readFileSync(join(import.meta.dirname, "..", "..", "..", "..", "shared", "questionnaire-vectors.json"), "utf8")) as { questions: Question[]; cases: { answers: Record<string, string>; asked: string[] }[] };
const Q: Question[] = [{ key: "sold", kind: "yes_no", words: "Sold?" }, { key: "rent", kind: "amount", words: "Rent" }, { key: "days", kind: "number", words: "Days" },
  { key: "papers", kind: "files", words: "Papers" }, { key: "on", kind: "date", words: "On" }];

test("the questions asked are the ones the server asks, on the examples both suites read", () => {
  assert.ok(V.cases.length >= 5);
  for (const c of V.cases) assert.deepEqual(askedQuestions(V.questions, c.answers).map((q) => q.key), c.asked, JSON.stringify(c.answers));
});

test("what is typed becomes the answers, an empty box is left out, and one that cannot be read is named", () => {
  const made = answersFrom(Q, { sold: "yes", rent: "1,25,000", days: "120", on: "2026-10-05" }, { papers: ["d1"] });
  assert.deepEqual(made, { answers: { sold: "yes", rent: 12500000, days: "120", on: "2026-10-05", papers: ["d1"] } });
  assert.deepEqual(answersFrom(Q, { rent: " " }, { papers: [] }), { answers: {} });
  for (const [typed, says] of [[{ rent: "12,5000" }, "Rent"], [{ days: "many" }, "Days"]] as const) {
    const got = answersFrom(Q, typed as Record<string, string>, {});
    assert.ok("problem" in got && got.problem.includes(says));
  }
});

test("the boxes come back as the server's answers", () => {
  assert.deepEqual(typedFrom(Q, { sold: "no", rent: 50, papers: ["d1"] }), { sold: "no", rent: "0.50" });
});

test("a question taken out frees the ones that hung from it, and one may depend only on an earlier yes, no or choice", () => {
  assert.deepEqual(without(V.questions, "a").map((q) => [q.key, q.only_if?.key]), [["b", undefined], ["c", "b"], ["d", undefined]]);
  assert.deepEqual(mayDependOn(V.questions, 3).map((q) => [q.key, q.answers]), [["a", ["yes", "no"]], ["b", ["x", "y"]]]);
  assert.deepEqual(mayDependOn(V.questions, 0), []);
  const one = newQuestion([{ ...newQuestion([]), key: "q2" }]);
  assert.equal(one.key, "q3");
  assert.deepEqual(tidied([{ key: "a", kind: "choice", words: "A", choices: [" x ", "", "y"] }, { key: "b", kind: "words", words: "B" }]).map((q) => q.choices), [["x", "y"], undefined]);
});

test("the groups follow the headings and a period reads as a year or a month", () => {
  assert.deepEqual(bySection([{ section: "A" }, { section: "A" }, {}, { section: "A" }]).map((g) => [g.section, g.rows.length]), [["A", 2], [null, 1], ["A", 1]]);
  assert.equal(periodWords("2026-27", "itr", () => "x"), "FY 2026-27");
  assert.equal(periodWords("2026-11", "gst", (m) => `month ${m}`), "month 2026-11");
  assert.equal(periodWords(null, "gst", () => "x"), "");
});

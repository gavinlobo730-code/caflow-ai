/**
 * What a quarterly statement calls its own figures. Three of the four report tax DEDUCTED from the people paid; 27EQ (Form 143 from FY 2026-27) reports income tax
 * COLLECTED from buyers on the sales invoices (POST-A-590). One screen shows them all, and a collection is never called a deduction.
 */
export interface StatementWords { taken: string; deposited: string; people: string; person: string; verb: "deducted" | "collected"; }

const DEDUCTED: StatementWords = { taken: "TDS deducted", deposited: "TDS deposited", people: "Deductees", person: "Deductee", verb: "deducted" };
const COLLECTED: StatementWords = { taken: "TCS collected", deposited: "TCS deposited", people: "Buyers", person: "Buyer", verb: "collected" };

export const statementWords = (returnType: string): StatementWords => (returnType === "27EQ" ? COLLECTED : DEDUCTED);

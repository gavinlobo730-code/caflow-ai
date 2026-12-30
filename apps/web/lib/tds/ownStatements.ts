/**
 * Tax a client pays with a statement of its own: property, rent, a large contract, a virtual digital asset (POST-A-592). Every figure, date and sentence is the
 * server's; these are the boxes a person fills for each kind, and what turns them into what is sent.
 */
import { bpsFromPercentInput, paiseFromRupeeInput, rupeeInputFromPaise, unreadableBoxesSentence, type TypedBox } from "../money/rupeeInput.ts";
import type { AssetFacts, AssetPayee, Body, ContractFacts, ContractPayee, NonResidentPayee, PropertyFacts, PropertyPayee, RentFacts, RentPayee } from "../api/contract.ts";

/** What is sent, and what the boxes of each kind may be called: the names the server's own models have, so a box cannot be filled in and lost (POST-A-033). */
export type Statement = Body<"POST /api/tds/challan-statements/{client_id}">["statement"];
export type StatementKind = Statement["kind"];
type FactsOf = { property: PropertyFacts; property_non_resident: PropertyFacts; rent: RentFacts; contract: ContractFacts; virtual_asset: AssetFacts };
type PayeeOf = { property: PropertyPayee; property_non_resident: NonResidentPayee; rent: RentPayee; contract: ContractPayee; virtual_asset: AssetPayee };

export interface PreparedPayee {
  name: string; base_paise: number | null; rate_bps: number | null; tax_paise: number | null; why: string; asks: string[];
  ways: { key: string; words: string; base_paise: number; tax_paise: number; chosen: boolean }[];
}
export interface Prepared {
  label: string; section: string; form: string; schedule: string | null; year: string; refused: string | null; payees: PreparedPayee[]; tax_paise: number | null; asks: string[]; notes: string[];
  due_date: string | null; certificate: { form: string; due_date: string } | null;
  late: { parts: { what: string; paise: number; words: string }[]; interest_paise: number; fee_paise: number; to: string; running: boolean } | null;
}
export interface FormPart { title: string; rows: { number: string | null; label: string; value: string | null }[] }
export type Said = Record<string, string | number | boolean | null | OtherPayer[] | undefined>;
export interface OtherPayer { name: string; pan: string | null; share_bps: number }
export interface OwnStatement {
  id: string; kind: StatementKind; event_on: string; deducted_on: string | null; status: "draft" | "filed"; acknowledgement_no: string | null; filed_on: string | null; paid_on: string | null;
  bsr_code: string | null; challan_serial: string | null; facts: Said; payees: Said[]; prepared: Prepared; boxes: FormPart[];
}
export interface OwnStatements { payer: { name: string | null; pan: string | null; address: string | null; email: string | null; phone: string | null; entity_type: string | null }; is_a_person_or_huf: boolean; statements: OwnStatement[] }

/** What each box holds: text, rupees, a percentage, a day, a yes or no, a whole number, or one of a list. */
export interface Box<K extends string = string> {
  key: K; label: string; how: "text" | "money" | "percent" | "day" | "yes_no" | "count" | "choice"; hint?: string; choices?: readonly (readonly [string, string])[]; wide?: boolean;
  /** Asked only where another box says so. */
  when?: (typed: Typed) => boolean; required?: boolean;
}
export type Typed = Record<string, string>;

export const KINDS: readonly { key: StatementKind; label: string; payee: string; payers: string | null; day: string }[] = [
  { key: "property", label: "Land or a building bought", payee: "Seller", payers: "buyer", day: "Day the price was credited or paid, whichever came first" },
  { key: "rent", label: "Rent paid by an individual or a HUF", payee: "Landlord", payers: "tenant", day: "Day the last month's rent was credited or paid, whichever came first" },
  { key: "contract", label: "Contractor, broker or professional paid by an individual or a HUF", payee: "Person paid", payers: null, day: "Day of the payment or credit, whichever came first" },
  { key: "virtual_asset", label: "Virtual digital asset (crypto) bought", payee: "Seller", payers: null, day: "Day of the payment or credit, whichever came first" },
  { key: "property_non_resident", label: "Land or a building bought from a non-resident", payee: "Seller", payers: "buyer", day: "Day the price was credited or paid, whichever came first" },
];
export const kindOf = (key: StatementKind) => KINDS.find((k) => k.key === key) ?? KINDS[0];

const LIMIT = "Business receipts over ₹1 crore, or professional receipts over ₹50 lakh.";
const later = (t: Typed) => t.mode === "subsequent" || t.mode === "last";
const PROPERTY_FACTS: readonly Box<keyof PropertyFacts>[] = [
  { key: "property_address", label: "Address of the property", how: "text", wide: true },
  { key: "property_type", label: "What it is", how: "choice", choices: [["building", "A building or part of one"], ["land", "Land, not agricultural"], ["agricultural", "Agricultural land away from a town"]] },
  { key: "consideration_paise", label: "Whole price (₹)", how: "money", hint: "For the whole property, with car parking, club, water, electricity, maintenance and advance charges." },
  { key: "stamp_value_paise", label: "Whole stamp duty value (₹)", how: "money", hint: "For the whole property." },
  { key: "agreement_date", label: "Date of agreement", how: "day" },
  { key: "registration_date", label: "Date of registration", how: "day" },
  { key: "mode", label: "How it is paid", how: "choice", required: true, choices: [["lumpsum", "In one payment"], ["first", "First instalment"], ["subsequent", "A later instalment"], ["last", "Last instalment"]] },
  { key: "previous_acknowledgement", label: "Acknowledgement of the instalment before", how: "text", when: later },
];
export const FACTS: { [K in StatementKind]: readonly Box<keyof FactsOf[K] & string>[] } = {
  property: PROPERTY_FACTS,
  property_non_resident: PROPERTY_FACTS,
  rent: [
    { key: "over_the_limit", label: "Was the client's business or profession over the limit in the year before?", how: "yes_no", hint: LIMIT, wide: true },
    { key: "property_address", label: "Address of the property", how: "text", wide: true },
    { key: "property_type", label: "What it is", how: "choice", choices: [["building", "A building"], ["land", "Land"], ["both", "Land and a building"]] },
    { key: "months", label: "Months rented in the year", how: "count" },
    { key: "because", label: "Deducted now because", how: "choice", choices: [["year_end", "The year is ending"], ["tenancy_end", "The tenancy is ending"]] },
    { key: "year_rent_paise", label: "Rent of the year (₹)", how: "money", hint: "The whole rent, for all tenants and landlords together." },
    { key: "highest_month_rent_paise", label: "Rent of the dearest month (₹)", how: "money" },
    { key: "last_month_rent_paise", label: "Rent of the last month (₹)", how: "money" },
    { key: "rent_of_months_over_paise", label: "Rent of only the months over ₹50,000 (₹)", how: "money", hint: "Leave empty to tax the whole year's rent." },
  ],
  contract: [
    { key: "must_deduct_otherwise", label: "Does the client have to deduct on this under the ordinary rules for contractors, brokers and professionals?", how: "yes_no", wide: true,
      hint: `Usually yes where the year before was over the limit and the payment is for the business. ${LIMIT}` },
  ],
  virtual_asset: [
    { key: "over_the_limit", label: "Was the client's business or profession over the limit in the year before?", how: "yes_no", hint: LIMIT, wide: true },
    { key: "transaction", label: "How it is paid", how: "choice", choices: [["cash", "In money"], ["in_kind", "In kind or in another asset"]] },
  ],
};

const PERSON: readonly Box<keyof RentPayee & keyof ContractPayee & keyof AssetPayee>[] = [
  { key: "name", label: "Name", how: "text", required: true },
  { key: "pan_state", label: "PAN", how: "choice", required: true, choices: [["valid", "Given, and it works"], ["missing", "Not given"], ["inoperative", "Given, but it does not work"]] },
  { key: "pan", label: "PAN number", how: "text", when: (t) => t.pan_state !== "missing" },
  { key: "phone", label: "Phone", how: "text" },
  { key: "email", label: "E-mail", how: "text" },
];
const SHARE: Box<keyof RentPayee> = { key: "share_bps", label: "Their share (%)", how: "percent", required: true };
const CERTIFICATE: readonly Box<keyof ContractPayee & keyof RentPayee>[] = [
  { key: "certificate_no", label: "Lower-rate certificate number", how: "text", hint: "Only if they have one." },
  { key: "certificate_rate_bps", label: "Rate on the certificate (%)", how: "percent" },
];
const PAID: readonly Box<keyof PropertyPayee>[] = [
  { key: "paid_paise", label: "Paid to them now (₹)", how: "money", required: true, hint: "The client's payment to this person." },
  { key: "previous_paise", label: "Paid to them in earlier instalments (₹)", how: "money", when: later },
  { key: "previous_base_paise", label: "Amount tax was deducted on earlier (₹)", how: "money", when: later, hint: "Leave empty if it was the amount paid." },
];
const EARLIER: readonly Box<keyof ContractPayee & keyof AssetPayee>[] = [
  { key: "earlier_paise", label: "Paid to them earlier since 1 April (₹)", how: "money" },
  { key: "earlier_taxed_paise", label: "Of that, taxed already (₹)", how: "money" },
];
export const PAYEE: { [K in StatementKind]: readonly Box<keyof PayeeOf[K] & string>[] } = {
  property: [...PERSON, SHARE, ...PAID, ...CERTIFICATE],
  rent: [...PERSON, SHARE, ...CERTIFICATE],
  contract: [...PERSON,
    { key: "nature", label: "What for", how: "choice", choices: [["contract", "Work under a contract"], ["commission", "Commission or brokerage"], ["professional", "Professional fee"]] },
    { key: "agreement_date", label: "Date of contract", how: "day" }, { key: "paid_paise", label: "Paid to them now (₹)", how: "money", required: true }, ...EARLIER, ...CERTIFICATE],
  virtual_asset: [...PERSON,
    { key: "transfer_date", label: "Date of transfer", how: "day" }, { key: "total_value_paise", label: "Whole price (₹)", how: "money" }, { key: "cash_paise", label: "Paid in money (₹)", how: "money" },
    { key: "in_kind_paise", label: "Paid in kind (₹)", how: "money" }, { key: "exchange_paise", label: "Paid in another asset (₹)", how: "money" }, ...EARLIER,
    ...([["tax_paid_paise", "Tax paid before the asset was released (₹)", "money"], ["tax_paid_on", "Day that tax was paid", "day"], ["tax_paid_bsr", "BSR code of that payment", "text"],
      ["tax_paid_serial", "Challan serial number", "text"]] as const).map(([key, label, how]): Box<keyof AssetPayee> => ({ key, label, how, when: (t) => t.transaction === "in_kind" })), ...CERTIFICATE],
  property_non_resident: [...PERSON, SHARE,
    { key: "status_code", label: "Who they are", how: "choice", choices: [["02", "A person"], ["03", "A Hindu undivided family"], ["01", "A foreign company"], ["07", "A firm"], ["04", "An association of persons"],
      ["05", "An association of companies only"], ["06", "A co-operative society"], ["08", "A body of individuals"], ["09", "An artificial juridical person"], ["10", "Another kind"]] },
    { key: "address", label: "Address in their own country", how: "text", wide: true }, { key: "residency_certificate_no", label: "Tax residency certificate number", how: "text" },
    { key: "tax_id_abroad", label: "Tax number in their own country", how: "text" }, ...PAID,
    { key: "taxable_paise", label: "Amount the tax is taken on (₹)", how: "money", hint: "Leave empty for the whole payment. A certificate may allow less." },
    { key: "rate_bps", label: "Rate, with surcharge and cess (%)", how: "percent" },
    { key: "gains", label: "Kind of gain", how: "choice", choices: [["long_term", "Long-term"], ["short_term", "Short-term"]] },
    { key: "opted_out", label: "Are they opting out of the new tax regime?", how: "yes_no" },
    { key: "certificate_no", label: "Their certificate number", how: "text", hint: "Section 395(1), only if they have one." }, { key: "payer_certificate_no", label: "The client's certificate number", how: "text", hint: "Section 395(2), only if the client has one." },
    { key: "form_145_acknowledgement", label: "Form 145 acknowledgement", how: "text" }],
};

/** A stored value as its box shows it. */
export function typedFrom(box: Box, value: unknown): string {
  if (value === null || value === undefined) return "";
  if (box.how === "money") return rupeeInputFromPaise(value as number);
  if (box.how === "percent") return String((value as number) / 100);
  if (box.how === "yes_no") return value ? "yes" : "no";
  return String(value);
}

export function startingPayee(kind: StatementKind, from?: Said): Typed {
  return Object.fromEntries(PAYEE[kind].map((b) => [b.key, from ? typedFrom(b, from[b.key]) : b.key === "share_bps" ? "100" : b.key === "pan_state" ? "valid" : ""]));
}
export function startingFacts(kind: StatementKind, from?: Said): Typed {
  return Object.fromEntries(FACTS[kind].map((b) => [b.key, from ? typedFrom(b, from[b.key]) : b.key === "mode" ? "lumpsum" : ""]));
}

/** The boxes on the screen now: one that another box switched off is not asked, and what is in it is not sent. */
export const asked = (boxes: readonly Box[], typed: Typed): Box[] => boxes.filter((b) => !b.when || b.when(typed));

function sent(box: Box, typed: string): string | number | boolean | null {
  const text = typed.trim();
  if (!text) return null;
  if (box.how === "money") return paiseFromRupeeInput(text);
  if (box.how === "percent") return bpsFromPercentInput(text);
  if (box.how === "yes_no") return text === "yes";
  if (box.how === "count") return Number.parseInt(text, 10);
  return text;
}
export const whatIsSent = (boxes: readonly Box[], typed: Typed): Record<string, string | number | boolean | null> =>
  Object.fromEntries(asked(boxes, typed).map((b) => [b.key, sent(b, typed[b.key] ?? "")]));

const readable = (prefix: string, boxes: readonly Box[], typed: Typed): TypedBox[] =>
  asked(boxes, typed).filter((b) => b.how === "money" || b.how === "percent").map((b) => [`${prefix}${b.label}`, typed[b.key] ?? "", b.how === "percent" ? "percent" : "amount"]);

/** What stops this being sent, in words: an amount nobody can read, or a box that has to be filled. */
export function whatIsWrong(kind: StatementKind, facts: Typed, payees: readonly Typed[], others: readonly Typed[]): string | null {
  const who = (i: number) => (payees.length > 1 ? `${kindOf(kind).payee} ${i + 1}, ` : "");
  const unreadable = unreadableBoxesSentence([...readable("", FACTS[kind], facts), ...payees.flatMap((p, i) => readable(who(i), PAYEE[kind], { ...facts, ...p })),
    ...others.map((o, i): TypedBox => [`Other ${kindOf(kind).payers ?? "payer"} ${i + 1}, share`, o.share_bps ?? "", "percent"])]);
  if (unreadable) return unreadable;
  if (FACTS[kind].some((b) => b.how === "count" && (facts[b.key] ?? "").trim() && !/^\d{1,2}$/.test(facts[b.key].trim()))) return "Months rented in the year: type a whole number from 1 to 12.";
  for (const [i, p] of payees.entries()) {
    const empty = asked(PAYEE[kind], { ...facts, ...p }).find((b) => b.required && !(p[b.key] ?? "").trim());
    if (empty) return `${who(i)}${empty.label}: this has to be filled.`;
  }
  if (others.some((o) => !(o.name ?? "").trim() || !(o.share_bps ?? "").trim())) return `Type the name and share of every other ${kindOf(kind).payers ?? "payer"}, or take the line out.`;
  return null;
}

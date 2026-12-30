"use client";

/**
 * What the client Purchases screen and the tabs it loads on demand share (POST-A-133): the money formatter, the financial year's
 * bounds, today's date in India, the look-up of the bills a note import names, the status colours, the TDS section names and the
 * vendor and currency shapes. Moved here, unchanged, when the Vendors, Payments and note tabs left the page.
 */
import { getSupabaseClient } from "@/lib/supabase/client";
import { formatPaise } from "@/lib/services/formatting";
import type { ImportRow } from "@/components/CsvImportModal";
import { type OriginalDocRef } from "@/lib/imports/mappers";
import { todayIstISO } from "@/lib/dates/format";

// Shared money formatter (paise → ₹). Preserves the sign so a negative amount
// never renders as positive (audit M15).
export function fmt(paise: number): string {
  return paise === 0 ? "—" : formatPaise(paise);
}

export function fyRange(fy: string): { start: string; end: string } {
  const [y] = fy.split("-");
  const yr = parseInt(y);
  return { start: `${yr}-04-01`, end: `${yr + 1}-03-31` };
}

/** apex-sales-purchases-10: Debit Notes and Credit Notes used to load the
 * client's WHOLE bill register on every mount of the tab, purely so an
 * import's bill_no column could be resolved — for a client with a large
 * purchase volume, opening an empty note tab paged the entire bill table.
 * Resolves only the bill numbers the uploaded rows actually reference, right
 * before building the notes, chunked so the .in() filter stays within a
 * reasonable URL length on a large CSV. */
export async function lookupOriginalBills(clientId: string, rows: ImportRow[]): Promise<OriginalDocRef[]> {
  const billNos = Array.from(new Set(
    rows.map((r) => (r.bill_no ?? "").trim()).filter(Boolean)
  ));
  if (billNos.length === 0) return [];
  const supabase = getSupabaseClient();
  const out: OriginalDocRef[] = [];
  const CHUNK = 200;
  for (let i = 0; i < billNos.length; i += CHUNK) {
    const { data } = await supabase
      .from("purchase_bills")
      .select("id, bill_no, vendor_id, is_interstate, txn_currency")
      .eq("client_id", clientId)
      .in("bill_no", billNos.slice(i, i + CHUNK));
    for (const r of (data ?? []) as Array<{ id: string; bill_no: string | null; vendor_id: string; is_interstate: boolean; txn_currency: string | null }>) {
      if (r.bill_no) out.push({ id: r.id, no: r.bill_no, partyId: r.vendor_id, isInterstate: r.is_interstate, currency: r.txn_currency });
    }
  }
  return out;
}

export function toDate(): string {
  return todayIstISO();
}

// ── Status badge ───────────────────────────────────────────────────────────

export const STATUS_COLORS: Record<string, string> = {
  draft: "bg-ps-muted text-ps-label",
  received: "bg-state-working-surface text-state-working",
  partially_paid: "bg-state-attention-surface text-state-attention",
  paid: "bg-state-ready-surface text-state-ready",
  // A settled fact, not a failure: `done`, as the bill's own drawer draws it.
  cancelled: "bg-state-done-surface text-state-done",
  issued: "bg-state-working-surface text-state-working",
};

// ── TDS section options ────────────────────────────────────────────────────

/** The NAME of each TDS section a supplier may be marked with, for the picker on a client's Vendors form. WHICH sections are
 *  offered is the server's answer (`GET /api/tds/sections`, filtered on its own `vendor_eligible`), never this map: a section
 *  missing here is offered under its bare number. Moved here from the firm's Supplier Master when POST-A-678 merged that screen
 *  into the Vendors form, which until then offered a fixed list of eight and could not reach the clauses of s.194I and s.194J.
 */
export const TDS_SECTION_NAMES: Record<string, string> = {
  // NAMES ONLY — no rates. Two of the rates that used to be in these labels
  // were simply wrong: §194D and §194H both read "(5%)" when the Finance
  // (No. 2) Act 2024 put §194H at 2% and §194D at 2% for an individual and 10%
  // for a company. A CA picks a section by reading this list, so a stale
  // percentage here is a wrong number at the moment of the decision.
  //
  // A rate cannot honestly be shown next to a section anyway: §194C is 1% or
  // 2% depending on whether the payee is an individual or a company, every
  // rate is floored at 20% by §206AA when no PAN is on file, and below the
  // section's threshold the rate is nil. The engine resolves all of that from
  // the vendor when the bill is priced.
  //
  // s.192 IS DELIBERATELY ABSENT. It was here, and it was the worst entry in
  // the list: section_rates.py holds it as a SENTINEL (0/0/0) so that lookups
  // succeed, because salary is slab-based and computed by Payroll. So a vendor
  // set to s.192 did not fail — it saved every bill with NIL withholding, a
  // stored rate of 0, and no register row and no gap, because nothing was
  // deducted. A section the engine cannot honestly answer for is now refused
  // at the vendor master (domain/tds/residency.deduction_section_refusal), and
  // the server's list says so in `vendor_eligible`.

  "193": "Interest on Securities", "194": "Dividends", "194A": "Interest (other than securities)",
  "194B": "Lottery/Game Winnings", "194C": "Contractor", "194D": "Insurance Commission",
  "194G": "Lottery Commission", "194H": "Commission/Brokerage", "194I": "Rent",
  "194J": "Professional/Technical Fees", "194K": "Mutual Fund Income",
  "194LA": "Compensation on Land Acquisition", "194Q": "Purchase of Goods",
  // The clauses of s.194I and s.194J (TDS-22). Wording from the Income Tax
  // Department's own ITR-6 AY 2026-27 schema, which is what the backend
  // registry's clause keys are sourced from —
  // apps/api/domain/income_tax/schemas/ITR6_2026_Main_V1.0.json.
  //
  // The (a) limbs are charged at the lower rate the registry holds (TDS-22);
  // choosing one records the clause on the 26Q row and withholds at it. The
  // bare section withholds at the higher rate and says so on the bill:
  // GET /api/tds/sections carries `rate_gap`, and the computed bill's `why`
  // relays the same sentence. Nothing here states a percentage. A film
  // royalty and a payee engaged only in operating a call centre are in 194J(a)
  // (Income-tax Act 1961 s. 194J(1) and its last proviso; Income-tax Act 2025
  // s. 393(1) Table Sl. No. 6(iii); POST-A-613, POST-A-732).
  "194I(A)": "Rent — plant, machinery or equipment",
  "194I(B)": "Rent — land, building, furniture or fittings",
  "194J(A)": "Fees for technical services, film royalty or a call-centre operator",
  "194J(B)": "Professional fees or other royalty",
  // s.194J(1)(ba), a director's remuneration, fees or commission: its own key since POST-A-722, because the Act gives it no limit.
  "194J(BA)": "Director's remuneration, fees or commission",
};

export interface CurrencyOption {
  code: string;
  symbol: string | null;
  display_name: string | null;
  minor_unit: number;
}

export interface Vendor {
  id: string;
  name: string;
  gstin: string | null;
  tds_applicable: boolean;
  tds_section: string | null;
  tds_rate_bps: number;
}

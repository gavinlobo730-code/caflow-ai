/**
 * Payroll types and helpers shared by the firm rail and the People screen.
 *
 * WHY THIS FILE EXISTS
 *
 * /payroll and /payroll/people are two pages over one roster. Everything below
 * lived in /payroll/page.tsx while there was only one page; copying it into the
 * second one is exactly how the salary register and the ECR each ended up
 * implemented twice, once per surface, with only one of them right.
 *
 * Nothing here computes a figure. The roster's monthly gross is the server's
 * (`full_month_gross_paise` on each row of GET /api/payroll/employees): the
 * browser used to add basic, HRA and DA itself, with float arithmetic and under
 * the label "CTC", and a copy of a calculation is the thing that drifts from it.
 */

// ── Types ──────────────────────────────────────────────────────────────────

export type Client = { id: string; client_name: string };

export type Employee = {
  /** The team sign-in (`users.id`) this employee of the firm's OWN payroll is linked to (POST-A-540); null or absent = none. */
  staff_user_id?: string | null;
  // Set by the portal invite flow (migration 264); absent on older rows.
  portal_enabled?: boolean;
  id: string;
  firm_id: string;
  client_id: string;
  name: string;
  pan: string;
  designation: string;
  basic_paise: number;
  hra_percent: number;
  da_percent: number;
  other_allowances_paise: number;
  // Optional fixed components. The one employee form does not capture them —
  // they are set through EmployeeDrawer's salary revision, which records the
  // whole component set AS AT A DATE so arrears have something to compute
  // from — and the backend slip folds all of them into gross. They are read
  // here as stored; nothing in the browser adds them up (see below).
  //
  // (This used to say "an employee created via the per-client payroll page can
  // carry them", which described the second form PAY-13 deleted.)
  lta_paise?: number;
  medical_paise?: number;
  special_allowance_paise?: number;
  // What the employee's recorded rates add up to for a FULL month, computed by
  // the server with the slip's own rounding: no attendance loss and no one-time
  // earnings, so it is neither a month's pay nor the cost to company. null = the
  // server could not read a component; absent = an API that predates the field.
  // Both are shown as "—", never as a zero.
  full_month_gross_paise?: number | null;
  pf_applicable: boolean;
  esi_applicable: boolean;
  pt_applicable?: boolean;
  pt_state?: string | null;
  // POST-A-885, migration 939: for an employee in Tamil Nadu, whose professional tax it is, and the income Greater Chennai's is read against.
  pt_local_body?: "greater_chennai" | "elsewhere" | null;
  pt_half_yearly_income_paise?: number | null;
  pt_half_yearly_income_fy?: string | null;
  // POST-A-934, migration 947: why the State's Labour Welfare Fund Act leaves this employee out. Null = counted.
  lwf_left_out_as?: string | null;
  gender?: string | null;
  // 'active' | 'resigned' | 'terminated' (payroll_employees.status). Absent on
  // rows created before the roster started returning it — treat as active.
  status?: string;
  // The statutory identifiers. All have existed on payroll_employees and in
  // EmployeeIn for some time; nothing collected them, so three finished
  // statutory builders had no way to be fed.
  uan?: string | null;
  esi_number?: string | null;
  joining_date?: string | null;
  department?: string | null;
  /** The cost centre this person's pay is charged to (POST-A-965). */
  cost_centre_id?: string | null;
  bank_account_no?: string | null;
  bank_ifsc?: string | null;
  bank_name?: string | null;
  // The two statutory exceptions, both `NOT NULL DEFAULT true` on the table
  // (migrations 295 and 298) and both read by the engine while nothing could
  // write them (PAY-12). Optional here because a row selected before this
  // shipped will not carry them and `?? true` is the column's own default.
  eps_eligible?: boolean;
  // POST-A-521, migration 845: the member opted to defer drawing pension and continue contributions to 60 (EPS 2026 para 12(9)).
  eps_deferred_to_60?: boolean;
  // POST-A-746, migration 847: the start of the contribution period from which rule 19(2) relieves the employer's ESI share. null = not recorded.
  esi_disability_relief_from?: string | null;
  // POST-B-145, migration 883: recorded as a person with disability, so the ESI wage limit is Rs 25,000 a month. false / absent = not recorded.
  person_with_disability?: boolean;
  gratuity_act_covered?: boolean;
  // Fixed-term employment (POST-A-526, migration 770): gratuity on one year under the contract, not five. null / absent = never recorded.
  fixed_term_employment?: boolean | null;
  fixed_term_end_date?: string | null;
  // The employer's recorded ELECTION to contribute PF on actual wages above the
  // ceiling (payroll-22, migration 477; paragraph 9(4) of the Employees' Provident
  // Funds Scheme, 2026). null / absent = never recorded, which is the ceiling; true =
  // elected; false = recorded and withdrawn. The browser never decides whether
  // it applies to a month — the server does, and stamps the slip.
  pf_on_actual_wages?: boolean | null;
  pf_on_actual_wages_from?: string | null;
  pf_on_actual_wages_reference?: string | null;
  // PAY-13: the three the CLIENT workspace's own form held and this one's did
  // not, now on the single shared form. `aadhaar_last4` is four digits and
  // never twelve — models/payroll.py: "The full value must never reach the
  // backend" — so it is a display value here, not something to edit in place.
  employee_code?: string | null;
  date_of_birth?: string | null;
  aadhaar_last4?: string | null;
};

export type PayrollRun = {
  id: string;
  firm_id: string;
  client_id: string;
  month: string;
  status: string;
  generated_at: string;
  total_gross_paise?: number;
  total_net_paise?: number;
  /** Migration 329. EDLI and the EPF administrative charge are employer costs
   *  OUTSIDE the 12%, and the admin charge is floored at ₹500 per
   *  ESTABLISHMENT per month — so the figure owed is a property of the RUN and
   *  cannot be reconstructed by adding up payslips. Three members at ₹60 each
   *  owe ₹500, not ₹180. */
  total_edli_paise?: number;
  total_pf_admin_paise?: number;
  headcount?: number;
  paid_at?: string | null;
  payment_reference?: string | null;
};

export type PayrollSlip = {
  id: string;
  run_id: string;
  employee_id: string;
  gross_paise: number;
  pf_employee_paise: number;
  esi_employee_paise: number;
  pt_paise: number;
  tds_paise: number;
  net_paise: number;
  // The EMPLOYER side, stored on the slip by the run (migration 295 and its
  // neighbours) rather than recomputed anywhere. The EPS share is capped on its
  // OWN ceiling and EPF absorbs the rest, EDLI and the admin charge are the
  // employer's other two EPF costs, and all of it is what posted to the ledger.
  // A screen that recalculated any of it would be a second implementation of a
  // statutory split — which is exactly what this page used to be.
  pf_employer_paise?: number;
  pf_employer_eps_paise?: number;
  pf_employer_epf_paise?: number;
  edli_paise?: number;
  pf_admin_paise?: number;
  esi_employer_paise?: number;
  // True when this slip's PF was computed on ACTUAL wages above the ceiling by
  // the employer's election (migration 477). Absent on rows written before it.
  pf_on_actual_wages?: boolean;
  /** How much of `pf_employee_paise` is the employee's own voluntary contribution (POST-A-806). */
  pf_voluntary_paise?: number;
  employee?: Employee;
  run?: PayrollRun;
};
// ── Paise helpers ─────────────────────────────────────────────────────────

export function fmtRs(paise: number): string {
  const rupees = Math.floor(paise / 100);
  const p = paise % 100;
  return `₹${rupees.toLocaleString("en-IN")}.${p.toString().padStart(2, "0")}`;
}

/* rsToP — `Math.round(rs * 100)` — was deleted on 2026-09-04 along with its
 * last caller. It is the second half of the forbidden form: parseFloat turns
 * "1,25,000" into 1, and this turned the 1 into 100 paise without complaint.
 * paiseFromRupeeInput builds the paise digit string instead and never
 * multiplies, so there is nothing here to bring back.
 */

/** What a failed request said: `request()` throws the server's own sentence, or the product's where the server gave none. */
export function apiErr(e: unknown, fallback: string): string {
  return (e instanceof Error && e.message) || fallback;
}

// Professional Tax states offered on the employee form. The server computes
// PT (routers/payroll.py; the frontend computes none — see R2.10) for the
// states domain/payroll/professional_tax.MODELLED_STATES names, and a test holds
// this list to it. Three of them go by the year's salary or income and not the
// month's (POST-A-935). In Tamil Nadu each city or town charges its own
// (POST-A-732), so the form asks where the employee works: Greater Chennai's is
// built in (POST-A-885), and anywhere else a run deducts nothing and names the
// gap unless the firm records the slabs in Settings.
export const PT_STATES = [
  { code: "NONE", label: "No Professional Tax" },
  { code: "MH", label: "Maharashtra — Rs 175/200/mo (Feb Rs 300); women ≤ Rs 25k exempt" },
  { code: "KA", label: "Karnataka — Rs 200/month if ≥ Rs 25,000 (Feb Rs 300)" },
  { code: "WB", label: "West Bengal — Rs 100 to 208/month above Rs 20,000 (from October 2026)" },
  { code: "AP", label: "Andhra Pradesh — Rs 150/month above Rs 15,000; Rs 200 above Rs 20,000" },
  { code: "TG", label: "Telangana — Rs 150/month above Rs 15,000; Rs 200 above Rs 20,000" },
  { code: "TR", label: "Tripura — Rs 150/month above Rs 7,500; Rs 208 above Rs 15,000" },
  { code: "JH", label: "Jharkhand — by the year's salary, above Rs 3 lakh (Rs 100 to 208/month)" },
  { code: "MP", label: "Madhya Pradesh — by the year's salary, above Rs 2.25 lakh (Rs 125 to 208/month)" },
  { code: "PB", label: "Punjab — Rs 200/month if the year's income is above the tax-free limit" },
  { code: "TN", label: "Tamil Nadu — Greater Chennai only, half-yearly (August and January)" },
];

/* EMPLOYEE_IMPORT_COLUMNS is deliberately NOT here.
 *
 * The rail used to carry its own list — `basic_rs`, no `employee_code`, keys
 * that no longer match anything — beside the one in lib/imports/mappers.ts that
 * MIRRORS domain/payroll/employee_import.COLUMNS and is held to it by a parity
 * test. Two lists for one importer is the fault this whole module has been
 * unpicking; moving the stale one into a shared file would have preserved it.
 *
 * The People screen composes the real list instead: the server-mirrored columns
 * plus `client_name`, which only the firm-wide roster needs because it spans
 * clients (the per-client import takes a client_id parameter and has nothing to
 * resolve). See app/payroll/people/page.tsx.
 */


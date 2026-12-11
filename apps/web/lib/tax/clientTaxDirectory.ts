/**
 * The client's Income Tax tools, one list for its landing page and for the list beside every Income Tax screen (POST-A-681,
 * the owner's choice of 11-12-2026, IST). Moved out of app/clients/[id]/tax/page.tsx unchanged.
 */
import {
  Calculator, FileText, RefreshCw, Landmark, TrendingUp, Percent, Layers, ArrowLeftRight, ShieldCheck,
  ClipboardList, FileSearch, Bell,
} from "lucide-react";

export const MODULES = [
  {
    id: "computation",
    title: "Tax Computation",
    desc: "Versioned computation workspace — income, disallowances, deductions, losses",
    icon: Calculator,
    href: "tax/computation",
    badge: "IT Act §40A, §43B, §80C",
  },
  {
    id: "filing",
    title: "ITR Preparation",
    desc: "Workflow: Draft → Review → Partner Review → Ready for Filing → Filed",
    icon: FileText,
    href: "tax/filing",
    // Form-agnostic on purpose — GET /api/itr/forms serves all seven forms
    // (domain/income_tax/itr_json.ITR_FORMS), and naming only four of them
    // here read as though ITR-1/2/4 (most of a practice's salaried and
    // presumptive filings) were not handled.
    badge: "ITR-1 to ITR-7",
  },
  {
    id: "26as",
    title: "26AS Reconciliation",
    desc: "Upload 26AS, match TDS credits, detect mismatches against books",
    icon: RefreshCw,
    href: "tax/26as",
    badge: "IT Act §285BB",
  },
];

// The nine tools below live under the firm-wide /income-tax tree, not under
// the pages below /clients/[id]/tax — each picks its client from its own page-local picker
// rather than from the URL segment. Linking with ?client_id= and having the
// target page read it (sweep-income-tax-hub-04) is what lets a CA reach them
// without leaving this client's workspace and re-picking the same client.
export const FIRM_TOOLS = [
  {
    id: "advance-tax",
    title: "Advance Tax",
    desc: "Instalments, §234A/B/C interest and self-assessment challans",
    icon: Landmark,
    path: "/income-tax/advance-tax",
    badge: "§207/208/234A-C",
  },
  {
    id: "capital-gains",
    title: "Capital Gains",
    desc: "Calculator and register — indexation, CII, s.54 reinvestment exemptions",
    icon: TrendingUp,
    path: "/income-tax/capital-gains",
    badge: "§45, §48, §54",
  },
  {
    id: "deductions",
    title: "Chapter VI-A / Deductions",
    desc: "80C/80D/80G/80TTA, HRA and s.24(b) planning with regime comparison",
    icon: Percent,
    path: "/income-tax/deductions",
    badge: "Chapter VI-A",
  },
  {
    id: "section-32",
    title: "Section 32 Depreciation",
    desc: "Block-of-assets depreciation, separate from the Schedule II charge",
    icon: Layers,
    path: "/income-tax/section-32",
    badge: "IT Act §32",
  },
  {
    id: "book-to-tax",
    title: "Book to Tax Bridge",
    desc: "Profit per the accounts, down to taxable income, one adjustment at a time",
    icon: ArrowLeftRight,
    path: "/income-tax/book-to-tax",
    badge: "Book-to-tax",
  },
  {
    id: "tax-audit",
    title: "Tax Audit",
    desc: "§44AB applicability, Form 3CA/3CB tracking and due dates",
    icon: ShieldCheck,
    path: "/income-tax/tax-audit",
    badge: "IT Act §44AB",
  },
  {
    id: "form-3cd",
    title: "Form 3CD",
    desc: "Statement of particulars annexed to the tax audit report",
    icon: ClipboardList,
    path: "/income-tax/tax-audit/form-3cd",
    badge: "Form 3CD",
  },
  {
    id: "ais",
    title: "AIS Reconciliation",
    desc: "Review the Annual Information Statement against the books",
    icon: FileSearch,
    path: "/income-tax/ais",
    badge: "IT Act §285BB",
  },
  {
    id: "notices",
    title: "Notices",
    desc: "IT notices, response deadlines and uploaded documents",
    icon: Bell,
    path: "/income-tax/notices",
    badge: "§143, §148, §271",
  },
];

/** The firm tools a client's Tax draws for that client, beside its list, at `tax?tool=` (a query on the existing route,
 *  decision D10). The owner's rule of 11-12-2026 (IST): a tool opens where the client is, never on another page. The other
 *  firm tools still open on their firm page with this client chosen, until each is drawn here too (POST-A-681). */
export const TOOLS_DRAWN_IN_CLIENT_TAX: readonly string[] = ["ais", "section-32", "book-to-tax"];

/** Where a firm tool opens for one client: inside the client's Tax where it is drawn there, else its firm page with the
 *  client chosen. */
export function firmToolHref(clientId: string, tool: { id: string; path: string }): string {
  return TOOLS_DRAWN_IN_CLIENT_TAX.includes(tool.id)
    ? `/clients/${clientId}/tax?tool=${tool.id}`
    : `${tool.path}?client_id=${encodeURIComponent(clientId)}`;
}

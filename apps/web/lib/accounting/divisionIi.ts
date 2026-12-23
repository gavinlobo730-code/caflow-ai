/**
 * A company's statements in the form of Schedule III Division II, for one that follows Ind AS (POST-B-342).
 *
 * The document is the server's (`domain/reporting/ind_as.build`): every line, caption, total and sentence. What this module adds is the
 * choice of unit, because the year-end statements carry each figure in paise and in the rounded unit they are printed in, and a page draws
 * one of the two for every figure on it (Division II, General Instructions, note 5).
 */

export interface StatementPart { label: string; paise: number | null; prior_paise: number | null }

/** One line as a statement draws it. `paise` is the figure in the unit of the page, which for a rounded statement is not paise. */
export interface StatementLine {
  label: string;
  paise: number;
  indent?: boolean;
  /** The corresponding amount for the immediately preceding reporting period. Schedule III asks for it for ALL items; it is null only where
   *  there is no preceding period, which is the exception for a company's first statements. */
  prior_paise?: number | null;
  /** Trade payables' two parts, micro and small enterprises and the rest (POST-A-595), as the server worked them out. A null amount is
   *  not known yet, and parts_notes says why. Absent for "All clients". */
  parts?: StatementPart[];
  parts_notes?: string[];
  is_total?: boolean;
}

export interface StatementSection {
  heading: string;
  lines: StatementLine[];
  total_paise: number;
  totalLabel?: string;
  prior_total_paise?: number | null;
}

interface Rounded { rounded?: number | null; prior_rounded?: number | null }
type ServedLine = Omit<StatementLine, "parts"> & Rounded & { code?: string; is_open?: boolean; parts?: (StatementPart & Rounded)[] };
interface ServedSection {
  heading: string; lines: ServedLine[]; total_paise: number; total_label?: string; prior_total_paise?: number | null;
  total_rounded?: number; prior_total_rounded?: number | null;
}

/** An account and the line of Division II it is on, or none yet. */
export interface PlacedAccount {
  account_id: string;
  account_code: string;
  account_name: string;
  /** An account every client of the firm shares: a choice made here applies to all of them. */
  is_shared: boolean;
  line: string | null;
  line_caption: string | null;
  division_i_caption: string | null;
  /** The statement the account belongs on, whose lines are the only ones it may be given. */
  statement: string;
  /** How its line was found: Division I says the same, its own name says so, the CA chose it, or nothing settles it yet. */
  basis: "open" | "same" | "words" | "chosen";
  paise: number;
  prior_paise: number | null;
}

export interface LineChoice { section: string; statement: string; lines: { code: string; caption: string }[] }

export interface Placement {
  open: PlacedAccount[];
  placed: PlacedAccount[];
  reading: string;
  menu: LineChoice[];
}

/** Which standards a client's statements follow, as its CA recorded it. */
export interface AccountingFramework {
  client_id: string;
  framework: "as" | "ind_as" | null;
  ind_as_from_fy: string | null;
  is_company: boolean;
  applies: boolean | null;
  note: string | null;
}

export interface DivisionIiDocument {
  division: "II";
  balance_sheet: {
    assets: ServedSection[];
    equity_and_liabilities: ServedSection[];
    total_assets_paise: number; total_assets_prior_paise: number | null;
    total_equity_liabilities_paise: number; total_equity_liabilities_prior_paise: number | null;
    total_assets_rounded?: number; total_assets_prior_rounded?: number | null;
    total_equity_liabilities_rounded?: number; total_equity_liabilities_prior_rounded?: number | null;
    is_balanced: boolean;
  };
  profit_and_loss: { revenue: ServedSection[]; expenses: ServedSection[]; after_expenses: ServedLine[] };
  comparatives: { present: boolean; period: { fy_start: string | null; fy_end: string | null } | null; reason: string | null };
  placement: Placement;
  notes: string[];
  rounding?: { unit: string; label: string };
}

export interface DrawnStatements {
  assets: StatementSection[];
  equityAndLiabilities: StatementSection[];
  totalAssets: number;
  totalAssetsPrior: number | null;
  totalEquityLiab: number;
  totalEquityLiabPrior: number | null;
  income: StatementSection[];
  expenses: StatementSection[];
  afterExpenses: StatementLine[];
}

/** Every figure of the document in one unit: the rounded one where the server rounded it, paise otherwise. */
export function drawn(doc: DivisionIiDocument): DrawnStatements {
  const inUnit = !!doc.rounding;
  const line = (l: ServedLine): StatementLine => (inUnit ? {
    ...l, paise: l.rounded ?? 0, prior_paise: l.prior_rounded ?? null,
    parts: l.parts?.map((p) => ({ ...p, paise: p.rounded ?? null, prior_paise: p.prior_rounded ?? null })),
  } : l);
  const section = (s: ServedSection): StatementSection => ({
    heading: s.heading, lines: s.lines.map(line), totalLabel: s.total_label,
    total_paise: inUnit ? s.total_rounded ?? 0 : s.total_paise,
    prior_total_paise: (inUnit ? s.prior_total_rounded : s.prior_total_paise) ?? null,
  });
  const bs = doc.balance_sheet;
  return {
    assets: bs.assets.map(section), equityAndLiabilities: bs.equity_and_liabilities.map(section),
    totalAssets: inUnit ? bs.total_assets_rounded ?? 0 : bs.total_assets_paise,
    totalAssetsPrior: (inUnit ? bs.total_assets_prior_rounded : bs.total_assets_prior_paise) ?? null,
    totalEquityLiab: inUnit ? bs.total_equity_liabilities_rounded ?? 0 : bs.total_equity_liabilities_paise,
    totalEquityLiabPrior: (inUnit ? bs.total_equity_liabilities_prior_rounded : bs.total_equity_liabilities_prior_paise) ?? null,
    income: doc.profit_and_loss.revenue.map(section), expenses: doc.profit_and_loss.expenses.map(section),
    afterExpenses: doc.profit_and_loss.after_expenses.map(line),
  };
}

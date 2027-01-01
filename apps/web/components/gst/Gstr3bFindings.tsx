"use client";

/**
 * The three parts of a GSTR-3B's face that are not figures, rendered once
 * (GST-22).
 *
 * WHAT WAS WRONG
 *     All three come back from `POST /api/gst/gstr3b/from-books` and were
 *     spelled out inline on the per-client GST tab. The firm-level
 *     `/gst/gstr3b` screen showed NONE of them — `computeGSTR3B` dropped the
 *     keys on the way through — so the two GSTR-3B screens disagreed about how
 *     much of the return they show, and a CA reviewing on the firm screen saw
 *     nothing for Table 5.1, nothing for the rows filed nil because nothing
 *     here can derive them, and nothing for the bank lines they had marked as
 *     carrying GST.
 *
 * EVERY SENTENCE IS THE SERVER'S. Nothing here decides which rows are listed,
 * what the interest is, or whether the late fee can be stated — the engines are
 * `domain/gst/late_filing.py` and `services/gst_return_service._undeclarable_
 * rows`, and this renders what they said. The same arrangement as
 * `Gstr1Findings`.
 */
import { arrayOrEmpty } from "@/lib/api/shape";
import { Callout, GapList } from "@/components/ui/callout";
import { formatPaise } from "@/lib/money/format";
import type {
  BankLineTotals, DistributorBlock, GLReconciliation, Gstr1TieOutBlock, Gstr1TieOutCause,
  Gstr1TieOutDocuments, Gstr1TieOutRow, LateFilingBlock, ReturnPeriodWindow,
  LateBillRow, PaperMissingRow, PapersBehindTheCredit, ReverseChargeTiming, ReverseChargeTimingRow, UndeclarableRow,
} from "@/lib/data/gst";
import { formatDate } from "@/lib/dates/format";

function rupees(paise: number): string {
  return "₹" + (paise / 100).toLocaleString("en-IN",
    { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** A RETURN FOR ONE OF SEVERAL REGISTRATIONS (GST-05, POST-B-091).
 *
 *  Each invoice, bill and note names its registration, so a return is built from
 *  its own registration's documents. What names none yet (bank lines and disposals
 *  declaring GST, the reversal register, imports) is declared in the main
 *  registration's return, and every other registration's return says so in one
 *  sentence from the server, rendered first and in the attention palette. Null for
 *  the main registration and for a client with one: rendering nothing then is the
 *  truth, not an omission. Every word of the sentence is the server's. */
export function Gstr3bRegistrationCaveat({ caveat }: { caveat?: string | null }) {
  if (!caveat) return null;
  return (
    <div role="alert"
         className="rounded-lg border border-state-attention-border bg-state-attention-surface p-3 text-sm space-y-1">
      <p className="font-medium text-state-attention">
        What this registration&apos;s return does not carry
      </p>
      <p className="text-2xs text-state-attention">{caveat}</p>
    </div>
  );
}

/** WHAT PERIOD THIS RETURN COVERS (GST-11).
 *
 *  CGST Rule 61A with the proviso to s.39(1) lets a registered person with up
 *  to Rs 5 crore of preceding-year turnover furnish GSTR-1 and GSTR-3B
 *  QUARTERLY (QRMP). The engine could not express a quarter at all, so a CA
 *  with such a client was quoted the quarterly due date and then had to add
 *  three monthly GSTR-3Bs by hand.
 *
 *  Now that it can, the screen has to SAY which window it computed — a CA who
 *  picked "April" and got April to June, or picked "June" and got a return
 *  keyed on April, has to be able to see why. Rendered only on a quarter: a
 *  monthly filer gets the month they asked for and needs no sentence. Every
 *  word is the server's; the frequency is a fact about the REGISTRATION and
 *  nothing here decides it. */
export function Gstr3bPeriodWindow({
  periodWindow: w, monthsWithout2b = [],
}: { periodWindow?: ReturnPeriodWindow; monthsWithout2b?: string[] }) {
  // NOT named `window` — `apps/web` is a static export and nothing may touch
  // the global during render, so the name is kept away from the component.
  if (!w || w.frequency !== "quarterly") return null;
  return (
    <div className="rounded-lg border border-brand-light bg-brand-surface p-3 text-sm space-y-1">
      <p className="font-medium text-ps-ink">
        Quarterly return (QRMP) — {w.label}
      </p>
      <p className="text-2xs text-brand">
        This registration furnishes quarterly under CGST Rule 61A, so the
        figures above cover {w.start} to {w.end} — {w.months_covered} months,
        not one. It is stored and locked under period {w.key}, the quarter&apos;s
        first month.
      </p>
      {monthsWithout2b.length > 0 && (
        <p className="text-2xs text-brand border-t border-brand-light pt-1">
          No GSTR-2B has been reconciled for {monthsWithout2b.join(", ")}. A
          quarter has one 2B per month and the Rule 36(4) ceiling is built from
          the ones on file, so the credit available above is short by whatever
          those months hold.
        </p>
      )}
    </div>
  );
}

/** TABLE 5.1 — WHAT BEING LATE COSTS (GST-21).
 *
 *  The interest is computed PER HEAD on the CASH payable, not on the gross
 *  output tax: Rule 88B(1) charges only "that portion of the tax which is paid
 *  by debiting the electronic cash ledger", so a head the credit ledger
 *  discharged in full bears none however late the return is. Where a notification
 *  charged less for part of the delay (2020 and 2021), the server splits the days
 *  by rate and this says each one. The LATE FEE's own notes are shown with it:
 *  which notification waived or capped it. Where a turnover or a State it turns on
 *  is not recorded, no figure is given and the fact is asked for. Every word and
 *  figure is the server's. */
export function Gstr3bLateFiling({ lateFiling }: { lateFiling?: LateFilingBlock }) {
  const lf = lateFiling;
  if (!lf) return null;
  if (!lf.available) {
    return <p className="text-xs text-ps-hint border-t pt-2">{lf.reason}</p>;
  }
  const heads = (lf.interest_by_head ?? []).filter((h) => h.base_paise > 0);
  const split = heads.some((h) => (h.steps ?? []).length > 0);
  return (
    <div className="rounded-lg border border-state-attention-border bg-state-attention-surface p-3 text-sm space-y-1">
      <p className="font-medium text-state-attention">
        Table 5.1 — {lf.days_late} day{lf.days_late === 1 ? "" : "s"} after the
        due date of {formatDate(lf.due_date)}
      </p>
      {lf.interest_gap ? (
        <p className="text-2xs text-state-attention">{lf.interest_gap}</p>
      ) : (
        <div className="flex justify-between text-state-attention">
          <span>§50(1) interest {split ? "at the rate of each day" : "at 18%"} on the cash payable</span>
          <span className="font-mono">{rupees(lf.interest_total_paise ?? 0)}</span>
        </div>
      )}
      {heads.length > 0 && (
        <div className="ps-table-scroll">
          <table className="w-full text-2xs text-state-attention">
            <tbody>
              {heads.map((h) => (
                <tr key={h.head}>
                  <td className="uppercase py-0.5">{h.head}</td>
                  <td className="py-0.5">
                    {rupees(h.base_paise)} × {(h.steps ?? []).length > 0
                      ? h.steps!.map((s) => `${s.rate_bps / 100}% for ${s.days} days`).join(", then ")
                      : `18% × ${h.days}/365`}
                  </td>
                  <td className="py-0.5 text-right font-mono">{rupees(h.interest_paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {lf.late_fee?.refused ? (
        <p className="text-2xs text-state-attention border-t border-state-attention-border pt-1">
          {lf.late_fee.reason}
        </p>
      ) : (
        <div className="flex justify-between text-state-attention border-t border-state-attention-border pt-1">
          <span>§47 late fee</span>
          <span className="font-mono">{rupees(lf.late_fee?.fee_paise ?? 0)}</span>
        </div>
      )}
      {[...(lf.late_fee?.reliefs ?? []), ...(lf.late_fee?.caveats ?? [])].map((c) => (
        <p key={c} className="text-2xs text-state-attention">{c}</p>
      ))}
      {(lf.caveats ?? []).map((c, i) => (
        <p key={i} className="text-2xs text-state-attention">{c}</p>
      ))}
    </div>
  );
}

/** WHAT THE BANK LINES PUT ON THIS RETURN (BANK-24).
 *
 *  A charge the CA marked as carrying GST posts a real Dr GST Input leg, so the
 *  credit was already in the ledger — it just never reached Table 4(A), and the
 *  same rupees came back as an unexplained books-vs-ledger difference every
 *  month. The two sentences underneath are the half that cannot be computed:
 *  §16(2)(aa) wants a supplier document a bank line does not carry, and an
 *  outward supply with no tax invoice will not be in the GSTR-1 the portal
 *  compares this return against. Both come from the server. */
export function Gstr3bBankLines({
  reconciliation, caveats,
}: { reconciliation?: GLReconciliation; caveats?: string[] }) {
  const bank = (reconciliation as Record<string, unknown> | undefined)
    ?.bank_lines as BankLineTotals | undefined;
  const notes = caveats ?? [];
  if (!bank || (!bank.itc_paise && !bank.output_tax_paise)) return null;
  return (
    <div className="rounded-lg border border-brand-light bg-brand-surface p-3 text-sm space-y-1">
      <p className="font-medium text-brand">From bank lines you marked as carrying GST</p>
      {(bank.itc_paise ?? 0) > 0 && (
        <div className="flex justify-between text-ps-ink">
          <span>
            Input credit in Table 4(A)(5) — {bank.inward_line_count} line
            {bank.inward_line_count === 1 ? "" : "s"}
          </span>
          <span className="font-mono">{rupees(bank.itc_paise ?? 0)}</span>
        </div>
      )}
      {(bank.output_tax_paise ?? 0) > 0 && (
        <div className="flex justify-between text-ps-ink">
          <span>
            Output tax in Table 3.1(a) — {bank.outward_line_count} line
            {bank.outward_line_count === 1 ? "" : "s"}
          </span>
          <span className="font-mono">{rupees(bank.output_tax_paise ?? 0)}</span>
        </div>
      )}
      {notes.map((c, i) => (
        <p key={i} className="text-2xs text-ps-body border-t border-brand-light pt-1">{c}</p>
      ))}
    </div>
  );
}

/** ROWS THIS RETURN DECLARES NIL AND CANNOT DERIVE.
 *
 *  A nil that means "this client had none" and a nil that means "this product
 *  cannot see it" look identical on a filed return. Each row already carried
 *  its reason in a SOURCE COMMENT next to the literal zero — the right place
 *  for the next programmer and no place at all for the CA about to file. The
 *  server's `undeclarable_rows` is the superset (it CALLS `_table_4a_gaps`
 *  rather than restating it) and this is where it is shown. */
export function Gstr3bUndeclarableRows({ rows = [] }: { rows?: UndeclarableRow[] }) {
  if (rows.length === 0) return null;
  return (
    <div className="rounded-lg border border-ps-border bg-ps-bg p-3 text-sm space-y-2">
      <p className="font-medium text-ps-body">
        Nil because this product cannot derive it — {rows.length} row
        {rows.length === 1 ? "" : "s"}
      </p>
      <p className="text-2xs text-ps-label">
        These are filed as nil. That is correct for a client with none, and wrong
        for a client with any — nothing here can tell the two apart, so
        check each on the portal before you file.
      </p>
      <ul className="space-y-1.5">
        {rows.map((g) => (
          <li key={g.row} className="border-t border-ps-border pt-1.5">
            <span className="font-mono text-xs text-ps-body">Table {g.row}</span>
            <span className="text-xs text-ps-label"> — {g.label}</span>
            <p className="text-2xs text-ps-label mt-0.5">{g.reason}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** REVERSE-CHARGE TAX THAT FELL DUE IN ANOTHER PERIOD (POST-A-887). The return declares a bill in the month it is dated in; CGST Act s.12(3) and
 *  s.13(3) put the tax on the day the client paid, or the goods came in, where that is earlier. Which bills, which day and why are the server's
 *  (`rcm_timing_service`), and it moves none of them. Renders nothing where there is nothing to say. */
export function Gstr3bReverseChargeTiming({ timing }: { timing?: ReverseChargeTiming | null }) {
  const earlier = arrayOrEmpty<ReverseChargeTimingRow>(timing?.due_earlier);
  const here = arrayOrEmpty<ReverseChargeTimingRow>(timing?.due_here);
  if (earlier.length === 0 && here.length === 0) return null;
  const list = (rows: ReverseChargeTimingRow[]) => (
    <ul className="space-y-1.5">
      {rows.map((b) => (
        <li key={b.bill_id} className="border-t border-state-attention-border pt-1.5 text-2xs">
          <span className="font-mono">{b.bill_no || "—"}</span>
          {b.supplier ? ` from ${b.supplier}` : ""}, dated {formatDate(b.bill_date)}, tax {formatPaise(b.tax_paise)}: fell due
          on {formatDate(b.fell_due_on)}, because {b.why} (CGST Act {b.section}).
        </li>
      ))}
    </ul>
  );
  return (
    <div role="alert" className="rounded-lg border border-state-attention-border bg-state-attention-surface p-3 text-sm space-y-2 text-state-attention">
      <p className="font-medium">Reverse-charge tax that fell due in another period</p>
      {earlier.length > 0 && (
        <>
          <p className="text-2xs">
            {earlier.length} bill{earlier.length === 1 ? "" : "s"} declared in this return whose tax fell due before it began. The tax belonged in that
            earlier return, and interest runs from the day that return was due (CGST Act s.50). This working does not add it.
          </p>
          {list(earlier)}
        </>
      )}
      {here.length > 0 && (
        <>
          <p className="text-2xs">
            {here.length} later bill{here.length === 1 ? "" : "s"} whose tax fell due inside this period. {here.length === 1 ? "It is" : "They are"} not
            in this return&apos;s figures. Decide before you file: tax left to the bill&apos;s own month is paid late.
          </p>
          {list(here)}
        </>
      )}
      {timing?.not_seen && <p className="text-2xs">{timing.not_seen}</p>}
    </div>
  );
}

/** BILLS THAT CAME LATE (POST-A-964): their invoice is of a month whose GSTR-3B was already filed, so they were booked in this one and their credit is
 *  claimed here. Which bills, and whether the time to take the credit is over, are the server's. Renders nothing where there are none. */
export function Gstr3bLateBills({ bills }: { bills?: LateBillRow[] | null }) {
  const rows = arrayOrEmpty<LateBillRow>(bills);
  if (rows.length === 0) return null;
  const over = rows.some((b) => b.credit_time_over);
  return (
    <Callout tone={over ? "problem" : "note"} title="Bills of an earlier month in this return">
      <p>
        {rows.length === 1 ? "This bill was" : `These ${rows.length} bills were`} booked in this period and {rows.length === 1 ? "is" : "are"} matched with the GSTR-2B of the
        invoice&apos;s own month.
      </p>
      <ul className="mt-1.5 space-y-1">
        {rows.map((b) => (
          <li key={b.bill_id}>
            <span className="font-mono">{b.bill_no || "No number"}</span>{b.supplier ? ` from ${b.supplier}` : ""}, dated {formatDate(b.invoice_date)}, booked on {formatDate(b.booked_on)}:
            credit {formatPaise(b.credit_paise)}.
            {b.credit_time_over && b.credit_until && ` The time the law gives to take it ended on ${formatDate(b.credit_until)}: mark its tax as not claimable before you file.`}
          </li>
        ))}
      </ul>
    </Callout>
  );
}

/** The sign alone. The figure is `formatPaise`'s, so the grouping and the unit
 *  stay in the one formatter and this screen builds no money string of its own. */
function signOf(paise: number): string {
  return paise > 0 ? "+" : paise < 0 ? "−" : "";
}

const TIE_OUT_HEADS: [string, string][] = [
  ["taxable_value_paise", "Taxable value"], ["igst_paise", "IGST"],
  ["cgst_paise", "CGST"], ["sgst_paise", "SGST"], ["cess_paise", "Cess"],
];

/** THIS BUILD AGAINST THE GSTR-1 THAT WAS FILED (GST-07).
 *
 *  From the July 2025 tax period the portal fills Table 3.1 from the period's
 *  GSTR-1 and locks it, so an invoice raised after that return was filed makes
 *  the books-built 3B differ from the one the portal will show — and a CA
 *  finds out while filing. The server reads the filed GSTR-1, ties the outward
 *  figures out in exact paise and names the cause and the route. NOT FILED is
 *  its own state and carries no figures: a period with nothing filed has
 *  nothing to be equal to, which is not the same as the two agreeing. Every
 *  sentence and every figure is the server's; this decides nothing and
 *  changes neither return. */
export function Gstr3bGstr1TieOut({ tieOut }: { tieOut?: Gstr1TieOutBlock | null }) {
  if (!tieOut || typeof tieOut !== "object") return null;
  const gaps = arrayOrEmpty<string>(tieOut.gaps);
  if (tieOut.status === "not_filed") {
    return (
      <div className="rounded-lg border border-ps-border bg-ps-bg p-3 text-sm space-y-1">
        <p className="font-medium text-ps-body">
          GSTR-1 for this period is not filed — nothing to tie this return to
        </p>
        <p className="text-2xs text-ps-label">{tieOut.message}</p>
        {tieOut.draft_exists && (
          <p className="text-2xs text-ps-label">
            A draft GSTR-1 exists for this registration and period. A draft is
            not a filed return, so it is not compared.
          </p>
        )}
      </div>
    );
  }
  if (tieOut.status !== "ok") {
    return (
      <div className="rounded-lg border border-state-attention-border bg-state-attention-surface p-3 text-sm space-y-1">
        <p className="font-medium text-state-attention">
          Not checked against the filed GSTR-1
        </p>
        <p className="text-2xs text-state-attention">{tieOut.message}</p>
      </div>
    );
  }
  const rows = arrayOrEmpty<Gstr1TieOutRow>(tieOut.rows);
  const causes = arrayOrEmpty<Gstr1TieOutCause>(tieOut.causes);
  const route = arrayOrEmpty<string>(tieOut.route);
  // The date the CA STATED the return was filed; the instant it was recorded here is a different fact and is
  // labelled as one, because a return keyed in the next morning (or a year later) was not filed then.
  const filedRef = [tieOut.arn ? `ARN ${tieOut.arn}` : null,
                    tieOut.filed_on ? `filed ${formatDate(tieOut.filed_on)}`
                      : tieOut.filed_at ? `recorded ${formatDate(tieOut.filed_at)}` : null]
    .filter(Boolean).join(" · ");
  if (tieOut.tied) {
    return (
      <div className="space-y-2">
        <div className="rounded-lg border border-state-ready-border bg-state-ready-surface p-3 text-sm space-y-1">
          <p className="font-medium text-state-ready">
            Tied to the filed GSTR-1{filedRef ? ` (${filedRef})` : ""}
          </p>
          <p className="text-2xs text-state-ready">{tieOut.message}</p>
        </div>
        {/* What the tie cannot say stays beside the green tick, in the shared
            gap list, so a tie is never read as more than it was. */}
        <GapList gaps={gaps} tone="note" />
      </div>
    );
  }
  return (
    <div className="space-y-2">
    <div role="alert"
         className="rounded-lg border border-state-attention-border bg-state-attention-surface p-3 text-sm space-y-2">
      <p className="font-medium text-state-attention">
        This return differs from the filed GSTR-1{filedRef ? ` (${filedRef})` : ""}
      </p>
      <p className="text-2xs text-state-attention">{tieOut.message}</p>
      {rows.map((r) => (
        <div key={r.code} className="space-y-0.5">
          <p className="text-xs text-ps-body">
            Table {r.code} <span className="text-ps-label">— {r.label}</span>
            {r.state === "matched" && <span className="text-state-ready"> · matched</span>}
          </p>
          {r.state === "differs" && (
            <div className="ps-table-scroll">
              <table className="w-full text-2xs text-ps-body">
                <thead>
                  <tr className="text-ps-label text-left bg-ps-bg">
                    <th className="py-0.5 font-normal"></th>
                    <th className="py-0.5 font-normal text-right">Filed GSTR-1</th>
                    <th className="py-0.5 font-normal text-right">This build</th>
                    <th className="py-0.5 font-normal text-right">Difference</th>
                  </tr>
                </thead>
                <tbody>
                  {(r.code === "3.1(a)+(b)" ? TIE_OUT_HEADS : [["value_paise", "Value"] as [string, string]])
                    .map(([key, label]) => {
                      const f = r.figures?.[key];
                      if (!f) return null;
                      return (
                        <tr key={key} className={f.difference !== 0 ? "font-medium" : ""}>
                          <td className="py-0.5">{label}</td>
                          <td className="py-0.5 text-right font-mono">{rupees(f.gstr1_filed)}</td>
                          <td className="py-0.5 text-right font-mono">{rupees(f.books_3b)}</td>
                          <td className="py-0.5 text-right font-mono">{signOf(f.difference)}{formatPaise(Math.abs(f.difference))}</td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ))}
      {causes.map((c) => {
        const named = (["missing_from_return", "amount_changed", "reclassified",
                        "missing_from_books", "b2cs_changed"] as const)
          .flatMap((k) => arrayOrEmpty<Gstr1TieOutDocuments["documents"][number]>(c[k]?.documents)
            .map((d) => ({ ...d, bucket: k })));
        return (
          <div key={c.kind} className="border-t border-state-attention-border pt-1.5 space-y-0.5">
            <p className="text-xs text-ps-body">{c.label}</p>
            {c.figures_paise && (
              <p className="text-2xs text-ps-label font-mono">
                {TIE_OUT_HEADS.filter(([k]) => c.figures_paise?.[k])
                  .map(([k, l]) => {
                    const v = c.figures_paise?.[k] ?? 0;
                    return `${l} ${signOf(v)}${formatPaise(Math.abs(v))}`;
                  }).join(" · ")}
              </p>
            )}
            {c.consequence && <p className="text-2xs text-ps-label">{c.consequence}</p>}
            {named.length > 0 && (
              <ul className="text-2xs text-ps-body list-disc pl-4">
                {named.map((d, i) => (
                  <li key={`${d.bucket}-${d.doc_no ?? i}`}>
                    <span className="font-mono">{d.doc_no ?? "B2C-others"}</span>
                    {" "}— {String(d.bucket).replace(/_/g, " ")}
                    {d.declare_in ? ` · declare in ${d.declare_in}` : ""}
                  </li>
                ))}
              </ul>
            )}
            {arrayOrEmpty<{ kind?: string; reference_no?: string; reason?: string }>(
              c.documents_the_gstr1_could_not_carry).map((g, i) => (
              <p key={i} className="text-2xs text-ps-label">
                {g.reference_no ? `${g.reference_no}: ` : ""}{g.reason}
              </p>
            ))}
          </div>
        );
      })}
      {route.length > 0 && (
        <div className="border-t border-state-attention-border pt-1.5 space-y-1">
          <p className="text-xs font-medium text-ps-body">What can be done</p>
          {route.map((s, i) => <p key={i} className="text-2xs text-ps-label">{s}</p>)}
        </div>
      )}
    </div>
    <GapList gaps={gaps} tone="attention" />
    </div>
  );
}

/** Bills of this return whose credit has no paper behind it here (POST-B-109). Which, and why, are the server's; renders nothing where there are none. */
export function Gstr3bPapersBehindTheCredit({ papers }: { papers?: PapersBehindTheCredit | null }) {
  const toIssue = arrayOrEmpty<PapersBehindTheCredit["to_issue"][number]>(papers?.to_issue);
  const undecided = arrayOrEmpty<PapersBehindTheCredit["not_decided"][number]>(papers?.not_decided);
  const ended = arrayOrEmpty<PapersBehindTheCredit["supplier_not_registered"][number]>(papers?.supplier_not_registered);
  if (toIssue.length + undecided.length + ended.length === 0) return null;
  const tax = toIssue.reduce((sum, b) => sum + b.tax_paise, 0);
  const bill = (b: PaperMissingRow, says: string) => (
    <li key={b.bill_id} className="border-t border-state-attention-border pt-1.5 text-2xs">
      <span className="font-mono">{b.bill_no || "—"}</span>
      {b.supplier ? ` from ${b.supplier}` : ""}, dated {formatDate(b.bill_date)}, tax {formatPaise(b.tax_paise)}: {says}
    </li>
  );
  return (
    <div role="alert" className="rounded-lg border border-state-attention-border bg-state-attention-surface p-3 text-sm space-y-2 text-state-attention">
      <p className="font-medium">Credit in this return with no paper behind it</p>
      {toIssue.length > 0 && (
        <>
          <p className="text-2xs">
            {toIssue.length} reverse-charge bill{toIssue.length === 1 ? " has" : "s have"} no self-invoice, with tax of {formatPaise(tax)}. {papers?.rests_on_it} Issue
            {toIssue.length === 1 ? " it" : " them"} from the client&apos;s Purchases.
          </p>
          <ul className="space-y-1.5">{toIssue.map((b) => bill(b, `${b.says}${b.stands_in ? ` ${b.stands_in}` : ""}`))}</ul>
        </>
      )}
      {undecided.map((u) => (
        <p key={u.vendor_id ?? u.supplier} className="text-2xs">
          {u.bills} reverse-charge bill{u.bills === 1 ? "" : "s"}, tax {formatPaise(u.tax_paise)}: {u.why}
        </p>
      ))}
      {ended.length > 0 && <ul className="space-y-1.5">{ended.map((b) => bill(b, b.why))}</ul>}
    </div>
  );
}

/** In the order the return is reviewed: WHAT PERIOD it covers, then what it
 *  costs to be late, what the bank lines added, then what is nil because
 *  nobody can see it. The window comes first because every figure below it is
 *  a figure for that window. */
export function Gstr3bFindings({
  lateFiling, reconciliation, bankLineCaveats, undeclarableRows,
  periodWindow, monthsWithout2b, registrationCaveat, gstr1TieOut, reverseChargeTiming, lateBills, papersBehindTheCredit, importsWaiting, distributor,
}: {
  lateFiling?: LateFilingBlock;
  reconciliation?: GLReconciliation;
  bankLineCaveats?: string[];
  undeclarableRows?: UndeclarableRow[];
  periodWindow?: ReturnPeriodWindow;
  monthsWithout2b?: string[];
  registrationCaveat?: string | null;
  gstr1TieOut?: Gstr1TieOutBlock | null;
  reverseChargeTiming?: ReverseChargeTiming | null;
  lateBills?: LateBillRow[] | null;
  papersBehindTheCredit?: PapersBehindTheCredit | null;
  /** Tax on imports whose customs duty was deferred and not yet paid: the server's sentence, or null (POST-B-198). */
  importsWaiting?: string | null;
  /** Credit a distributor sent or took back, and credit handed to one (POST-B-102). */
  distributor?: DistributorBlock | null;
}) {
  return (
    <>
      <Gstr3bRegistrationCaveat caveat={registrationCaveat} />
      <Gstr3bPeriodWindow periodWindow={periodWindow}
                          monthsWithout2b={monthsWithout2b} />
      <Gstr3bGstr1TieOut tieOut={gstr1TieOut} />
      <Gstr3bReverseChargeTiming timing={reverseChargeTiming} />
      <Gstr3bLateBills bills={lateBills} />
      <Gstr3bPapersBehindTheCredit papers={papersBehindTheCredit} />
      <GapList gaps={arrayOrEmpty<string>(distributor?.said)} tone="note" title="Credit through a distributor" />
      {importsWaiting && <Callout tone="attention" title="Tax on imports left out of this return">{importsWaiting}</Callout>}
      <Gstr3bLateFiling lateFiling={lateFiling} />
      <Gstr3bBankLines reconciliation={reconciliation} caveats={bankLineCaveats} />
      <Gstr3bUndeclarableRows rows={undeclarableRows} />
    </>
  );
}

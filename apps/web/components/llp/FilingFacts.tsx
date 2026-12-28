/** What both of an LLP's yearly forms say about their own filing: the day, the fee, what is missing and the steps (POST-A-614). Every sentence is the server's. */
import { Callout, GapList } from "@/components/ui/callout";
import { formatPaise } from "@/lib/money/format";
import { formatDate } from "@/lib/dates/format";
import type { Filing } from "@/lib/llp/llpAnnual";

export function FilingFacts({ name, form }: { name: string; form: Filing }) {
  const { cost, penalty } = form;
  return (
    <div className="space-y-3">
      <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <div><dt className="text-xs text-ps-label">Due</dt><dd className="font-medium text-ps-ink">{formatDate(form.due_date)}</dd></div>
        <div>
          <dt className="text-xs text-ps-label">Fee if filed on {formatDate(cost.filed_on)}</dt>
          <dd className="font-medium text-ps-ink">{formatPaise(cost.total_paise)}</dd>
          {cost.days_late > 0 && <dd className="text-xs text-state-attention">{cost.days_late} {cost.days_late === 1 ? "day" : "days"} late{cost.late_fee_paise !== null && `, ${formatPaise(cost.late_fee_paise)} of it for that`}</dd>}
        </div>
        <div><dt className="text-xs text-ps-label">LLPIN</dt><dd className="font-medium text-ps-ink">{form.client.llpin ?? "Not recorded"}</dd></div>
        <div><dt className="text-xs text-ps-label">A small LLP</dt><dd className="font-medium text-ps-ink">{form.small === null ? "Cannot be told yet" : form.small ? "Yes" : "No"}</dd></div>
      </dl>
      {cost.why && <p className="text-xs text-ps-body">{cost.why}</p>}
      {penalty && <Callout tone="attention" title={`${name} is late`}>{penalty.words} So far that is up to {formatPaise(penalty.llp_paise)} for the LLP and {formatPaise(penalty.partner_paise)} for each designated partner.</Callout>}
      <GapList gaps={form.gaps} tone="attention" title={`Before ${name} can be filed`} bulleted />
    </div>
  );
}

export function HowToFile({ name, form }: { name: string; form: Filing }) {
  return (
    <section aria-label={`How to file ${name}`} className="space-y-2 rounded-lg border border-ps-border bg-ps-bg p-4 text-sm text-ps-body">
      <h4 className="font-semibold text-ps-ink">How to file {name}</h4>
      <p>{form.before}</p>
      <ol className="list-decimal space-y-1 pl-5">{form.steps.map((s) => <li key={s}>{s}</li>)}</ol>
      <p className="text-xs text-ps-label">{form.cost.note} {form.form_version}</p>
    </section>
  );
}

"use client";

/** One statement worked out: the tax, the days, what being late costs, what is still to be said, and the form box by box (POST-A-592). Every word and figure is the server's. */
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import type { OwnStatement } from "@/lib/tds/ownStatements";

export function OwnStatementSheet({ statement: s, mayRecord, onFiled }: { statement: OwnStatement; mayRecord: boolean; onFiled: () => void }) {
  const p = s.prepared;
  if (p.refused) return <Callout tone="attention" title={p.label}>{p.refused}</Callout>;
  const ready = s.status === "draft" && p.asks.length === 0 && !!p.tax_paise && !!s.deducted_on;
  return (
    <section aria-label={`${p.form} for ${formatDate(s.event_on)}`} className="space-y-4 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-ps-ink">{p.form}{p.schedule ? `, ${p.schedule}` : ""}</h3>
          <p className="text-sm text-ps-label">{p.label}, under {p.section}</p>
        </div>
        {mayRecord && ready && <Button size="sm" onClick={onFiled}>The client has filed it</Button>}
      </div>
      {p.asks.length > 0 && <Callout tone="attention" title="Still to be said"><ul className="list-disc space-y-1 pl-5">{p.asks.map((a) => <li key={a}>{a}</li>)}</ul></Callout>}
      <dl className="grid gap-3 text-sm sm:grid-cols-4">
        <div><dt className="text-xs text-ps-label">Tax to deduct</dt><dd className="font-semibold tabular-nums text-ps-ink">{p.tax_paise === null ? "Not worked out" : formatPaise(p.tax_paise)}</dd></div>
        <div><dt className="text-xs text-ps-label">File and pay by</dt><dd className="font-semibold text-ps-ink">{formatDate(p.due_date)}</dd></div>
        <div><dt className="text-xs text-ps-label">{p.certificate ? `${p.certificate.form} to the person paid by` : "Certificate"}</dt><dd className="font-semibold text-ps-ink">{formatDate(p.certificate?.due_date)}</dd></div>
        <div><dt className="text-xs text-ps-label">{s.status === "filed" ? "Acknowledgement" : "Filed"}</dt><dd className="font-semibold text-ps-ink">{s.acknowledgement_no ?? "Not yet"}</dd></div>
      </dl>
      <ul className="space-y-2 text-sm">
        {p.payees.map((x, i) => (
          <li key={i} className="rounded-lg border border-ps-border p-3">
            <p className="font-medium text-ps-ink">{x.name}: {x.tax_paise === null ? "not worked out" : `${formatPaise(x.tax_paise)} on ${formatPaise(x.base_paise)}`}</p>
            {x.why && <p className="text-ps-body">{x.why}</p>}
            {x.ways.length > 0 && <ul className="mt-2 space-y-1">{x.ways.map((w) => <li key={w.key} className={w.chosen ? "font-medium text-ps-ink" : "text-ps-body"}>{w.words}: {formatPaise(w.tax_paise)}{w.chosen ? " (chosen)" : ""}</li>)}</ul>}
          </li>
        ))}
      </ul>
      {p.late && p.late.parts.length > 0 && (
        <Callout tone="attention" title={p.late.running ? `Late: ${formatPaise(p.late.interest_paise + p.late.fee_paise)} more if filed and paid today` : `Late: ${formatPaise(p.late.interest_paise + p.late.fee_paise)} more`}>
          <ul className="list-disc space-y-1 pl-5">{p.late.parts.map((x) => <li key={x.what}>{x.what}: {formatPaise(x.paise)}. {x.words}</li>)}</ul>
        </Callout>
      )}
      {p.notes.length > 0 && <Callout tone="note"><ul className="list-disc space-y-1 pl-5">{p.notes.map((n) => <li key={n}>{n}</li>)}</ul></Callout>}
      <details className="rounded-lg border border-ps-border p-3" open={s.status === "draft" && ready}>
        <summary className="cursor-pointer text-sm font-medium text-ps-ink">{p.form}, box by box</summary>
        <div className="mt-3 space-y-4">
          {s.boxes.map((part, i) => (
            <div key={i} className="overflow-x-auto">
              <table className="w-full text-sm">
                <caption className="pb-1 text-left text-xs font-semibold text-ps-label">{part.title}</caption>
                <thead className="sr-only"><tr className="bg-ps-bg"><th>Box</th><th>What it asks</th><th>What goes in it</th></tr></thead>
                <tbody>{part.rows.map((r, n) => (
                  <tr key={n} className="border-t border-ps-border align-top">
                    <td className="w-14 whitespace-nowrap py-1.5 pr-3 text-xs text-ps-label">{r.number}</td>
                    <td className="w-1/2 py-1.5 pr-3 text-ps-body">{r.label}</td>
                    <td className="py-1.5 font-medium text-ps-ink">{r.value ?? <span className="font-normal text-ps-hint">Empty</span>}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ))}
        </div>
      </details>
    </section>
  );
}

"use client";

/** The rows of the return's House property and Capital gains schedules, under the keying sheet's totals (POST-B-128).
 *
 *  A house and a sale each take a row of their own on the form, so they are drawn as the form has them: one heading for each, its boxes below it, and beside each
 *  figure the field it goes in. Every figure, every "does not agree" sentence and the list of what is still to be keyed is the server's; nothing is worked here. */

import { Fragment } from "react";
import { arrayOrEmpty } from "@/lib/api/shape";

export interface ScheduleBox {
  label: string;
  json_path: string;
  /** Whole rupees, or null where the box takes a day, a share or a choice, which is then in `text`. */
  amount_rupees: number | null;
  text: string | null;
}

export interface ScheduleOfRows {
  title: string;
  blocks: { title: string; boxes: ScheduleBox[]; says: string[] }[];
  to_key: string[];
  says: string[];
}

function OneSchedule({ schedule }: { schedule: ScheduleOfRows }) {
  const blocks = arrayOrEmpty<ScheduleOfRows["blocks"][number]>(schedule.blocks);
  const says = arrayOrEmpty<string>(schedule.says);
  const toKey = arrayOrEmpty<string>(schedule.to_key);
  return (
    <section className="border-t border-ps-border">
      <h4 className="px-4 pt-3 pb-2 text-xs font-semibold text-ps-ink">{schedule.title}</h4>
      {says.map(s => <p key={s} className="px-4 pb-2 text-3xs text-state-attention">⚠ {s}</p>)}
      {blocks.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-2xs">
            <thead>
              <tr className="border-b border-ps-border bg-ps-bg">
                <th className="px-3 py-2 text-left font-semibold text-ps-label uppercase text-3xs">Box</th>
                <th className="px-3 py-2 text-right font-semibold text-ps-label uppercase text-3xs">₹ or entry</th>
                <th className="px-3 py-2 text-left font-semibold text-ps-label uppercase text-3xs">Field</th>
              </tr>
            </thead>
            <tbody>
              {blocks.map((b, i) => (
                <Fragment key={`${b.title}-${i}`}>
                  <tr className="bg-ps-bg">
                    <td colSpan={3} className="px-3 py-1.5"><div>
                      <p className="text-2xs font-semibold text-ps-ink">{b.title}</p>
                      {arrayOrEmpty<string>(b.says).map(s => <p key={s} className="text-3xs text-ps-label mt-0.5">{s}</p>)}
                    </div></td>
                  </tr>
                  {arrayOrEmpty<ScheduleBox>(b.boxes).map(x => (
                    <tr key={x.json_path + x.label} className="border-b border-ps-border align-top">
                      <td className="px-3 py-2 text-ps-ink">{x.label}</td>
                      <td className="px-3 py-2 text-right tabular-nums text-ps-ink whitespace-nowrap">
                        {x.amount_rupees === null ? x.text : x.amount_rupees.toLocaleString("en-IN")}
                      </td>
                      <td className="px-3 py-2"><code className="text-3xs text-ps-body break-all">{x.json_path}</code></td>
                    </tr>
                  ))}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {toKey.length > 0 && (
        <div className="px-4 py-3 text-3xs text-ps-label">
          <p className="font-semibold">Not held here, so still to be keyed by hand:</p>
          <ul className="list-disc pl-4 mt-1 space-y-0.5">{toKey.map(t => <li key={t}>{t}</li>)}</ul>
        </div>
      )}
    </section>
  );
}

export function ScheduleRows({ schedules }: { schedules: ScheduleOfRows[] }) {
  return <>{schedules.map(s => <OneSchedule key={s.title} schedule={s} />)}</>;
}

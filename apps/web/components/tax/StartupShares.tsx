"use client";

/**
 * Shares an eligible start-up gave its employee (POST-B-127): the income is this year's and the tax on it is paid later. The two figures for that tax, the last
 * day and the sentence are the server's (`domain/income_tax/startup_esop`); which figure to take is the CA's, and nothing is put off until one is entered.
 */
import { useState } from "react";
import { paise } from "@/components/tax/computationShared";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { objectOrNull } from "@/lib/api/shape";
import { actWords } from "@/lib/incomeTax/actWords";
import { rupeeInputFromPaise } from "@/lib/money/rupeeInput";

export interface StartupSharesAnswer { perquisite_paise: number; tax_by_difference_paise: number; tax_at_the_average_rate_paise: number; last_day: string; note: string }

export function useStartupShares() {
  const [perquisite, setPerquisite] = useState("");
  const [deferred, setDeferred] = useState("");
  const [dueNow, setDueNow] = useState("");
  return {
    perquisite, setPerquisite, deferred, setDeferred, dueNow, setDueNow,
    takePerquisite: (p: number | undefined) => { setPerquisite(p ? rupeeInputFromPaise(p) : ""); if (!p) setDeferred(""); },
    /** Every amount box with its name, for the screen's own check that each can be read. */
    typed: [["Start-up shares in the salary", perquisite], ["Tax put off on start-up shares", deferred], ["Tax put off earlier, payable now", dueNow]] as [string, string][],
    payload: (toPaise: (text: string) => number): Record<string, unknown> => ({
      startup_esop_perquisite_paise: toPaise(perquisite), startup_esop_tax_deferred_paise: toPaise(deferred), startup_esop_tax_due_now_paise: toPaise(dueNow),
    }),
  };
}
export type StartupSharesState = ReturnType<typeof useStartupShares>;

export function StartupSharesPanel({ shares, answer, fy }: { shares: StartupSharesState; answer: unknown; fy: string }) {
  const say = actWords(fy);
  const got = objectOrNull<StartupSharesAnswer>(answer);
  const boxes: [string, string, (v: string) => void][] = [
    ["Start-up shares in the gross salary (₹)", shares.perquisite, shares.setPerquisite],
    ["Tax put off on them (₹)", shares.deferred, shares.setDeferred],
    ["Tax put off in an earlier year, payable now (₹)", shares.dueNow, shares.setDueNow],
  ];
  return (
    <div className="space-y-2">
      <p className="text-2xs text-ps-label">
        {say("Shares given by an employer that is an eligible start-up (§80-IAC) are income of this year, and the tax on them may be paid later (§191(2)). Compute first: the answer gives the figures to choose from.")}
      </p>
      <div className="grid grid-cols-3 gap-2 max-sm:grid-cols-1">
        {boxes.map(([label, value, set]) => (
          <div key={label}>
            <label className="text-3xs text-ps-label mb-1 block">{label}</label>
            <Input aria-label={label} size="sm" inputMode="decimal" value={value} onChange={e => set(e.target.value)} />
          </div>
        ))}
      </div>
      {got?.note && (
        <div className="bg-ps-bg rounded-lg p-3 space-y-2">
          <p className="text-2xs text-ps-body">{got.note}</p>
          <div className="flex flex-wrap gap-2">
            {([["what the tax falls by", got.tax_by_difference_paise], ["the share at the average rate", got.tax_at_the_average_rate_paise]] as [string, number][]).map(([what, p]) => (
              <Button key={what} variant="plain" size="none" type="button" className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-white"
                onClick={() => shares.setDeferred(rupeeInputFromPaise(p))}>
                Take {what}: {paise(p)}
              </Button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

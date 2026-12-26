"use client";

/**
 * POST-C-170: one XBRL package opened: its figures for both years, what the CA states because the books do not hold it, and the file.
 *
 * NOT ONE FIGURE IS TYPED OVER. The lines are the server's, read from the year-end statements; the boxes are for the few parts a ledger does not
 * divide (`domain/income_tax/xbrl_instance`), and a box left blank is "not stated", which the check then names. The page around this shows what
 * the check found. Making the file downloads it and sends nothing anywhere.
 */
import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { api, type XbrlPackage } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise, unreadableBoxesSentence } from "@/lib/money/rupeeInput";
import { PRODUCT_NAME } from "@/lib/brand";
import { Button } from "@/components/ui/button";

const boxKey = (key: string, when: string) => `${key}-${when}`;
const typedFrom = (pkg: XbrlPackage): Record<string, string> => Object.fromEntries(
  pkg.questions.flatMap((q) => q.years.map((y) => [boxKey(q.key, y.when), y.paise === null ? "" : rupeeInputFromPaise(y.paise)])));

function saveXml(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "application/xml" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

export function XbrlFigures({ pkg }: { pkg: XbrlPackage }) {
  return (
    <div className="space-y-3">
      {(["balance_sheet", "profit_loss"] as const).map((statement) => (
        <div key={statement} className="overflow-x-auto">
        <table className="w-full text-xs">
          <caption className="text-left text-xs font-semibold text-ps-body pb-1">
            {statement === "balance_sheet" ? "Balance sheet" : "Statement of profit and loss"}
          </caption>
          <thead>
            <tr className="text-ps-label bg-ps-bg border-b border-ps-border">
              <th scope="col" className="text-left font-medium py-1 px-2">Line, and MCA&apos;s name for it</th>
              <th scope="col" className="text-right font-medium py-1 whitespace-nowrap px-2">FY {pkg.financial_year}</th>
              {pkg.previous_year && <th scope="col" className="text-right font-medium py-1 whitespace-nowrap px-2">FY {pkg.previous_year}</th>}
            </tr>
          </thead>
          <tbody>
            {pkg.lines.filter((l) => l.statement === statement).map((l) => (
              <tr key={l.code} className={`border-b border-ps-border last:border-b-0 ${l.is_total ? "font-semibold text-ps-ink" : "text-ps-body"}`}>
                <td className="py-1 px-2">{l.label}<span className="block text-3xs font-normal text-ps-hint break-all">{l.name}</span></td>
                <td className="py-1 px-2 text-right tabular-nums whitespace-nowrap">{formatPaise(l.current_paise)}</td>
                {pkg.previous_year && <td className="py-1 px-2 text-right tabular-nums whitespace-nowrap">{formatPaise(l.previous_paise)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      ))}
    </div>
  );
}

export function XbrlPackageWork({ pkg, busy, setBusy, onChanged }: {
  pkg: XbrlPackage; busy: boolean; setBusy: (busy: boolean) => void; onChanged: (pkg: XbrlPackage) => void;
}) {
  const { can } = usePermissions();
  const mayWrite = can("year_end", "write");
  const mayApprove = can("year_end", "approve");
  const [typed, setTyped] = useState<Record<string, string>>(() => typedFrom(pkg));
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { setTyped(typedFrom(pkg)); setProblem(null); }, [pkg]);

  const changed = pkg.questions.some((q) => q.years.some((y) => (typed[boxKey(q.key, y.when)] ?? "") !== (typedFrom(pkg)[boxKey(q.key, y.when)] ?? "")));

  async function run(what: () => Promise<void>, failed: string, kind: "read" | "write" = "write") {
    setBusy(true);
    setProblem(null);
    try {
      await what();
    } catch (e) {
      setProblem(failureSentence(e, failed, kind));
    } finally {
      setBusy(false);
    }
  }

  function saveAnswers() {
    const unread = unreadableBoxesSentence(pkg.questions.flatMap((q) => q.years.map((y) =>
      [`${q.label}, FY ${y.financial_year}`, typed[boxKey(q.key, y.when)] ?? ""] as const)));
    if (unread) { setProblem(unread); return; }
    const read = (key: string, when: string) => {
      const text = (typed[boxKey(key, when)] ?? "").trim();
      return text ? paiseFromRupeeInput(text) : null;
    };
    void run(async () => {
      const res = await api.xbrl.answer(pkg.id, Object.fromEntries(
        pkg.questions.map((q) => [q.key, { current: read(q.key, "current"), previous: read(q.key, "previous") }])));
      if (!res?.success) throw new Error(res?.error ?? "What you stated was not saved.");
      onChanged(res.data);
    }, "What you stated was not saved.");
  }

  return (
    <div className="space-y-4">
      {pkg.questions.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-semibold text-ps-body">What the books do not say</p>
          {pkg.questions.map((q) => (
            <div key={q.key} className="grid grid-cols-3 gap-3 max-sm:grid-cols-1 items-end">
              <div>
                <p className="text-xs text-ps-ink">{q.label}</p>
                <p className="text-2xs text-ps-label">{q.what}</p>
              </div>
              {q.years.map((y) => (
                <div key={y.when}>
                  <label htmlFor={`xbrl-${boxKey(q.key, y.when)}`} className="block text-2xs text-ps-label mb-1">
                    FY {y.financial_year} (₹), out of {formatPaise(y.part_of_paise)}
                  </label>
                  <input id={`xbrl-${boxKey(q.key, y.when)}`} inputMode="decimal" value={typed[boxKey(q.key, y.when)] ?? ""} disabled={!mayWrite}
                    onChange={(e) => setTyped((t) => ({ ...t, [boxKey(q.key, y.when)]: e.target.value }))}
                    className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand disabled:bg-ps-muted" />
                </div>
              ))}
            </div>
          ))}
          {mayWrite && <Button size="sm" variant="outline" onClick={saveAnswers} disabled={busy || !changed}>Save what you stated</Button>}
        </div>
      )}

      <XbrlFigures pkg={pkg} />
      <p className="text-2xs text-ps-label">{pkg.not_carried}</p>
      {problem && <p role="alert" className="text-xs text-state-problem">{problem}</p>}

      <div className="flex flex-wrap gap-2">
        {mayWrite && (
          <Button size="sm" disabled={busy || changed} title={changed ? "Save what you stated first." : undefined}
            onClick={() => run(async () => {
              const res = await api.xbrl.check(pkg.id);
              if (!res?.success) throw new Error(res?.error ?? `${PRODUCT_NAME}'s check did not run.`);
              onChanged(res.data);
            }, `${PRODUCT_NAME}'s check did not run.`)}>
            Run {PRODUCT_NAME} check
          </Button>
        )}
        {mayApprove && pkg.may_make_file && !changed && (
          <>
            <Button size="sm" variant="outline" disabled={busy}
              onClick={() => run(async () => {
                const res = await api.xbrl.makeFile(pkg.id);
                if (!res?.success) throw new Error(res?.error ?? "The file was not made.");
                saveXml(res.data.file_name, res.data.xbrl_xml);
              }, "The file was not made.")}>
              <Download size={13} className="mr-1" /> Make and download the file
            </Button>
            {pkg.status !== "reviewed" && (
              <Button size="sm" variant="outline" disabled={busy}
                onClick={() => run(async () => {
                  const res = await api.xbrl.review(pkg.id);
                  if (!res?.success) throw new Error(res?.error ?? "The review was not recorded.");
                  onChanged(res.data);
                }, "The review was not recorded.")}>
                Mark as reviewed
              </Button>
            )}
          </>
        )}
      </div>
    </div>
  );
}

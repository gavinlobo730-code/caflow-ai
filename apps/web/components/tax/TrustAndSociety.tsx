"use client";

import { useCallback, useState } from "react";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { Input, Select } from "@/components/ui/field";
import { actWords } from "@/lib/incomeTax/actWords";

type Choice = { key: string; label: string };
type YesNo = "" | "yes" | "no";
const answered = (v: YesNo): boolean | null => (v === "" ? null : v === "yes");

const AMOUNTS = { trustIncome: "", specified: "", anonymous: "", societyOther: "", deduction80p: "" };
export type TrustAmount = keyof typeof AMOUNTS;

/**
 * What the computation asks about a trust and a co-operative society (POST-C-104). No client record holds any of it, so each is the CA's answer to this
 * computation; the choices are the server's, and an unanswered one comes back from it as a question. Held here so the computation screen keeps none of it.
 */
export function useTrustAndSociety() {
  const [societyKinds, setSocietyKinds] = useState<Choice[]>([]);
  const [societyKind, setSocietyKind] = useState("");
  const [trust, setTrust] = useState<{ natures: Choice[]; exceptions: Choice[] } | null>(null);
  const [nature, setNature] = useState("");
  const [inWriting, setInWriting] = useState<YesNo>("");
  const [sharesKnown, setSharesKnown] = useState<YesNo>("");
  const [exception, setException] = useState("");
  const [societyRegime, setSocietyRegime] = useState("");
  const [amounts, setAmounts] = useState(AMOUNTS);

  /** The assessee-kind answer's part about these two, or null for a client that is neither. */
  const take = useCallback((data: Record<string, unknown> | null) => {
    setSocietyKinds(arrayOrEmpty<Choice>(data?.society_kinds));
    const asks = objectOrNull<{ natures?: unknown; exceptions?: unknown }>(data?.asks_about_trust);
    setTrust(asks ? { natures: arrayOrEmpty<Choice>(asks.natures), exceptions: arrayOrEmpty<Choice>(asks.exceptions) } : null);
  }, []);
  const setAmount = (key: TrustAmount, text: string) => setAmounts(a => ({ ...a, [key]: text }));

  const isSociety = societyKind === "cooperative";
  return {
    societyKinds, societyKind, setSocietyKind, trust, nature, setNature, inWriting, setInWriting, sharesKnown, setSharesKnown, exception, setException,
    societyRegime, setSocietyRegime, amounts, setAmount, take, isSociety,
    /** Every amount box with its name, for the screen's own check that each can be read. */
    typed: [["Trust income taxed at ordinary rates", amounts.trustIncome], ["Specified income", amounts.specified], ["Anonymous donations", amounts.anonymous],
            ["Income not from manufacture", amounts.societyOther], ["The society's deduction", amounts.deduction80p]] as [string, string][],
    useTrustFigures: (f: Record<string, number>) => setAmounts(a => ({
      ...a, trustIncome: rupeeInputFromPaise(f.trust_income_paise ?? 0), specified: rupeeInputFromPaise(f.specified_income_115bbi_paise ?? 0),
      anonymous: rupeeInputFromPaise(f.anonymous_donations_115bbc_paise ?? 0) })),
    useSocietyFigures: (f: Record<string, number>) => setAmount("deduction80p", rupeeInputFromPaise(
      (societyRegime === "normal" ? f.deduction_80p_paise : f.deduction_80p_at_22_paise) ?? 0)),
    /** This part of the compute request. `toPaise` is the screen's own reader. */
    payload: (toPaise: (text: string) => number): Record<string, unknown> => ({
      ...(societyKind ? { society_kind: societyKind } : {}),
      ...(trust ? {
        trust_nature: nature || null, trust_in_writing: answered(inWriting), trust_shares_known: answered(sharesKnown), trust_exception: exception || null,
        ...(nature === "charitable" ? { trust_income_paise: toPaise(amounts.trustIncome), specified_income_115bbi_paise: toPaise(amounts.specified),
                                        anonymous_donations_115bbc_paise: toPaise(amounts.anonymous) } : {}),
      } : {}),
      ...(isSociety ? {
        society_regime: societyRegime || null, deduction_80p_paise: toPaise(amounts.deduction80p),
        society_other_income_paise: societyRegime === "115BAE" && amounts.societyOther.trim() ? toPaise(amounts.societyOther) : null,
      } : {}),
    }),
  };
}
export type TrustAndSocietyState = ReturnType<typeof useTrustAndSociety>;

function Pick({ label, value, onChange, choices, blank }: { label: string; value: string; onChange: (v: string) => void; choices: Choice[]; blank?: string }) {
  return (
    <div>
      <label className="text-3xs text-ps-label mb-1 block">{label}</label>
      <Select aria-label={label} size="sm" value={value} onChange={e => onChange(e.target.value)}>
        {blank && <option value="">{blank}</option>}
        {choices.map(c => <option key={c.key} value={c.key}>{c.label}</option>)}
      </Select>
    </div>
  );
}
const YES_NO: Choice[] = [{ key: "yes", label: "Yes" }, { key: "no", label: "No" }];

function Amount({ label, value, onChange, note }: { label: string; value: string; onChange: (v: string) => void; note?: string }) {
  return (
    <div>
      <label className="text-3xs text-ps-label mb-1 block">{label}</label>
      <Input aria-label={label} size="sm" inputMode="decimal" value={value} onChange={e => onChange(e.target.value)} />
      {note && <p className="text-3xs text-ps-hint mt-0.5">{note}</p>}
    </div>
  );
}

/** The questions, and the amounts their worksheets fill. Draws nothing for a client that is neither. */
export function TrustAndSocietyQuestions({ state: s, fy }: { state: TrustAndSocietyState; fy: string }) {
  const say = actWords(fy);
  if (!s.societyKinds.length && !s.trust) return null;
  return (
    <div className="space-y-3 border border-ps-border rounded-lg p-3">
      {s.societyKinds.length > 0 && (
        <Pick label="Which kind of society is this?" value={s.societyKind} onChange={s.setSocietyKind} choices={s.societyKinds} blank="Not stated" />
      )}
      {s.trust && (
        <>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Pick label="What kind of trust is this?" value={s.nature} onChange={s.setNature} choices={s.trust.natures} blank="Not stated" />
            {s.nature === "private" && (
              <>
                <Pick label="Was the trust declared in writing?" value={s.inWriting} onChange={v => s.setInWriting(v as YesNo)} choices={YES_NO} blank="Not stated" />
                <Pick label="Does the deed name the beneficiaries and give each one's share?" value={s.sharesKnown}
                  onChange={v => s.setSharesKnown(v as YesNo)} choices={YES_NO} blank="Not stated" />
                <Pick label="Does one of these exceptions apply?" value={s.exception} onChange={s.setException} choices={s.trust.exceptions} blank="Not stated" />
              </>
            )}
          </div>
          {s.nature === "charitable" && (
            <>
              <p className="text-3xs text-ps-hint">The trust worksheet, under Working papers below, works these three out and fills them in.</p>
              <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
                <Amount label="Trust income taxed at ordinary rates (₹)" value={s.amounts.trustIncome} onChange={v => s.setAmount("trustIncome", v)} />
                <Amount label={say("Specified income, taxed at 30% — §115BBI (₹)")} value={s.amounts.specified} onChange={v => s.setAmount("specified", v)} />
                <Amount label={say("Anonymous donations, taxed at 30% — §115BBC (₹)")} value={s.amounts.anonymous} onChange={v => s.setAmount("anonymous", v)} />
              </div>
            </>
          )}
        </>
      )}
      {s.isSociety && (
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <Amount label={say("Deduction of a co-operative society — §80P (₹)")} value={s.amounts.deduction80p} onChange={v => s.setAmount("deduction80p", v)}
            note="The society worksheet, under Working papers below, works this out and fills it in." />
          {s.societyRegime === "115BAE" && (
            <Amount label="Income not from manufacture, taxed at 22% (₹)" value={s.amounts.societyOther} onChange={v => s.setAmount("societyOther", v)} />
          )}
        </div>
      )}
    </div>
  );
}

/** A co-operative society's choice of rates, where the screen offers a company its own. */
export function SocietyRegimePicker({ state: s, fy }: { state: TrustAndSocietyState; fy: string }) {
  const say = actWords(fy);
  return <Pick label="Society's rates" value={s.societyRegime} onChange={s.setSocietyRegime} blank="Choose" choices={[
    { key: "normal", label: "10%, 20% and 30%" }, { key: "115BAD", label: say("§115BAD — 22%") }, { key: "115BAE", label: say("§115BAE — 15%, new manufacturing") }]} />;
}

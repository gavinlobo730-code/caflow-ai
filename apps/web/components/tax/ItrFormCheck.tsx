"use client";

/**
 * POST-C-073: whether the client may use the return form chosen, and what rules out the simpler ones.
 *
 * EVERY SENTENCE AND EVERY QUESTION IS THE SERVER'S (`GET /api/itr/form-check`, `domain/income_tax/form_eligibility`), and so is the answer: the
 * screen sends which questions are a yes and whether the rest were checked, and draws what comes back. The create request sends the same two, so
 * what this shows and what the server refuses cannot differ. The answers belong to the form being created and are not kept on the client.
 *
 * A read that failed says so. It holds nothing back: the server asks the rule again when the return is created.
 */
import { useEffect, useState } from "react";
import { api, type ItrFormAnswer, type ItrFormCheckPayload } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { Callout } from "@/components/ui/callout";

export interface FormFacts { yes: string[]; restChecked: boolean }
export const NO_FACTS: FormFacts = { yes: [], restChecked: false };

const SIMPLE = ["ITR-1", "ITR-4"];

export function ItrFormCheck({ clientId, financialYear, snapshotId, form, facts, onFacts, onForm }: {
  clientId: string; financialYear: string; snapshotId: string; form: string;
  facts: FormFacts; onFacts: (f: FormFacts) => void; onForm: (form: string) => void;
}) {
  const [check, setCheck] = useState<ItrFormCheckPayload | null>(null);
  const [failed, setFailed] = useState(false);
  const yes = facts.yes.join(",");

  useEffect(() => {
    let live = true;
    api.itrFormCheck({ clientId, financialYear, snapshotId: snapshotId || null, yes: yes ? yes.split(",") : [], restChecked: facts.restChecked })
      .then((r) => {
        if (!live) return;
        setFailed(!r?.success);
        setCheck(r?.success ? r.data : null);
      })
      .catch(() => { if (live) { setFailed(true); setCheck(null); } });
    return () => { live = false; };
  }, [clientId, financialYear, snapshotId, yes, facts.restChecked]);

  if (failed) {
    return <p role="alert" className="text-2xs text-state-problem">Whether this client may use {form} could not be checked. It is checked again when you create the return.</p>;
  }
  if (!check) return null;
  const forms = arrayOrEmpty<ItrFormAnswer>(check.forms);
  const chosen = forms.find((f) => f.form === form);
  if (!chosen) return check.note ? <Callout tone="attention">{check.note}</Callout> : null;
  const questions = arrayOrEmpty<{ code: string; ask: string }>(chosen.questions);
  const simpler = forms.filter((f) => SIMPLE.includes(f.form) && f.form !== form);
  const because = arrayOrEmpty<string>(chosen.because);

  return (
    <div className="space-y-2">
      {chosen.status === "ruled_out" ? (
        <Callout tone="problem" title={`${form} cannot be used for this client`}>
          {because.map((b) => <p key={b}>{b}</p>)}
          {check.recommended && (
            <button type="button" onClick={() => onForm(check.recommended as string)} className="mt-1 underline font-medium">
              Use {check.recommended}
            </button>
          )}
        </Callout>
      ) : chosen.status === "fits" ? (
        <Callout tone="note" title={`${form} fits this client`}>{check.rule && <p>{check.rule}</p>}</Callout>
      ) : (
        <Callout tone="attention" title={`Check that this client may use ${form}`}>{check.note && <p>{check.note}</p>}</Callout>
      )}

      {questions.length > 0 && (
        <fieldset className="rounded-lg border border-ps-border px-3 py-2">
          <legend className="text-2xs font-medium text-ps-body px-1">Tick what is true of this client for the year</legend>
          <div className="grid grid-cols-2 gap-x-4 gap-y-1 max-sm:grid-cols-1">
            {questions.map((q) => (
              <label key={q.code} className="flex items-start gap-2 text-2xs text-ps-body">
                <input type="checkbox" className="mt-0.5" checked={facts.yes.includes(q.code)}
                  onChange={(e) => onFacts({ ...facts, yes: e.target.checked ? [...facts.yes, q.code] : facts.yes.filter((c) => c !== q.code) })} />
                <span>{q.ask}</span>
              </label>
            ))}
          </div>
          <label className="mt-2 flex items-start gap-2 text-2xs font-medium text-ps-ink border-t border-ps-border pt-2">
            <input type="checkbox" className="mt-0.5" checked={facts.restChecked}
              onChange={(e) => onFacts({ ...facts, restChecked: e.target.checked })} />
            <span>I have checked the rest, and none of them is true</span>
          </label>
        </fieldset>
      )}

      {chosen.status !== "ruled_out" && simpler.some((f) => arrayOrEmpty<string>(f.because).length > 0 || f.status === "not_told") && !SIMPLE.includes(form) && (
        <ul className="text-3xs text-ps-label space-y-0.5">
          {simpler.map((f) => (
            <li key={f.form}>
              <span className="font-medium">{f.form}:</span>{" "}
              {f.status === "ruled_out" ? arrayOrEmpty<string>(f.because).join(" ")
                : f.status === "fits" ? "it fits too, and is shorter." : "not ruled out. Choose it to see what has to be checked."}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

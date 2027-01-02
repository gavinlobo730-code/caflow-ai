"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/field";
import type { Answer } from "@/lib/api/contract";

export type PTRegistration = {
  state: string; ptrc_number?: string | null; ptec_number?: string | null;
  return_frequency?: string | null; return_frequency_fy?: string | null;
};
type PTHowOften = { state: string; choices: { value: string; label: string }[]; note: string };
/** How often an employer files, where a state's due dates turn on it. The states, the year, each state's choices and its rule are the server's. */
export type PTFilingFrequency = { financial_year: string; asks: PTHowOften[] };

/**
 * A client's professional tax registrations, and for a state whose due dates turn on it, how often the client files there this year
 * (POST-B-152). The answer puts the year's dates on the compliance calendar, and the server's sentence about that is shown.
 */
export function PtRegistrationsTable({ clientId, rows, filing, busy, onRemove, onSaved }: {
  clientId: string; rows: PTRegistration[]; filing: PTFilingFrequency | null; busy: boolean;
  onRemove: (state: string) => void; onSaved: () => Promise<void>;
}) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const asks = arrayOrEmpty<PTHowOften>(filing?.asks);
  const asked = (state: string) => asks.find(a => a.state === state);
  const year = filing?.financial_year ?? "";

  /** "Not said" clears both halves: an answer belongs to the year it was given for. */
  async function save(state: string, value: string) {
    setSaving(true); setError(null); setSaid(null);
    try {
      const res = await api.payroll.savePtFilingFrequency({
        client_id: clientId, state, return_frequency: (value || null) as Answer<"PUT /api/payroll/statutory-identity/pt", "return_frequency"> | null, return_frequency_fy: value ? year : null,
      });
      if (!res.success) { setError(res.error || "Couldn't save how often this client files."); return; }
      setSaid(res.data?.calendar ?? null);
      await onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save how often this client files.");
    } finally {
      setSaving(false);
    }
  }

  if (rows.length === 0) return null;
  return (
    <>
      <div className="ps-table-scroll"><table className="w-full text-xs">
        <thead>
          <tr className="text-left text-3xs text-ps-label border-b border-ps-border bg-ps-bg">
            <th className="py-1.5">State</th><th>PTRC</th><th>PTEC</th>
            {filing && <th>Files its return, FY {year}</th>}<th></th>
          </tr>
        </thead>
        <tbody>
          {rows.map(r => (
            <tr key={r.state} className="border-b border-ps-border">
              <td className="py-1.5 font-medium text-ps-ink">{r.state}</td>
              <td className="text-ps-body">{r.ptrc_number || <span className="text-ps-hint">—</span>}</td>
              <td className="text-ps-body">{r.ptec_number || <span className="text-ps-hint">—</span>}</td>
              {filing && (
                <td className="text-ps-body">
                  {asked(r.state) ? (
                    <Select aria-label={`How often this client files professional tax in ${r.state} for FY ${year}`}
                      value={r.return_frequency_fy === year ? r.return_frequency ?? "" : ""} disabled={busy || saving}
                      onChange={e => save(r.state, e.target.value)}
                      size="sm" className="pl-2 py-1 w-auto">
                      <option value="">Not said</option>
                      {arrayOrEmpty<PTHowOften["choices"][number]>(asked(r.state)?.choices).map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
                    </Select>
                  ) : <span className="text-ps-hint">—</span>}
                </td>
              )}
              <td className="text-right">
                <Button variant="plain" size="none" onClick={() => onRemove(r.state)} disabled={busy || saving}
                  className="text-2xs text-state-problem hover:underline disabled:opacity-50">Remove</Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table></div>
      {asks.filter(a => rows.some(r => r.state === a.state)).map(a => <p key={a.state} className="text-2xs text-ps-label">{a.note}</p>)}
      {error && <p role="alert" className="text-2xs text-state-problem">{error}</p>}
      {said && <p role="status" className="text-2xs text-ps-body">{said}</p>}
    </>
  );
}

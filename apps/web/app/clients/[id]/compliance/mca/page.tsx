"use client";

import { Fragment, useState, useEffect, useCallback } from "react";
import { McaFilingPack } from "@/components/mca/McaFilingPack";
import { LlpWorkspace } from "@/components/llp/LlpWorkspace";
import Link from "next/link";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { useClientEntityType } from "@/lib/clients/useClientEntityType";
import { isCompaniesActCompany, mcaRegime, mcaScopeNote } from "@/lib/entityObligations";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { Badge } from "@/components/ui/badge";
import { ListSkeleton, TableSkeleton } from "@/components/ui/skeleton";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatCroreLakh, type PaiseInput } from "@/lib/money/format";
import { errorMessage } from "@/lib/api";
import { doingOf, failureSentence, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { arrayOrEmpty } from "@/lib/api/shape";
import { obligationNote } from "@/lib/compliance/obligationNote";

import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useFilingChoices } from "@/lib/mca/useFilingChoices";
import { chosenCompany, preselectedYear } from "@/lib/mca/filingChoices";
import { panProblem } from "@/lib/identifiers/pan";
import { dinProblem } from "@/lib/identifiers/din";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { toast } from "@/components/ui/use-toast";
import { EmptyState } from "@/components/ui/states";
import { Callout } from "@/components/ui/callout";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Input, Select } from "@/components/ui/field";
import { usePermissions } from "@/lib/auth/AuthContext";
import { PRODUCT_NAME } from "@/lib/brand";
import type { Body } from "@/lib/api/contract";
const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function getToken(): Promise<string> {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  return session?.access_token ?? "";
}

/** A refusal comes back in the envelope every caller already reads. A 422 —
 *  a malformed date of appointment, say — is `{"detail": [...]}` with no
 *  `error` key, so `r.error ?? "…"` showed the fallback over the field the
 *  server named. `errorMessage` reads a string detail, an array of them, and a
 *  body that is not JSON at all. */
async function apiFetch(path: string, opts?: RequestInit) {
  const token = await getToken();
  // A request that gets no answer, and a page that is not JSON, are said in the product's words (POST-A-406), by what the request was.
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

// Capital is `formatCroreLakh` (lib/money/format), the SAME renderer the firm
// MCA screen uses. This file had its own `crore()`, which divided PAISE by
// 1,00,00,000 — the crore in RUPEES — so ₹50 lakh of paid-up capital showed as
// "₹50.00 Cr": every company's capital 100× too large.

type MCATab = "companies" | "directors" | "annual" | "events" | "history";

const FILING_STATUS_COLORS: Record<string, string> = {
  not_started: "bg-ps-muted text-ps-body",
  in_progress: "bg-state-working-surface text-state-working",
  filed: "bg-state-ready-surface text-state-ready",
  overdue: "bg-state-problem-surface text-state-problem",
};

const KYC_COLORS: Record<string, string> = {
  active: "bg-state-ready-surface text-state-ready",
  pending: "bg-state-attention-surface text-state-attention",
  expired: "bg-state-problem-surface text-state-problem",
};

// ── Company Master ─────────────────────────────────────────────────────────

const EMPTY_COMPANY_FORM = {
  cin: "", company_name: "", incorporation_date: "", registered_address: "",
  authorized_capital_rupees: "", paid_up_capital_rupees: "", company_type: "",
};

function CompaniesTab({ clientId }: { clientId: string }) {
  // Adding a company asks `mca` `write` (POST-A-455).
  const mayWrite = usePermissions().can("mca", "write");
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no companies registered" — the
  // Supabase query's error field used to be destructured away entirely.
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ ...EMPTY_COMPANY_FORM });
  // The incorporation date is OPTIONAL: text that is not a date reads as blank, so a company typed with a mistyped date was saved with none and nothing said.
  const dates = useDateProblems();
  // The date's sentence is said once a save has been tried and withdrawn the moment the date is right (it was a copy that stayed after the fix).
  const refusal = useDateRefusal(dates.first);
  // Why the last Save was refused (this screen's own sentence or the server's). The form stays open with it, and with what was typed.
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // The company whose AGM or incorporation date is being recorded (POST-A-664), one at a time.
  const [datesFor, setDatesFor] = useState<Record<string, unknown> | null>(null);

  function openForm() {
    // The button stays on screen above an open form: pressing it again must not wipe a half-typed record (and leave a date box that holds unreadable text
    // half reset, because the box does not reset itself unless it is remounted).
    if (showNew) return;
    // A form opened for a second company holds nothing of the first (PRE-A-015).
    setForm({ ...EMPTY_COMPANY_FORM });
    setSaveError(null);
    refusal.clear();
    setShowNew(true);
  }
  function closeForm() {
    setShowNew(false);
    setSaveError(null);
    refusal.clear();
    setForm({ ...EMPTY_COMPANY_FORM });
  }

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const supabase = getSupabaseClient();
      const { data, error } = await selectAll(() => supabase
        .from("mca_companies")
        .select("id, company_name, cin, incorp_date, last_agm_date, registered_office, authorized_capital_paise, paid_up_capital_paise, company_category")
        .eq("client_id", clientId));
      if (error) throw error;
      setRows((data as Record<string, unknown>[]) ?? []);
      setLoadError(null);
    } catch (e) {
      setRows([]);
      setLoadError(failureSentence(e, "Couldn't load companies.", "read"));
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function saveNew() {
    setSaveError(null);
    if (dates.first) { refusal.refuse(); return; }
    const cinUp = form.cin.trim().toUpperCase();
    if (cinUp && !/^[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}$/.test(cinUp)) {
      toast({ title: "Invalid CIN. Format: U74999MH2020PTC123456 (21 chars, starts with L or U).", variant: "destructive" });
      return;
    }
    if (!form.company_type) { setSaveError("Choose what type of company it is."); return; }
    const { authorized_capital_rupees, paid_up_capital_rupees, ...company } = form;
    const authorised = paiseFromRupeeInput(authorized_capital_rupees);
    const paidUp = paiseFromRupeeInput(paid_up_capital_rupees);
    if (authorised === null || paidUp === null) {
      toast({ title: "Authorised and paid-up capital must be amounts in rupees, e.g. 2500000.", variant: "destructive" });
      return;
    }
    if (paidUp > authorised) {
      // Companies Act 2013 s.2(64)/s.2(84): paid-up capital is the portion of
      // the issued capital actually paid, so it cannot exceed what is
      // authorised. Catching it here is cheaper than an MCA rejection.
      toast({ title: "Paid-up capital cannot exceed authorised capital.", variant: "destructive" });
      return;
    }
    setSaving(true);
    try {
      // THE RESULT IS READ. It was awaited and dropped, so a refusal closed the form as though the company was saved; and a blank incorporation date
      // went to the server as "", which a DATE column cannot take, so a company with no date typed was not created at all (PRE-A-015).
      const res = await apiFetch("/api/mca-workspace/companies", {
        method: "POST",
        body: JSON.stringify({
          ...company,
          incorporation_date: form.incorporation_date || null,
          cin: cinUp,
          client_id: clientId,
          // Rupees typed, integer paise sent. paiseFromRupeeInput rather than
          // parseInt or Math.round(x * 100): it is exact by construction and
          // returns null for anything that is not an amount, so "25 lakh" is
          // refused instead of becoming ₹25.
          authorized_capital_paise: authorised,
          paid_up_capital_paise: paidUp,
        } satisfies Body<"POST /api/mca-workspace/companies">),
      });
      if (!res?.success) {
        setSaveError(res?.error ?? "The company was not added.");
        return;
      }
      closeForm();
      load();
    } catch (e) {
      setSaveError(failureSentence(e, "The company was not added.", "write"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="font-medium">Company Master</h3>
        {mayWrite && (
          <button onClick={openForm}
            className="text-sm px-3 py-1 bg-gold text-brand-dark rounded hover:bg-gold-hover">
            + Add Company
          </button>
        )}
      </div>

      {showNew && (
        <div className="border rounded p-4 bg-ps-bg space-y-3">
          <p className="text-sm font-medium">Register Company</p>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            {(([
              { key: "cin", placeholder: "CIN (e.g. U74999MH2020PTC123456)", maxLength: 21 },
              { key: "company_name", placeholder: "Company Name" },
              { key: "incorporation_date", placeholder: "Incorporation date", date: true },
              // In RUPEES, converted at the boundary below. These asked for
              // paise, so a CA registering ₹25,00,000 of authorised capital had
              // to type 250000000 — and one wrong zero files the company's
              // capital out by a factor of ten.
              { key: "authorized_capital_rupees", placeholder: "Authorised Capital (₹)" },
              { key: "paid_up_capital_rupees", placeholder: "Paid-up Capital (₹)" },
            ] as { key: string; placeholder: string; maxLength?: number; date?: boolean }[]).map(({ key, placeholder, maxLength, date }) => date ? (
              // The one date box: a typed "12/06/2019" is read by the one rule and sent as the ISO date the column takes, a day that has not come is refused
              // here (a company that has a CIN has been incorporated), and a blank one is sent as null.
              <label key={key} className="text-xs text-ps-label flex flex-col gap-1">
                Incorporation date (optional)
                <DateInput id="mca-company-incorporated" value={form.incorporation_date}
                  onChange={(v) => setForm((f) => ({ ...f, incorporation_date: v }))}
                  notAfter={todayIstISO()}
                  onStateChange={dates.watch("incorporated", "Incorporation date", { afterMax: true })}
                  className="py-1.5" />
              </label>
            ) : (
              <Input key={key} placeholder={placeholder} aria-label={placeholder} maxLength={maxLength}
                value={(form as Record<string, string>)[key]}
                onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))}
                className="py-1.5 w-auto" />
            )))}
            <Input placeholder="Registered Address" aria-label="Registered address" value={form.registered_address}
              onChange={(e) => setForm((f) => ({ ...f, registered_address: e.target.value }))}
              className="col-span-2 max-sm:col-span-1 py-1.5 w-auto" />
            <Select aria-label="Company type" value={form.company_type} onChange={(e) => setForm((f) => ({ ...f, company_type: e.target.value }))}
              className="py-1.5 w-auto">
              <option value="">Company type</option>
              {["PVT", "PUB", "OPC", "LLP"].map((t) => <option key={t}>{t}</option>)}
            </Select>
          </div>
          {(refusal.shown ?? saveError) && <p role="alert" className="text-xs text-state-problem">{refusal.shown ?? saveError}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={saveNew} disabled={saving}
              className="px-3 py-1 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">{saving ? "Saving…" : "Save"}</Button>
            {/* Held while a request is out: an answer that arrives after the form was closed (and opened for another record) would otherwise empty that one or show it
                this one's refusal. */}
            <button onClick={closeForm} disabled={saving} className="px-3 py-1 border rounded text-sm disabled:opacity-50">Cancel</button>
          </div>
        </div>
      )}

      {loading ? <ListSkeleton rows={3} /> : loadError ? (
        <div className="text-center py-6 space-y-2">
          <p className="text-sm text-state-problem font-medium">{loadError}</p>
          <button onClick={load} className="text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      ) : (
        <div className="space-y-3">
          {rows.map((c) => (
            <div key={c.id as string} className="border rounded p-4 space-y-1">
              <div className="flex justify-between items-start">
                <p className="font-medium">{c.company_name as string}</p>
                <span className="text-xs bg-ps-muted text-ps-body px-2 py-0.5 rounded">{c.company_category as string}</span>
              </div>
              <p className="text-xs text-ps-label font-mono">{c.cin as string}</p>
              {!!c.incorp_date && <p className="text-xs text-ps-label">Incorporated: {formatDate(c.incorp_date as string)}</p>}
              <p className="text-xs text-ps-label">
                {/* A One Person Company holds no AGM (s.96(1)); its member's resolution entered in the minutes book, signed and dated,
                    is deemed the meeting's date for every purpose of the Act (s.122(3)), so the date is named for what it is (POST-A-734). */}
                {isOnePersonCompany(c) ? "Member's resolution (s.122(3); no AGM): " : "Last AGM: "}
                {c.last_agm_date ? formatDate(c.last_agm_date as string) : "not recorded (ADT-1, AOC-4 and MGT-7 are counted from it)"}
                {mayWrite && (
                  <Button type="button" variant="plain" size="none" className="ml-2 text-xs text-brand underline"
                    onClick={() => setDatesFor(c)}>{isOnePersonCompany(c) ? "Record the resolution or correct dates" : "Record AGM or correct dates"}</Button>
                )}
              </p>
              <div className="flex gap-6 text-xs text-ps-label mt-2">
                <span>Auth. Capital: {formatCroreLakh(c.authorized_capital_paise as PaiseInput)}</span>
                <span>Paid-up: {formatCroreLakh(c.paid_up_capital_paise as PaiseInput)}</span>
              </div>
              {!!c.registered_office && <p className="text-xs text-ps-label mt-1">{c.registered_office as string}</p>}
            </div>
          ))}
          {rows.length === 0 && <p className="text-center text-ps-hint text-sm py-4">No companies registered.</p>}
        </div>
      )}
      {datesFor && (
        <CompanyDatesForm key={datesFor.id as string} company={datesFor} onClose={() => setDatesFor(null)}
          onSaved={() => { setDatesFor(null); load(); }} />
      )}
    </div>
  );
}

/** A One Person Company, by the category the Company Master records (migration 038's 'OPC'). */
function isOnePersonCompany(company: Record<string, unknown>): boolean {
  return String(company.company_category ?? "") === "OPC";
}

/** Record a company's last AGM, or correct its incorporation date (POST-A-664). The AGM moves the open AOC-4 and MGT-7 of the
 *  year it adopts; the server says which, and refuses a day that has not come or an AGM before incorporation, in words. */
function CompanyDatesForm({ company, onClose, onSaved }: {
  company: Record<string, unknown>; onClose: () => void; onSaved: () => void;
}) {
  const [agm, setAgm] = useState((company.last_agm_date as string) ?? "");
  const [incorporated, setIncorporated] = useState((company.incorp_date as string) ?? "");
  // A One Person Company's date is its member's resolution, deemed the meeting's date by s.122(3) (POST-A-734).
  const opc = isOnePersonCompany(company);
  const meetingLabel = opc ? "Member's resolution entered in the minutes book and dated on" : "Last AGM held on";
  const dates = useDateProblems();
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function save() {
    if (dates.first) { dates.refuseWith(setError); return; }
    const body: Record<string, string> = {};
    if (agm && agm !== company.last_agm_date) body.last_agm_date = agm;
    if (incorporated && incorporated !== company.incorp_date) body.incorporation_date = incorporated;
    if (Object.keys(body).length === 0) {
      setError(opc ? "Enter the date of the member's resolution, or a corrected incorporation date."
        : "Enter the AGM date, or a corrected incorporation date.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const res = await apiFetch(`/api/mca-workspace/companies/${company.id as string}`, { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/mca-workspace/companies/{company_id}">) });
      if (!res?.success) { setError((res?.error as string) || "The dates were not saved."); return; }
      const moved = arrayOrEmpty((res.data as { deadlines_moved?: unknown })?.deadlines_moved).length;
      toast({ title: "Saved", description: moved ? `${moved} annual filing deadline${moved === 1 ? "" : "s"} moved to this ${opc ? "resolution" : "AGM"}.` : "The dates are recorded." });
      onSaved();
    } catch (e) {
      setError(failureSentence(e, "The dates were not saved.", "write"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="border rounded p-4 space-y-3 bg-ps-bg mt-3">
      <p className="text-sm font-medium">{company.company_name as string}: {opc ? "member's resolution" : "AGM"} and incorporation</p>
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <div>
          <label htmlFor="mca-company-agm" className="block text-xs text-ps-label mb-1">{meetingLabel}</label>
          <DateInput className="py-1.5 w-auto" id="mca-company-agm" aria-label={meetingLabel} value={agm} onChange={(v) => setAgm(v)}
            onStateChange={dates.watch("agm", meetingLabel)} />
        </div>
        <div>
          <label htmlFor="mca-company-incorporated-fix" className="block text-xs text-ps-label mb-1">Incorporated on</label>
          <DateInput className="py-1.5 w-auto" id="mca-company-incorporated-fix" aria-label="Incorporated on" value={incorporated}
            onChange={(v) => setIncorporated(v)} onStateChange={dates.watch("incorporated", "Incorporated on")} />
        </div>
      </div>
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      <div className="flex gap-2">
        <Button type="button" onClick={save} disabled={saving}>{saving ? "Saving…" : "Save dates"}</Button>
        <Button type="button" variant="outline" onClick={onClose} disabled={saving}>Cancel</Button>
      </div>
    </div>
  );
}

// ── Directors ──────────────────────────────────────────────────────────────

const EMPTY_DIRECTOR_FORM = { din: "", name: "", designation: "Director", date_of_appointment: "", pan: "", kyc_due_date: "" };

/** DIR-3 KYC as Rule 12A stands since G.S.R. 943(E) (in force 31-03-2026, POST-A-735): by 30 June after every third consecutive financial year,
 *  and within thirty days of a change in contact details. The notification does not say from which year the three are counted, so no date is
 *  computed and the CA records each director's next one. */
const DIR3_KYC_NOTE = "Rule 12A (from 31 March 2026) asks every director to file DIR-3 KYC Web by 30 June after every third consecutive financial year, and within 30 days of a change in their mobile number, email or residential address. The amendment does not say from which year the three are counted, so no KYC date is worked out here: record each director's next due date.";

function DirectorsTab({ clientId }: { clientId: string }) {
  // Adding a director and changing a KYC status ask `mca` `write` (POST-A-455).
  const mayWrite = usePermissions().can("mca", "write");
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no directors added".
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ ...EMPTY_DIRECTOR_FORM });
  // An OPTIONAL date: text that is not a date reads as blank and the director would be saved with no appointment date and no word said
  // (frontend_ux-19).
  const dates = useDateProblems();
  // The date's sentence is said once a save has been tried and withdrawn the moment the date is right.
  const refusal = useDateRefusal(dates.first);
  // Why the last Save was refused — the server's sentence, or this screen's
  // own where it can tell before sending. The form stays open with it.
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // The answer to a KYC change (POST-A-391): it was awaited and dropped, so a refusal changed nothing on screen and looked like a button that does nothing.
  const [kycError, setKycError] = useState<string | null>(null);
  // The director whose next KYC due date is being recorded, if any (POST-A-735).
  const [kycDateFor, setKycDateFor] = useState<Record<string, unknown> | null>(null);

  function openForm() {
    // Not while it is open (the button stays on screen above it), and a form opened for a second director holds nothing of the first: it kept the typed DIN,
    // name and date through Cancel (PRE-A-015, found by the review of the fourteenth slice).
    if (showNew) return;
    setForm({ ...EMPTY_DIRECTOR_FORM });
    setSaveError(null);
    refusal.clear();
    setShowNew(true);
  }
  function closeForm() {
    setShowNew(false);
    setSaveError(null);
    refusal.clear();
    setForm({ ...EMPTY_DIRECTOR_FORM });
  }

  const load = useCallback(() => {
    setLoading(true);
    apiFetch(`/api/mca-workspace/directors?client_id=${clientId}`)
      .then((r) => {
        // A refusal of a row action is about the list as it stood: a list that has been read again (after a director was added, say) is not what it was said about.
        if (r.success) { setRows(arrayOrEmpty(r.data)); setLoadError(null); setKycError(null); }
        else { setRows([]); setLoadError(r.error ?? "Couldn't load directors."); }
      })
      .catch(() => { setRows([]); setLoadError("Couldn't load directors. Please try again."); })
      .finally(() => setLoading(false));
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function saveNew() {
    setSaveError(null);
    if (dates.first) { refusal.refuse(); return; }
    // Companies Act 2013 §153, through the one browser identifier module,
    // which reproduces `domain/validators.validate_din` — including that a BLANK
    // DIN is an error where a blank PAN is not, since a director without one is
    // not a director. The raw-value test here also cited the IT Act, which does
    // not allot a DIN.
    const dinIssue = dinProblem(form.din);
    if (dinIssue) {
      setSaveError(dinIssue);
      return;
    }
    if (!form.name.trim()) {
      setSaveError("Enter the director's full name.");
      return;
    }
    // IT Act §139A, through the one browser rule, which normalises the way
    // `domain/validators.validate_pan` — the authority this very endpoint calls —
    // does. A director's PAN typed with a stray space was refused here and
    // would have been accepted there.
    const panIssue = panProblem(form.pan);
    if (panIssue) {
      setSaveError(`${panIssue} IT Act §139A.`);
      return;
    }
    setSaving(true);
    try {
      // THE RESULT IS READ. It was awaited and dropped, so a refusal closed
      // the form as though it had saved. And a blank appointment date is sent
      // as null, never "": the column is a nullable DATE, and "" reached
      // Postgres as an invalid date that came back as a generic message.
      const res = await apiFetch("/api/mca-workspace/directors", {
        method: "POST",
        body: JSON.stringify({
          ...form,
          name: form.name.trim(),
          date_of_appointment: form.date_of_appointment || null,
          kyc_due_date: form.kyc_due_date || null,
          client_id: clientId,
        } satisfies Body<"POST /api/mca-workspace/directors">),
      });
      if (!res?.success) {
        setSaveError(res?.error ?? "The director was not added.");
        return;
      }
      closeForm();
      load();
    } catch (e) {
      setSaveError(failureSentence(e, "The director was not added.", "write"));
    } finally {
      setSaving(false);
    }
  }

  // THE ANSWER IS READ (POST-A-391). It was awaited and dropped, so a refusal (an error status, which this page's fetch turns into success false) changed
  // nothing on the screen and the KYC looked unchanged for no reason. The sentence is said above the table, where the button that raised it is.
  async function updateKYC(id: string, kyc_status: string) {
    setKycError(null);
    try {
      const res = await apiFetch(`/api/mca-workspace/directors/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ kyc_status } satisfies Body<"PATCH /api/mca-workspace/directors/{director_id}">),
      });
      if (!res?.success) {
        setKycError(res?.error ?? "The KYC status was not changed.");
        return;
      }
      load();
    } catch (e) {
      setKycError(failureSentence(e, "The KYC status was not changed.", "write"));
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="font-medium">Directors / DIN Register</h3>
        {mayWrite && (
          <button onClick={openForm}
            className="text-sm px-3 py-1 bg-gold text-brand-dark rounded hover:bg-gold-hover">
            + Add Director
          </button>
        )}
      </div>
      <p className="text-xs text-ps-label">{DIR3_KYC_NOTE}</p>

      {showNew && (
        <div className="border rounded p-4 bg-ps-bg space-y-3">
          <p className="text-sm font-medium">Add Director</p>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            {(([
              { key: "din", placeholder: "DIN (8 digits) *", maxLength: 8, required: true },
              { key: "name", placeholder: "Full Name *", required: true },
              { key: "pan", placeholder: "PAN (e.g. ABCPE1234F)", maxLength: 10, uppercase: true },
            ] as { key: string; placeholder: string; maxLength?: number; uppercase?: boolean; required?: boolean }[]).map(({ key, placeholder, maxLength, uppercase, required }) => (
              <Input key={key} placeholder={placeholder} maxLength={maxLength}
                required={required} aria-required={required}
                aria-label={placeholder.replace(" *", "")}
                value={(form as Record<string, string>)[key]}
                onChange={(e) => setForm((f) => ({ ...f, [key]: uppercase ? e.target.value.toUpperCase() : e.target.value }))}
                className="py-1.5 w-auto" />
            )))}
            {/* The one date field (frontend_ux-19): a typed "15/04/2024" is read by the one rule and stored as the ISO date the column
                takes, where it once reached the server as a value it could not store. */}
            <label className="text-xs text-ps-label flex flex-col gap-1">
              Date of appointment (optional)
              <DateInput id="mca-director-appointment" value={form.date_of_appointment}
                onChange={(v) => setForm((f) => ({ ...f, date_of_appointment: v }))}
                onStateChange={dates.watch("appointment", "Date of appointment")}
                className="py-1.5" />
            </label>
            <label className="text-xs text-ps-label flex flex-col gap-1">
              Next DIR-3 KYC due on (optional)
              <DateInput id="mca-director-kyc-due" value={form.kyc_due_date}
                onChange={(v) => setForm((f) => ({ ...f, kyc_due_date: v }))}
                onStateChange={dates.watch("kyc_due", "Next DIR-3 KYC due on")}
                className="py-1.5" />
            </label>
            <Select value={form.designation} onChange={(e) => setForm((f) => ({ ...f, designation: e.target.value }))}
              aria-label="Designation"
              className="py-1.5 w-auto">
              {["Managing Director", "Whole-time Director", "Director", "Independent Director", "Nominee Director"].map((d) => (
                <option key={d}>{d}</option>
              ))}
            </Select>
          </div>
          {(refusal.shown ?? saveError) && <p role="alert" className="text-xs text-state-problem">{refusal.shown ?? saveError}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={saveNew} disabled={saving || !form.din.trim() || !form.name.trim()}
              className="px-3 py-1 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">
              {saving ? "Saving…" : "Save"}
            </Button>
            <button onClick={closeForm} disabled={saving} className="px-3 py-1 border rounded text-sm disabled:opacity-50">Cancel</button>
          </div>
        </div>
      )}

      {kycError && <p role="alert" className="text-xs text-state-problem">{kycError}</p>}

      {loading ? <TableSkeleton cols={6} bare /> : (
        <div className="ps-table-scroll">
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="bg-ps-bg text-left">
                <th className="px-3 py-2 border-b">DIN</th>
                <th className="px-3 py-2 border-b">Name</th>
                <th className="px-3 py-2 border-b">Designation</th>
                <th className="px-3 py-2 border-b">Appointment</th>
                <th className="px-3 py-2 border-b">KYC</th>
                <th className="px-3 py-2 border-b">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id as string} className="border-b hover:bg-ps-bg">
                  <td className="px-3 py-2 font-mono text-xs">{r.din as string}</td>
                  <td className="px-3 py-2">{r.director_name as string}</td>
                  <td className="px-3 py-2 text-xs">{r.designation as string}</td>
                  <td className="px-3 py-2 text-xs">{formatDate(r.date_of_appointment as string | null)}</td>
                  <td className="px-3 py-2">
                    <span className={`text-xs px-2 py-0.5 rounded-full ${KYC_COLORS[r.kyc_status as string] ?? ""}`}>
                      {r.kyc_status as string}
                    </span>
                    <span className="block text-3xs text-ps-label mt-1">
                      {r.kyc_due_date ? `Next due ${formatDate(r.kyc_due_date as string)}` : "No due date recorded"}
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-2">
                      {r.kyc_status !== "active" && mayWrite && (
                        <Button variant="plain" size="none" onClick={() => updateKYC(r.id as string, "active")}
                          className="text-xs px-2 py-0.5 border rounded hover:bg-state-ready-surface text-state-ready">
                          Mark KYC Active
                        </Button>
                      )}
                      {mayWrite && (
                        <Button variant="plain" size="none" onClick={() => setKycDateFor(r)}
                          className="text-xs px-2 py-0.5 border rounded hover:bg-ps-bg text-brand">
                          Record KYC due date
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
              {loadError ? (
                <tr><td colSpan={6} className="px-3 py-6 text-center"><div>
                  <p className="text-sm text-state-problem font-medium">{loadError}</p>
                  <button onClick={load} className="mt-2 text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
                </div></td></tr>
              ) : rows.length === 0 && (
                <tr><td colSpan={6}>
                  <EmptyState
                    className="py-8"
                    title="No directors added"
                    description="Record each director with their DIN, PAN and KYC status."
                    action={
                      <EmptyStateActions>
                        <EmptyStateAction requires={["mca", "write"]} label="Add Director"
                          onClick={openForm} />
                      </EmptyStateActions>
                    }
                  />
                </td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      {kycDateFor && (
        <DirectorKycDateForm key={kycDateFor.id as string} director={kycDateFor} onClose={() => setKycDateFor(null)}
          onSaved={() => { setKycDateFor(null); load(); }} />
      )}
    </div>
  );
}

/** Record a director's next DIR-3 KYC due date (POST-A-735). The date is the CA's: Rule 12A as substituted by G.S.R. 943(E) counts three
 *  financial years from a start the notification does not name, so nothing here works one out. */
function DirectorKycDateForm({ director, onClose, onSaved }: {
  director: Record<string, unknown>; onClose: () => void; onSaved: () => void;
}) {
  const [due, setDue] = useState((director.kyc_due_date as string) ?? "");
  const dates = useDateProblems();
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function save() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!due) { setError("Enter the date the director's next DIR-3 KYC is due."); return; }
    setSaving(true);
    setError(null);
    try {
      const res = await apiFetch(`/api/mca-workspace/directors/${director.id as string}`, { method: "PATCH", body: JSON.stringify({ kyc_due_date: due } satisfies Body<"PATCH /api/mca-workspace/directors/{director_id}">) });
      if (!res?.success) { setError((res?.error as string) || "The KYC due date was not saved."); return; }
      toast({ title: "Saved", description: "The director's next KYC due date is recorded." });
      onSaved();
    } catch (e) {
      setError(failureSentence(e, "The KYC due date was not saved.", "write"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="border rounded p-4 space-y-3 bg-ps-bg">
      <p className="text-sm font-medium">{director.director_name as string}: next DIR-3 KYC due date</p>
      <div className="max-w-xs">
        <label htmlFor="mca-director-kyc-due-fix" className="block text-xs text-ps-label mb-1">Next DIR-3 KYC due on</label>
        <DateInput className="py-1.5 w-auto" id="mca-director-kyc-due-fix" aria-label="Next DIR-3 KYC due on" value={due} onChange={(v) => setDue(v)}
          onStateChange={dates.watch("kyc_due", "Next DIR-3 KYC due on")} />
      </div>
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      <div className="flex gap-2">
        <Button type="button" onClick={save} disabled={saving}>{saving ? "Saving…" : "Save date"}</Button>
        <Button type="button" variant="outline" onClick={onClose} disabled={saving}>Cancel</Button>
      </div>
    </div>
  );
}

// ── Filings (Annual or Event) ──────────────────────────────────────────────

const EMPTY_FILING_FORM = { form_type: "", financial_year: "", due_date: "", description: "" };
/** The year list's last option: the CA types a year the calendar does not hold open. */
const ANOTHER_YEAR = "__another__";

/** The forms the annual-filing pack covers (`domain/mca/annual_filing_pack.FORMS`). */
const PACK_FORMS = new Set(["AOC-4", "MGT-7", "MGT-7A"]);

function FilingsTab({ clientId, category, forms }: { clientId: string; category: "annual" | "event"; forms?: string[] }) {
  // Which row's "How to file" pack is open (POST-A-476); one at a time.
  const [packFor, setPackFor] = useState<string | null>(null);
  // Start asks `mca` `write` (an Executive and above) and Mark Filed asks `mca` `approve` (a Manager or a Partner); both
  // were drawn to every member and came back refused (POST-A-455).
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayWrite = canDo("mca", "write");
  const mayApprove = canDo("mca", "approve");
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no filings of this category yet".
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ ...EMPTY_FILING_FORM });
  // The due date is REQUIRED: `mca_filings.due_date` is `DATE NOT NULL`. Text that is not a date reads as blank, and a blank one used to go to the server as "", which
  // a DATE column cannot take, so a filing typed with no due date (or a mistyped one) was not created at all and the form closed as though it had been (PRE-A-015).
  const newDates = useDateProblems();
  // The date's sentence is said once a save has been tried and withdrawn the moment the date is right.
  const newRefusal = useDateRefusal(newDates.first);
  const [newError, setNewError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  // WHICH COMPANY AND WHICH YEAR (POST-A-291). The calendar's obligation is the client's and the filings are each company's, so a filing for a
  // client with several companies must name one or it can never close the obligation; and the year is offered from the obligations the
  // calendar holds open for this form. Asked again whenever the form changes, the newest answer only.
  const { state: choices, retry: readChoicesAgain } = useFilingChoices(showNew ? clientId : "", form.form_type,
    (c, f) => apiFetch(`/api/mca-workspace/filing-choices?client_id=${encodeURIComponent(c)}&form_type=${encodeURIComponent(f)}`),
    "Try again to choose the company and the year; meanwhile the year can be typed, and a client with several companies is asked which one "
    + "when the filing is saved.");
  const [companyId, setCompanyId] = useState("");
  // The CA chose "Another year" from the list, or no list was offered: the year is typed.
  const [yearTyped, setYearTyped] = useState(false);
  const offeredYears = choices.kind === "read" ? choices.choices.periods ?? [] : [];
  useEffect(() => {
    // A new answer is a new form (or a second read): a company chosen stays chosen while it is still offered, since the companies do not
    // depend on the form, and the year is the new answer's (the only open one, or nothing to choose from or type over).
    if (choices.kind !== "read") return;
    const offered = choices.choices.companies;
    setCompanyId((id) => (offered.some((c) => c.id === id) ? id : ""));
    setYearTyped(false);
    setForm((f) => ({ ...f, financial_year: preselectedYear(choices.choices) }));
  }, [choices]);
  // The answer to a status change (POST-A-391), said above the table.
  const [statusError, setStatusError] = useState<string | null>(null);
  const [confirmFiling, setConfirmFiling] = useState<Record<string, unknown> | null>(null);
  const [srn, setSrn] = useState("");
  const [filingDate, setFilingDate] = useState("");
  // Text that is not a date is said in the date's own sentence, not as "Filing date is required" (frontend_ux-19).
  const filingDates = useDateProblems();
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  // What the server said about the compliance calendar when a filing was recorded as filed and its obligation was not
  // closed by the same click (POST-A-267). The sentence is the server's; the page decides nothing about the state.
  const [calendarNote, setCalendarNote] = useState<string | null>(null);

  const annualForms = ["AOC-4", "MGT-7", "ADT-1"];
  const eventForms = ["DIR-12", "INC-22", "SH-7", "CHG-1", "CHG-4"];
  const formOptions = forms ?? (category === "annual" ? annualForms : eventForms);

  // No filing walk-through is offered for an MCA form: no software can file one, so the owner retired it on 16-12-2026
  // (POST-A-476). The CA files on the MCA portal and records it with Mark Filed.

  const load = useCallback(() => {
    setLoading(true);
    apiFetch(`/api/mca-workspace/filings?client_id=${clientId}`)
      .then((r) => {
        if (r.success) {
          const all: Record<string, unknown>[] = r.data;
          setRows(all.filter((f) => f.category === category));
          setLoadError(null);
          // A refusal of a row action is about the list as it stood: a list read again (after a filing was created, say) is not what it was said about.
          setStatusError(null);
        } else {
          setRows([]);
          setLoadError(r.error ?? "Couldn't load filings.");
        }
      })
      .catch(() => { setRows([]); setLoadError("Couldn't load filings. Please try again."); })
      .finally(() => setLoading(false));
  }, [clientId, category]);

  useEffect(() => { load(); }, [load]);

  function openNew() {
    // Not while it is open (the button stays on screen above it), and a form opened for a second filing holds nothing of the first.
    if (showNew) return;
    setForm({ ...EMPTY_FILING_FORM });
    setCompanyId("");
    setYearTyped(false);
    setNewError(null);
    newRefusal.clear();
    setShowNew(true);
  }
  function closeNew() {
    setShowNew(false);
    setNewError(null);
    newRefusal.clear();
    setForm({ ...EMPTY_FILING_FORM });
  }

  async function saveNew() {
    setNewError(null);
    if (newDates.first) { newRefusal.refuse(); return; }
    // A blank box is not an unreadable one (the box hands up "" for both and reports which): the due date is required, and said in the date's own words.
    if (!form.due_date) { setNewError("Due date: enter the date this form is due."); return; }
    const company = choices.kind === "read" ? chosenCompany(choices.choices, companyId) : null;
    if (choices.kind === "read" && choices.choices.company_required && !company) {
      setNewError("Company: choose the company this filing is for. The calendar's obligation closes only when each of this client's companies has filed.");
      return;
    }
    if (offeredYears.length > 0 && !yearTyped && !form.financial_year) {
      setNewError("Financial year: choose the year this filing is for, or Another year to type it.");
      return;
    }
    setCreating(true);
    try {
      // THE RESULT IS READ. It was awaited and dropped, so a refusal closed the form as though the filing was created; and a blank due date went to the
      // server as "", so a filing with no due date typed was not created at all.
      const res = await apiFetch("/api/mca-workspace/filings", {
        method: "POST",
        body: JSON.stringify({ ...form, client_id: clientId, company_id: company?.id ?? null } satisfies Body<"POST /api/mca-workspace/filings">),
      });
      if (!res?.success) {
        setNewError(res?.error ?? "The filing was not created.");
        // The server asked which company, and the choice could not be offered: read the client's companies again so it can be.
        if (choices.kind === "unreadable") readChoicesAgain();
        return;
      }
      closeNew();
      load();
    } catch (e) {
      setNewError(failureSentence(e, "The filing was not created.", "write"));
    } finally {
      setCreating(false);
    }
  }

  // THE ANSWER IS READ (POST-A-391): see updateKYC.
  async function updateStatus(id: string, status: string) {
    setStatusError(null);
    try {
      const res = await apiFetch(`/api/mca-workspace/filings/${id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status, ca_approved: true } satisfies Body<"PATCH /api/mca-workspace/filings/{filing_id}/status">),
      });
      if (!res?.success) {
        setStatusError(res?.error ?? "The filing's status was not changed.");
        return;
      }
      load();
    } catch (e) {
      setStatusError(failureSentence(e, "The filing's status was not changed.", "write"));
    }
  }

  // CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: marking a filing as "filed" requires
  // an explicit SRN and confirmation, mirroring the Mark-as-Filed workflow used
  // by the GSTR-1/GSTR-3B/TDS/ITR filing pages.
  function openConfirmFiling(row: Record<string, unknown>) {
    setConfirmFiling(row);
    setSrn("");
    // Starts EMPTY (PRE-A-015): the day a form was filed on MCA21 is the CA's statement, not the day it is recorded here.
    setFilingDate("");
    setConfirmError(null);
  }

  async function confirmMarkFiled() {
    if (!confirmFiling) return;
    if (filingDates.first) { filingDates.refuseWith(setConfirmError); return; }
    if (!srn.trim()) {
      setConfirmError("SRN is required");
      return;
    }
    if (!filingDate) {
      setConfirmError("Filing date is required");
      return;
    }
    setConfirming(true);
    setConfirmError(null);
    setCalendarNote(null);
    try {
      const res = await apiFetch(`/api/mca-workspace/filings/${confirmFiling.id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: "filed", ca_approved: true, srn: srn.trim(), filing_date: filingDate } satisfies Body<"PATCH /api/mca-workspace/filings/{filing_id}/status">),
      });
      if (!res.success) throw new Error(res.error ?? "Failed to update status");
      setCalendarNote(obligationNote(res.data));
      setConfirmFiling(null);
      load();
    } catch (err) {
      setConfirmError(failureSentence(err, "Failed to update status", "write"));
    } finally {
      setConfirming(false);
    }
  }

  return (
    <div className="space-y-4">
      {calendarNote && (
        <Callout tone="note" title="Recorded as filed. The compliance calendar was not marked filed.">
          <span>{calendarNote}</span>{" "}
          <button onClick={() => setCalendarNote(null)} className="underline">Dismiss</button>
        </Callout>
      )}
      <div className="flex justify-between items-center">
        <h3 className="font-medium">{category === "annual" ? "Annual" : "Event"} Filings</h3>
        {mayWrite && (
          <button onClick={openNew}
            className="text-sm px-3 py-1 bg-gold text-brand-dark rounded hover:bg-gold-hover">
            + New Filing
          </button>
        )}
      </div>

      {showNew && (
        <div className="border rounded p-4 bg-ps-bg space-y-3">
          <p className="text-sm font-medium">Create Filing</p>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Select aria-label="Form" value={form.form_type} onChange={(e) => setForm((f) => ({ ...f, form_type: e.target.value }))}
              className="py-1.5 w-auto">
              <option value="">Select Form</option>
              {formOptions.map((f) => <option key={f}>{f}</option>)}
            </Select>
            {choices.kind === "read" && choices.choices.companies.length > 1 && (
              <Select aria-label="Company" value={companyId} onChange={(e) => setCompanyId(e.target.value)}
                className="py-1.5 w-auto">
                <option value="">Choose the company</option>
                {choices.choices.companies.map((c) => (
                  <option key={c.id} value={c.id}>{c.company_name}{c.cin ? ` · ${c.cin}` : ""}</option>
                ))}
              </Select>
            )}
            {choices.kind === "read" && choices.choices.companies.length === 1 && (
              <p className="text-sm text-ps-label self-center" data-testid="mca-new-filing-company">
                For {choices.choices.companies[0].company_name}{choices.choices.companies[0].cin ? ` · ${choices.choices.companies[0].cin}` : ""}
              </p>
            )}
            {offeredYears.length > 0 && !yearTyped ? (
              <Select aria-label="Financial year" value={form.financial_year}
                onChange={(e) => {
                  if (e.target.value === ANOTHER_YEAR) { setYearTyped(true); setForm((f) => ({ ...f, financial_year: "" })); return; }
                  setForm((f) => ({ ...f, financial_year: e.target.value }));
                }}
                className="py-1.5 w-auto">
                <option value="">Choose the year</option>
                {offeredYears.map((y) => (
                  <option key={y.financial_year} value={y.financial_year}>
                    FY {y.financial_year}{y.due_date ? ` · due ${formatDate(y.due_date)}` : ""}
                  </option>
                ))}
                <option value={ANOTHER_YEAR}>Another year…</option>
              </Select>
            ) : (
              <Input placeholder="Financial Year (e.g. 2025-26)" aria-label="Financial year (for example 2025-26)" value={form.financial_year}
                onChange={(e) => setForm((f) => ({ ...f, financial_year: e.target.value }))}
                className="py-1.5 w-auto" />
            )}
            <label className="text-xs text-ps-label flex flex-col gap-1">
              Due date
              <DateInput id="mca-new-filing-due-date" value={form.due_date}
                onChange={(v) => setForm((f) => ({ ...f, due_date: v }))}
                onStateChange={newDates.watch("due", "Due date")}
                className="py-1.5" />
            </label>
            <Input placeholder="Description (optional)" aria-label="Description (optional)" value={form.description}
              onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
              className="py-1.5 w-auto" />
          </div>
          {choices.kind === "unreadable" && (
            <p className="text-xs text-ps-label">
              {choices.sentence}{" "}
              <button type="button" onClick={readChoicesAgain} className="underline">Try again</button>
            </p>
          )}
          {choices.kind === "read" && offeredYears.length === 0 && choices.choices.periods_note && (
            <p className="text-xs text-ps-label">{choices.choices.periods_note}</p>
          )}
          {(newRefusal.shown ?? newError) && <p role="alert" className="text-xs text-state-problem">{newRefusal.shown ?? newError}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={saveNew} disabled={!form.form_type || creating || choices.kind === "loading"}
              className="px-3 py-1 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">{creating ? "Saving…" : "Save"}</Button>
            <button onClick={closeNew} disabled={creating} className="px-3 py-1 border rounded text-sm disabled:opacity-50">Cancel</button>
          </div>
        </div>
      )}

      {statusError && <p role="alert" className="text-xs text-state-problem">{statusError}</p>}

      {loading ? <TableSkeleton cols={5} bare /> : (
        <div className="ps-table-scroll">
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="bg-ps-bg text-left">
                <th className="px-3 py-2 border-b">Form</th>
                <th className="px-3 py-2 border-b">FY</th>
                <th className="px-3 py-2 border-b">Due Date</th>
                <th className="px-3 py-2 border-b">Status</th>
                <th className="px-3 py-2 border-b">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <Fragment key={r.id as string}>
                <tr className="border-b hover:bg-ps-bg">
                  <td className="px-3 py-2 font-medium">{r.form_type as string}</td>
                  <td className="px-3 py-2">{r.financial_year as string ?? "—"}</td>
                  <td className="px-3 py-2 text-xs">{formatDate(r.due_date as string | null)}</td>
                  <td className="px-3 py-2">
                    <span className={`text-xs px-2 py-0.5 rounded-full ${FILING_STATUS_COLORS[r.status as string] ?? ""}`}>
                      {(r.status as string)?.replace("_", " ")}
                    </span>
                  </td>
                  <td className="px-3 py-2 space-x-2">
                    {r.status === "not_started" && mayWrite && (
                      <Button variant="plain" size="none" onClick={() => updateStatus(r.id as string, "in_progress")}
                        className="text-xs px-2 py-0.5 border rounded hover:bg-ps-muted">Start</Button>
                    )}
                    {r.status === "in_progress" && permissionsRead && !mayApprove && (
                      <span className="text-xs text-ps-label">Recording the filing needs permission to approve MCA filings, so the button is not shown to you</span>
                    )}
                    {r.status === "in_progress" && mayApprove && (
                      <button onClick={() => openConfirmFiling(r)}
                        className="text-xs px-2 py-0.5 border rounded hover:bg-state-ready-surface text-state-ready">
                        Mark Filed (CA)
                      </button>
                    )}
                    {/* How the form is filed with the Registrar (POST-A-476): the annual forms only, which the pack covers. */}
                    {PACK_FORMS.has(r.form_type as string) && Boolean(r.financial_year) && r.status !== "filed" && (
                      <Button variant="plain" size="none" aria-expanded={packFor === r.id}
                        onClick={() => setPackFor(packFor === r.id ? null : (r.id as string))}
                        className="text-xs px-2 py-0.5 border rounded hover:bg-ps-muted">
                        {packFor === r.id ? "Hide how to file" : "How to file"}
                      </Button>
                    )}
                  </td>
                </tr>
                {packFor === r.id && (
                  <tr className="border-b">
                    <td colSpan={5} className="px-3 py-3">
                      <McaFilingPack clientId={clientId} form={r.form_type as string} financialYear={r.financial_year as string} />
                    </td>
                  </tr>
                )}
                </Fragment>
              ))}
              {loadError ? (
                <tr><td colSpan={5} className="px-3 py-6 text-center"><div>
                  <p className="text-sm text-state-problem font-medium">{loadError}</p>
                  <button onClick={load} className="mt-2 text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
                </div></td></tr>
              ) : rows.length === 0 && (
                <tr><td colSpan={5} className="px-3 py-4 text-center text-ps-hint"><div>No {category} filings.</div></td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {confirmFiling && (
        <div className="border rounded p-4 bg-state-attention-surface border-state-attention-border space-y-3">
          <div>
            <p className="text-sm font-medium">Confirm Filing — {confirmFiling.form_type as string}</p>
            <p className="text-xs text-state-attention mt-1">
              This records an already-filed ROC form. {PRODUCT_NAME} does NOT auto-submit to the MCA21
              portal. Verify the SRN before confirming.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Input placeholder="SRN (required)" aria-label="SRN (required)" value={srn}
              onChange={(e) => setSrn(e.target.value)}
              className="font-mono py-1.5 w-auto" />
            {/* Keyed by the filing: the box does not reset text it could not read, so a second row's panel opened over "abc" typed for the first would still hold it. */}
            <DateInput key={String(confirmFiling.id)} id="mca-confirm-filing-date" aria-label="Filing date" value={filingDate}
              notAfter={todayIstISO()}
              onChange={setFilingDate}
              onStateChange={filingDates.watch("filingDate", "Filing date", { afterMax: true })}
              className="py-1.5" />
          </div>
          {confirmError && <p className="text-xs text-state-problem">{confirmError}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={confirmMarkFiled} disabled={confirming}
              className="px-3 py-1 bg-state-ready hover:bg-state-ready/90 text-white rounded text-sm disabled:opacity-50">
              {confirming ? "Saving…" : "Confirm Filing"}
            </Button>
            <button onClick={() => setConfirmFiling(null)} className="px-3 py-1 border rounded text-sm">Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

// ── Filing History ─────────────────────────────────────────────────────────

function FilingHistoryTab({ clientId }: { clientId: string }) {
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no filed records".
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(() => {
    setLoading(true);
    apiFetch(`/api/mca-workspace/filing-history?client_id=${clientId}`)
      .then((r) => {
        if (r.success) { setRows(arrayOrEmpty(r.data)); setLoadError(null); }
        else { setRows([]); setLoadError(r.error ?? "Couldn't load filing history."); }
      })
      .catch(() => { setRows([]); setLoadError("Couldn't load filing history. Please try again."); })
      .finally(() => setLoading(false));
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  return (
    <div className="space-y-4">
      <h3 className="font-medium">Filing History</h3>
      {loading ? <TableSkeleton cols={5} bare /> : (
        <div className="ps-table-scroll">
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="bg-ps-bg text-left">
                <th className="px-3 py-2 border-b">Form</th>
                <th className="px-3 py-2 border-b">FY</th>
                <th className="px-3 py-2 border-b">SRN</th>
                <th className="px-3 py-2 border-b">Filed Date</th>
                <th className="px-3 py-2 border-b">Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id as string} className="border-b hover:bg-ps-bg">
                  <td className="px-3 py-2 font-medium">{r.form_type as string}</td>
                  <td className="px-3 py-2">{r.financial_year as string ?? "—"}</td>
                  <td className="px-3 py-2 font-mono text-xs">{r.srn as string ?? "—"}</td>
                  <td className="px-3 py-2 text-xs">{formatDate(r.filed_date as string | null)}</td>
                  <td className="px-3 py-2">
                    <span className={`text-xs px-2 py-0.5 rounded-full ${FILING_STATUS_COLORS[r.status as string] ?? ""}`}>
                      {r.status as string}
                    </span>
                  </td>
                </tr>
              ))}
              {loadError ? (
                <tr><td colSpan={5} className="px-3 py-6 text-center"><div>
                  <p className="text-sm text-state-problem font-medium">{loadError}</p>
                  <button onClick={load} className="mt-2 text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
                </div></td></tr>
              ) : rows.length === 0 && (
                <tr><td colSpan={5} className="px-3 py-4 text-center text-ps-hint"><div>No filed records.</div></td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ── Main Page ──────────────────────────────────────────────────────────────

/** The two forms an LLP files each year, as the filing record names them. */
const LLP_FORMS = ["LLP-11", "LLP-8"];

const TABS: { id: MCATab; label: string }[] = [
  { id: "companies", label: "Company Master" },
  { id: "directors", label: "Directors" },
  { id: "annual", label: "Annual Filings" },
  { id: "events", label: "Event Filings" },
  { id: "history", label: "Filing History" },
];

/**
 * What this page says to a client that cannot file the Companies Act forms.
 *
 * "No companies registered" was the old answer for a proprietorship, and it
 * reads like missing data — as though somebody had forgotten to add the
 * company. The obligation does not exist, so the page says which regime the
 * client is actually in and why. lib/entityObligations.ts is the authority
 * for both the classification and this wording.
 */
function McaOutOfScope({ clientId, entityType }: { clientId: string; entityType: string | null }) {
  const note = mcaScopeNote(entityType);
  return (
    <div className="p-4 sm:p-6 space-y-6">
      <h2 className="text-xl font-semibold">MCA / ROC Compliance</h2>
      <div className="max-w-2xl space-y-3 rounded-lg border border-ps-border bg-ps-bg p-5">
        <p className="text-sm font-medium text-ps-ink">
          This client has no filings with the Ministry of Corporate Affairs.
        </p>
        <p className="text-xs leading-relaxed text-ps-label">{note}</p>
        <Link
          href={`/clients/${clientId}/compliance/`}
          className="inline-block text-xs font-medium text-link hover:underline"
        >
          Back to Compliance
        </Link>
      </div>
    </div>
  );
}

export default function MCAWorkspacePage() {
  const { clientId } = useClientNav();
  // MCA/ROC is not universal: AOC-4 (§137), MGT-7 (§92) and ADT-1 (§139) bind
  // companies incorporated under the Companies Act 2013, and those are the
  // only forms this workspace implements. An LLP files on the MCA too, but
  // Form 11 / Form 8 under the LLP Act 2008, so it has a workspace of its own.
  const entity = useClientEntityType(clientId);
  const [tab, setTab] = useState<MCATab>("companies");

  if (!clientId || clientId === "_placeholder") {
    return <p className="text-sm text-ps-label p-4 sm:p-6">Select a client to view MCA workspace.</p>;
  }

  // Never flash the company workspace at a client that will not keep it: wait
  // for the entity type before deciding. On a failed read we fall through to
  // the workspace — the gate is an affordance, not an access control, and a
  // transient failure must not lock a company's CA out of its own filings.
  if (entity.loading) {
    return <div className="p-4 sm:p-6"><ListSkeleton rows={4} /></div>;
  }
  if (entity.error === null && mcaRegime(entity.entityType) === "llp-act") {
    return (
      <LlpWorkspace clientId={clientId} filings={<FilingsTab clientId={clientId} category="annual" forms={LLP_FORMS} />} history={<FilingHistoryTab clientId={clientId} />} />
    );
  }
  if (entity.error === null && !isCompaniesActCompany(entity.entityType)) {
    return <McaOutOfScope clientId={clientId} entityType={entity.entityType} />;
  }

  return (
    <div className="p-4 sm:p-6 space-y-6">
      <div className="flex items-center justify-between">
        <h2 className="text-xl font-semibold">MCA Compliance Workspace</h2>
        <Badge variant="outline" className="text-state-attention border-state-attention-border bg-state-attention-surface text-xs">
          CA Review Required before filing
        </Badge>
      </div>

      <div className="flex gap-1 border-b ps-tabs">
        {TABS.map((t) => (
          <button key={t.id} onClick={() => setTab(t.id)}
            className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors ${
              tab === t.id
                ? "border-brand text-brand"
                : "border-transparent text-ps-label hover:text-ps-body"
            }`}>
            {t.label}
          </button>
        ))}
      </div>

      <div>
        {tab === "companies" && <CompaniesTab clientId={clientId} />}
        {tab === "directors" && <DirectorsTab clientId={clientId} />}
        {tab === "annual" && <FilingsTab clientId={clientId} category="annual" />}
        {tab === "events" && <FilingsTab clientId={clientId} category="event" />}
        {tab === "history" && <FilingHistoryTab clientId={clientId} />}
      </div>
    </div>
  );
}

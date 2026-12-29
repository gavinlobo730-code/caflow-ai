"use client";

import { Fragment, useEffect, useState, useCallback, useRef } from "react";
import { Plus, Loader2, FileText, ChevronRight, AlertTriangle, CheckCircle } from "lucide-react";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { useClientEntityType } from "@/lib/clients/useClientEntityType";
import { getSupabaseClient } from "@/lib/supabase/client";
import { TransactionListSkeleton, LoadingRegion } from "@/components/ui/skeleton";
import FilingDemoWizard, { fetchFilingDemoCapabilities } from "@/components/FilingDemoWizard";
import { assessmentYearFor, financialYearChoicesAround } from "@/lib/dates/periods";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { YearPicker } from "@/components/ui/year-picker";
import { objectWithLists } from "@/lib/api/shape";
import { errorMessage } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { toast } from "@/components/ui/use-toast";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { BooksSchedulesPanel, type BooksSchedules } from "@/components/tax/BooksSchedulesPanel";
import { ScheduleRows, type ScheduleOfRows } from "@/components/tax/ScheduleRows";
import { ItrFormCheck, NO_FACTS, type FormFacts } from "@/components/tax/ItrFormCheck";
import { ItrVerificationPanel } from "@/components/tax/ItrVerificationPanel";
import { obligationNote } from "@/lib/compliance/obligationNote";
import { lossRecordAnswer, lossRecordNote } from "@/lib/tax/lossRecordNote";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { doingOf, failureSentence, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { RETURN_YEAR_LABEL, returnYearText, returnYearTitle } from "@/lib/income-tax/assessmentYear";
import { usePermissions } from "@/lib/auth/AuthContext";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** A refusal comes back in the envelope every caller already reads.
 *
 *  The ITR endpoints refuse with HTTPException, whose body is
 *  `{"detail": "..."}` with no `error` key — so every `res.error ?? "Failed"`
 *  below showed the word "Failed" where the server had written the sentence
 *  naming what to fix (a duplicate original return, a draft that cannot skip
 *  review). Normalised ONCE here rather than at each call site, through
 *  lib/api's `errorMessage`, which also reads a 422's array of messages. */
async function apiFetch(path: string, opts?: RequestInit) {
  const { supabase } = await import("@/lib/supabase/client");
  const { data: { session } } = await supabase.auth.getSession();
  const token = session?.access_token;
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${BASE}${path}`, {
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

const STATUS_ORDER = ["draft", "review", "partner_review", "ready_for_filing", "filed"];
const STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  review: "Review",
  partner_review: "Partner Review",
  ready_for_filing: "Ready for Filing",
  filed: "Filed",
};
const STATUS_COLOR: Record<string, string> = {
  draft: "bg-ps-muted text-ps-label",
  review: "bg-state-attention-surface text-state-attention",
  partner_review: "bg-state-attention-surface text-state-attention",
  ready_for_filing: "bg-state-attention-surface text-state-attention",
  filed: "bg-state-ready-surface text-state-ready",
};

// The forms are SERVED, not listed here (IT-23). This array said
// ["ITR-3","ITR-5","ITR-6","ITR-7"] while apps/api held verified field mappings
// and a committed Department JSON schema for all seven — so a salaried client
// (ITR-1/2) or a presumptive one (ITR-4) could not have a filing record created
// at all. `GET /api/itr/forms` answers off domain/income_tax/itr_json.ITR_FORMS;
// this is the fallback for the window where the frontend has redeployed ahead
// of the backend, in the same shape as the Schedule III caption fallback.
const ITR_FORMS_FALLBACK = ["ITR-1", "ITR-2", "ITR-3", "ITR-4", "ITR-5", "ITR-6", "ITR-7"];

// The default FORM for a new filing, from the client's own entity type —
// resolved through the SAME `GET /api/income-tax/assessee-kind` call the
// sibling tax/computation page already makes (domain/income_tax/assessee.py's
// AssesseeKind is the only entity-type -> tax-basis mapping this codebase
// holds), rather than a hardcoded "ITR-6" for every entity. A Proprietorship
// IS an individual in tax law (see that module's own docstring) and most
// often has business income here, so ITR-3 is the safer default over the
// presumptive-only ITR-4 — either way this is a STARTING point the CA can
// still change in the picker below, never a computed answer.
//
// THE SERVER NOW ANSWERS THIS (`default_itr_form` on the same assessee-kind
// response — `assessee.DEFAULT_ITR_FORM` is the authority), and this map is the
// FALLBACK for the window where the frontend has redeployed ahead of the
// backend, the Schedule III caption shape. It is pinned from the Python side
// against that table (tests/test_a_huf_aop_and_boi_have_their_own_tax_basis.py).
// A HUF starts on ITR-2 (ITR-1 is an individual's alone) and an AOP or a BOI on
// ITR-5 with the firms.
const FORM_BY_ASSESSEE_KIND: Record<string, string> = {
  individual: "ITR-3",
  huf: "ITR-2",
  aop: "ITR-5",
  boi: "ITR-5",
  firm: "ITR-5",
  llp: "ITR-5",
  domestic_company: "ITR-6",
  trust: "ITR-7",
  cooperative_society: "ITR-5",
};
// FROM THE CLOCK, NOT A LITERAL. This list ended at a year that is now in the
// past, so the current financial year could not be selected at all — broken on
// 1 April with nothing saying so. `financialYearChoicesAround` is the one
// helper (lib/dates/periods.ts); see
// scripts/a-financial-year-choice-comes-from-the-clock.test.ts.
const FY_OPTIONS = financialYearChoicesAround(null);

// The three kinds a return can be, and their sections. SERVED by
// GET /api/itr/return-kinds — this is the fallback for the window where the
// frontend has redeployed ahead of the backend, the same shape as the form
// list above. It is a LABEL table only: every window and every s. 140B figure
// comes from the server, because those are statute (IT-23, migration 381).
const RETURN_KIND_FALLBACK: { return_type: string; section: string; needs_the_earlier_receipt: boolean }[] = [
  { return_type: "original", section: "s. 139(1)", needs_the_earlier_receipt: false },
  { return_type: "revised", section: "s. 139(5)", needs_the_earlier_receipt: true },
  { return_type: "updated", section: "s. 139(8A)", needs_the_earlier_receipt: true },
];
const KIND_LABEL: Record<string, string> = {
  original: "Original", revised: "Revised", updated: "Updated (ITR-U)",
};

interface ReturnWindow {
  is_open: boolean | null;
  closes_on: string | null;
  alternative_closes_on: string | null;
  caveats: string[];
  gaps: string[];
}
/** One saved computation of the client for the year, as `GET /api/itr/snapshots` serves it. */
interface SnapshotChoice {
  id: string;
  version: number;
  /** The server's word for "a CA has checked this computation". */
  is_reviewed: boolean;
}

interface ReturnKind {
  return_type: string;
  section: string;
  needs_the_earlier_receipt: boolean;
  window?: ReturnWindow | null;
}

interface Filing {
  id: string;
  itr_form: string;
  financial_year: string;
  assessment_year: string;
  status: string;
  acknowledgement_number: string | null;
  filing_date: string | null;
  created_at: string;
  // Migration 381. Nullable in the type as well as the column: a row written
  // before the migration has no value, and `?? "original"` is what it means.
  return_type: string | null;
  original_acknowledgement_number: string | null;
  original_filing_date: string | null;
  /** The saved computation the return was built on (POST-A-073); null for a return created without one. */
  computation_snapshot_id: string | null;
}

/** IT-17. One line of the keying sheet: a computed figure, and the box on the
 *  Department's own form it goes in.
 *
 *  THREE STATES, not two. `json_path` is the box. `not_on_this_form` with its
 *  `absence_reason` means the form genuinely has no such field — a firm has no
 *  salary head, §87A is for a resident individual — and is rendered as an
 *  answer. `not_mapped` means nobody has resolved the path, which is work
 *  outstanding and is rendered as such: showing it as an absence would tell a
 *  CA to leave a box blank that the form does have. */
interface Placement {
  key: string;
  label: string;
  schedule: string;
  reference: string;
  amount_paise: number;
  amount_rupees: number;
  json_path: string | null;
  not_on_this_form: boolean;
  absence_reason: string | null;
  not_mapped: boolean;
}

interface KeyingSheet {
  form: string;
  assessment_year: string;
  placements: Placement[];
  schema_is_verified: boolean;
  notes: string[];
  gaps: string[];
  /** The House property and Capital gains schedules, a row for each house and sale (POST-B-128). */
  schedules: ScheduleOfRows[];
  snapshot_id?: string | null;
  snapshot_status?: string | null;
}

export default function ITRFilingPage() {
  // Moving a return's status, recording its acknowledgement and updating the loss records from it ask `income_tax`
  // `approve` (a Manager or a Partner); each was drawn to every member and came back refused (POST-A-455).
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayApprove = canDo("income_tax", "approve");
  // Starting a filing asks `income_tax` `compute`, a Reviewer's access does not hold (POST-A-455).
  const mayCompute = canDo("income_tax", "compute");
  // Not useParams(): apps/web is a static export and Cloudflare's 200-rewrite
  // serves the pre-rendered "_placeholder" HTML for every real client URL, so
  // useParams().id was the literal string "_placeholder" — the load below bailed
  // on its own guard and the page sat on its skeleton forever. useClientNav reads
  // the real UUID out of window.location; it is also the client_id the filing
  // demo posts, so a placeholder made every preview refuse.
  const { clientId } = useClientNav();

  const [filings, setFilings] = useState<Filing[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no ITR filings yet" — a masked
  // failure previously rendered identically to a genuinely empty list.
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [selectedFiling, setSelectedFiling] = useState<Filing | null>(null);
  // IT-17 — the keying sheet, fetched per filing off its PINNED snapshot.
  const [sheet, setSheet] = useState<KeyingSheet | null>(null);
  const [sheetError, setSheetError] = useState<string | null>(null);
  const [sheetLoading, setSheetLoading] = useState(false);
  // POST-A-070 — Part A of ITR-3/5/6 laid out from the books, fetched on demand like the keying sheet beside it.
  const [booksSchedules, setBooksSchedules] = useState<BooksSchedules | null>(null);
  const [booksError, setBooksError] = useState<string | null>(null);
  const [booksLoading, setBooksLoading] = useState(false);
  // Both printable sheets are built for ONE filing, and a sheet shown under another filing's header is a sheet the CA may key from.
  // `sheetFor` is the filing they belong to: choosing another (or closing) clears them, and a response that lands after the CA has
  // moved on is dropped and not shown.
  const sheetFor = useRef<string | null>(null);

  // Create form
  // `financialYearChoicesAround` sorts DESCENDING, so [0] is the CURRENTLY
  // RUNNING year — not yet over, so no ITR is due for it. [1] is the year that
  // just closed on 31 March, which is the one a CA opening this screen is
  // actually about to file for.
  const [fy, setFy] = useState(FY_OPTIONS[1] ?? FY_OPTIONS[0]);
  // DERIVED, NEVER CHOSEN. IT Act §2(9) with §3: the assessment year is the
  // financial year plus one. Two independent pickers let a filing be created
  // as FY 2025-26 / AY 2027-28 — a row describing two different years — and
  // the server now refuses the mismatch, so the screen must not offer it.
  const ay = assessmentYearFor(fy);
  const [form, setForm] = useState("ITR-6");
  // The client's own entity type, to default `form` off it below rather than
  // leaving every client — proprietorship included — on the company form.
  const entity = useClientEntityType(clientId);
  const [forms, setForms] = useState<string[]>(ITR_FORMS_FALLBACK);
  const [kind, setKind] = useState("original");
  const [kinds, setKinds] = useState<ReturnKind[]>(RETURN_KIND_FALLBACK);
  const [originalAck, setOriginalAck] = useState("");
  const [originalAckDate, setOriginalAckDate] = useState("");
  // Optional until the kind needs it, then the server refuses a blank one as "the earlier receipt is missing": text that is not a date
  // read as blank, so the refusal named a box that held a date. The date's own sentence is shown instead (frontend_ux-19).
  const createDates = useDateProblems();
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  // What the CA says of the client that decides which form it may use (POST-C-073). About one year, so changing the year clears it.
  const [formFacts, setFormFacts] = useState<FormFacts>(NO_FACTS);
  useEffect(() => { setFormFacts(NO_FACTS); }, [fy, clientId]);
  // THE SAVED COMPUTATION THE RETURN IS BUILT ON (POST-A-073). A filing that pins one is the only kind whose acknowledgement can write the
  // brought-forward losses it used back to their records, and the only kind the review gate (IT-30) can ask about. "" is a return computed
  // outside the product, which is allowed and is said to write nothing.
  const [snapshots, setSnapshots] = useState<SnapshotChoice[]>([]);
  const [snapshotId, setSnapshotId] = useState("");
  // A return already recorded as filed that was made without a saved computation, or whose loss write was refused (POST-A-368): the
  // computations to choose from, the choice, and whether the update is running.
  const [pinChoices, setPinChoices] = useState<SnapshotChoice[]>([]);
  const [pinChoice, setPinChoice] = useState("");
  const [savingLosses, setSavingLosses] = useState(false);

  // Transition
  const [transitioning, setTransitioning] = useState(false);
  const [transitionError, setTransitionError] = useState<string | null>(null);

  // The generic filing walk-through (services/filing_demo/itr). Offered
  // only where the server says the demo exists — the dead-control rule.
  const [demoFlows, setDemoFlows] = useState<string[]>([]);
  const [demo, setDemo] = useState<{ id: string } | null>(null);

  // Ack form
  const [showAck, setShowAck] = useState(false);
  const [ackNumber, setAckNumber] = useState("");
  const [ackDate, setAckDate] = useState("");
  // The panel is about ONE filing and starts empty every time it opens: the number and date of the last one were still in it after Cancel, after a record and when
  // another return was picked, and "Record as Filed" then sent them for the return on screen. The key remounts the date box, which does not reset text it could not read.
  const [ackKey, setAckKey] = useState(0);
  function openAckPanel() {
    setAckNumber("");
    setAckDate("");
    setAckKey((k) => k + 1);
    setShowAck(true);
  }
  function closeAckPanel() {
    setShowAck(false);
    setAckNumber("");
    setAckDate("");
    setAckKey((k) => k + 1);
  }
  // The date the genuine filing record carries, and the one the period lock and the calendar are closed by: unreadable text holds the
  // button and says why, instead of a button that stays dead over a box with a date in it (frontend_ux-19).
  const ackDates = useDateProblems();
  const [savingAck, setSavingAck] = useState(false);
  // The server's sentence when recording the acknowledgement did NOT also close the compliance calendar's ITR
  // obligation. Kept on the page and not on the panel, because the panel closes when the return is recorded.
  const [calendarNote, setCalendarNote] = useState<string | null>(null);
  // The server's sentence about the brought-forward loss records: that they now show what the filed return used, or that they
  // could not be updated and the use is to be recorded by hand (POST-A-073). Kept on the page for the same reason.
  const [lossNote, setLossNote] = useState<string | null>(null);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  // `sheetLoading` is in here although the keying sheet only READS: a
  // transition in flight is about to change the filing's status, and the
  // sheet reports it. One flag over all four, which is what
  // scripts/concurrent-actions.test.ts asserts rather than a list of
  // which pairs may overlap.
  const actionInFlight = creating || savingAck || transitioning || sheetLoading || booksLoading || savingLosses;
  function chooseFiling(f: Filing | null) {
    if ((f?.id ?? null) !== sheetFor.current) {
      sheetFor.current = f?.id ?? null;
      setSheet(null);
      setSheetError(null);
      setBooksSchedules(null);
      setBooksError(null);
      // The acknowledgement panel belongs to the return it was opened on.
      closeAckPanel();
    }
    setSelectedFiling(f);
  }


  const load = useCallback(async () => {
    // Clearing loading matters: this returns while the id is still unresolved,
    // and leaving loading true stranded the skeleton with nothing to resolve it.
    if (!clientId || clientId === "_placeholder") { setLoading(false); return; }
    setLoading(true);
    // Plain read — routed directly to Supabase (RLS: firm_isolation) instead
    // of through the FastAPI backend, which cold-starts. Mirrors the exact
    // table/columns/filter/ordering of list_itr_filings in
    // apps/api/domain/income_tax/itr_workflow.py. Create/transition/acknowledge
    // remain backend-routed (workflow state-machine logic).
    const supabase = getSupabaseClient();
    try {
      const { data, error } = await supabase
        .from("itr_filings")
        .select("id, itr_form, financial_year, assessment_year, status, acknowledgement_number, filing_date, created_at, return_type, original_acknowledgement_number, original_filing_date, computation_snapshot_id")
        .eq("client_id", clientId)
        .order("created_at", { ascending: false });
      if (error) throw new Error(error.message || "Couldn't load ITR filings.");
      setFilings((data as Filing[]) ?? []);
      setLoadError(null);
    } catch (e) {
      setFilings([]);
      setLoadError(failureSentence(e, "Couldn't load ITR filings.", "read"));
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    let cancelled = false;
    fetchFilingDemoCapabilities().then((c) => {
      if (!cancelled) setDemoFlows(c.enabled ? c.flows : []);
    });
    return () => { cancelled = true; };
  }, []);
  // Default `form` from the client's own entity type, once — a Partner or
  // Manager who has already picked a different form in the picker below must
  // never have their choice overwritten by this resolving late.
  const formDefaultApplied = useRef(false);
  useEffect(() => {
    if (formDefaultApplied.current || !entity.entityType) return;
    let cancelled = false;
    apiFetch(`/api/income-tax/assessee-kind?entity_type=${encodeURIComponent(entity.entityType)}`)
      .then((r) => {
        if (cancelled || !r?.success) return;
        const served = r.data?.default_itr_form;
        const mapped = (typeof served === "string" && served)
          ? served
          : FORM_BY_ASSESSEE_KIND[r.data?.kind as string];
        if (mapped) {
          setForm(mapped);
          formDefaultApplied.current = true;
        }
      })
      .catch(() => {
        // The "ITR-6" state default stands — see FORM_BY_ASSESSEE_KIND's own
        // comment for why a wrong-but-changeable default beats none at all.
      });
    return () => { cancelled = true; };
  }, [entity.entityType]);
  useEffect(() => {
    let cancelled = false;
    apiFetch("/api/itr/forms").then((r) => {
      const served = (r?.data?.forms ?? []) as { form?: string }[];
      const names = served.map((f) => f.form).filter(Boolean) as string[];
      if (!cancelled && names.length) setForms(names);
    }).catch(() => {
      // The fallback above stands. A picker that empties itself because one
      // request failed is worse than one showing the seven it already knows.
    });
    return () => { cancelled = true; };
  }, []);

  // The windows are STATUTE and are served, never derived here — the same rule
  // the form list follows. Re-fetched when the assessment year changes,
  // because s. 139(5)'s date and s. 139(8A)'s two dates are both functions
  // of it.
  useEffect(() => {
    let cancelled = false;
    apiFetch(`/api/itr/return-kinds?assessment_year=${encodeURIComponent(ay)}`)
      .then((r) => {
        const served = (r?.data?.kinds ?? []) as ReturnKind[];
        if (!cancelled && served.length) setKinds(served);
      })
      .catch(() => {
        // The label fallback above stands, WITHOUT any window: a picker that
        // empties itself because one request failed is worse than one showing
        // the three kinds it already knows, and showing a date we could not
        // fetch would be worse than showing none.
      });
    return () => { cancelled = true; };
  }, [ay]);

  const selectedKind = kinds.find((k) => k.return_type === kind);

  // The client's saved computations for the year the form names, newest first, and the newest REVIEWED one chosen to begin with: a reviewed
  // computation can be pinned without holding the filing at the review gate, and a draft one is a choice the CA makes on purpose.
  useEffect(() => {
    if (!showCreate || !clientId || clientId === "_placeholder") return;
    let cancelled = false;
    setSnapshots([]);
    setSnapshotId("");
    apiFetch(`/api/itr/snapshots?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(fy)}`)
      .then((r) => {
        if (cancelled || !r?.success || !Array.isArray(r.data)) return;
        const served = (r.data as SnapshotChoice[]).filter((x) => x && typeof x.id === "string");
        setSnapshots(served);
        setSnapshotId(served.find((x) => x.is_reviewed)?.id ?? "");
      })
      .catch(() => {
        // Nothing offered: the return is created unpinned, and the note after the acknowledgement says what that means.
      });
    return () => { cancelled = true; };
  }, [showCreate, clientId, fy]);

  // Opening the form starts it without the last refusal: it kept "Earlier return's filing date: ..." through Cancel and showed it again over a box
  // that no longer held that text.
  // The key remounts the earlier return's date box, which does not reset text it could not read.
  const [createKey, setCreateKey] = useState(0);
  function openCreate() {
    setCreateError(null);
    setOriginalAck("");
    setOriginalAckDate("");
    setFormFacts(NO_FACTS);
    setCreateKey((k) => k + 1);
    setShowCreate(true);
  }
  function closeCreate() {
    setShowCreate(false);
    setCreateError(null);
    setOriginalAck("");
    setOriginalAckDate("");
    setCreateKey((k) => k + 1);
  }

  async function handleCreate() {
    if (createDates.first) { createDates.refuseWith(setCreateError); return; }
    // Whether a kind needs the earlier return's receipt is the server's word (`needs_the_earlier_receipt`). Left empty, the receipt's number and
    // date went as null and the server's refusal ended "...or name the original filing prepared here": a way out this form does not have.
    if (selectedKind?.needs_the_earlier_receipt) {
      if (!originalAck.trim()) { setCreateError("Earlier return's acknowledgement number: enter the number on the earlier return's receipt."); return; }
      if (!originalAckDate) { setCreateError("Earlier return's filing date: enter the date on the earlier return's receipt."); return; }
    }
    setCreating(true);
    setCreateError(null);
    try {
      const res = await apiFetch("/api/itr/filings", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId,
          financial_year: fy,
          assessment_year: ay,
          itr_form: form,
          return_type: kind,
          computation_snapshot_id: snapshotId || null,
          form_facts: formFacts.yes,
          form_facts_checked: formFacts.restChecked,
          // Sent only where the kind needs them. The server refuses a revised
          // or updated return without the earlier receipt — the form carries
          // it — so an empty string here would produce a refusal that reads
          // like a bug rather than a missing field. And a box the person can no
          // longer see (the kind was changed back to an original return) sends
          // nothing: its text was still in the state and the server judged it.
          original_acknowledgement_number: selectedKind?.needs_the_earlier_receipt ? (originalAck.trim() || null) : null,
          original_filing_date: selectedKind?.needs_the_earlier_receipt ? (originalAckDate || null) : null,
        }),
      });
      if (!res.success) throw new Error(res.error ?? "Failed");
      // What the server says of a return it created all the same: a form some question of which is open, a second updated return.
      const said = res.data?.statutory_warnings;
      if (Array.isArray(said) && said.length) toast({ title: "Return created", description: said.join(" ") });
      closeCreate();
      await load();
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Failed");
    } finally {
      setCreating(false);
    }
  }

  async function handleTransition(filing: Filing, newStatus: string) {
    setTransitioning(true);
    setTransitionError(null);
    try {
      const res = await apiFetch(`/api/itr/filings/${filing.id}/transition`, {
        method: "POST",
        body: JSON.stringify({ new_status: newStatus }),
      });
      if (!res.success) throw new Error(res.error ?? "Failed");
      chooseFiling(res.data);
      await load();
    } catch (err) {
      setTransitionError(err instanceof Error ? err.message : "Invalid transition");
    } finally {
      setTransitioning(false);
    }
  }

  // The client's saved computations for the year of the selected return, when it is filed and was made without one. Newest first, as served.
  useEffect(() => {
    setPinChoices([]);
    setPinChoice("");
    const f = selectedFiling;
    if (!f || f.status !== "filed" || f.computation_snapshot_id || !clientId || clientId === "_placeholder") return;
    let cancelled = false;
    apiFetch(`/api/itr/snapshots?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(f.financial_year)}`)
      .then((r) => {
        if (cancelled || !r?.success || !Array.isArray(r.data)) return;
        const served = (r.data as SnapshotChoice[]).filter((x) => x && typeof x.id === "string");
        setPinChoices(served);
        setPinChoice(served.find((x) => x.is_reviewed)?.id ?? "");
      })
      .catch(() => { /* nothing offered: the return stays as it is, and the panel says what is missing */ });
    return () => { cancelled = true; };
  }, [selectedFiling, clientId]);

  // POST-A-368. Record, on each brought-forward loss, how much of it a return already recorded as filed used. Idempotent on the server, so a
  // second press changes nothing; the panel is still held while one is running.
  async function updateLossRecords(filing: Filing, pinFirst: string | null) {
    setSavingLosses(true);
    setLossNote(null);
    try {
      if (pinFirst) {
        const pinned = await apiFetch(`/api/itr/filings/${filing.id}/computation`, {
          method: "POST", body: JSON.stringify({ computation_snapshot_id: pinFirst }),
        });
        if (!pinned.success) throw new Error(pinned.error ?? "Could not choose that computation");
      }
      const res = await apiFetch(`/api/itr/filings/${filing.id}/loss-records`, { method: "POST" });
      if (!res.success) throw new Error(res.error ?? "Could not update the loss records");
      setLossNote(lossRecordAnswer(res.data) ?? "The loss records were not changed.");
      await load();
      if (pinFirst) chooseFiling(null);
    } catch (err) {
      toast({ title: err instanceof Error ? err.message : "Failed", variant: "destructive" });
    } finally {
      setSavingLosses(false);
    }
  }

  async function handleRecordAck(filing: Filing) {
    if (ackDates.first) { toast({ title: ackDates.first, variant: "destructive" }); return; }
    setSavingAck(true);
    setCalendarNote(null);
    setLossNote(null);
    try {
      const res = await apiFetch(`/api/itr/filings/${filing.id}/acknowledge`, {
        method: "POST",
        body: JSON.stringify({ acknowledgement_number: ackNumber, filing_date: ackDate }),
      });
      if (!res.success) throw new Error(res.error ?? "Failed");
      setCalendarNote(obligationNote(res.data));
      setLossNote(lossRecordNote(res.data));
      closeAckPanel();
      chooseFiling(null);
      await load();
    } catch (err) {
      toast({ title: err instanceof Error ? err.message : "Failed", variant: "destructive" });
    } finally {
      setSavingAck(false);
    }
  }

  // IT-17. Fetched on demand rather than with the filing list: it is a read
  // per filing and most visits to this screen never open it.
  async function loadKeyingSheet(filing: Filing) {
    setSheetLoading(true);
    setSheetError(null);
    setSheet(null);
    // One printable sheet at a time: both are marked as the region Print carries, so two open at once would print both.
    setBooksSchedules(null);
    setBooksError(null);
    try {
      const res = await apiFetch(`/api/itr/filings/${filing.id}/keying-sheet`);
      if (sheetFor.current !== filing.id) return;
      // The router answers a filing with no pinned snapshot as HTTP 200 with
      // success:false and the sentence saying what to do, so an unchecked call
      // would render an empty sheet — which reads as "nothing to key".
      if (!res.success) { setSheetError(res.error ?? "Could not build the sheet"); return; }
      setSheet(objectWithLists<KeyingSheet>(res.data, "gaps", "notes", "schedules"));
    } catch (err) {
      setSheetError(err instanceof Error ? err.message : "Could not build the sheet");
    } finally {
      setSheetLoading(false);
    }
  }

  // POST-A-070. The books laid out as Part A of the return. The router answers a form with no balance sheet, and books that do not
  // balance, as HTTP 200 with success:false and the sentence saying why, so the call is checked: an unchecked one would render an
  // empty layout, which reads as "nothing to key".
  // `keep`: the layout on the page stays while it is read again, after a head of the return was saved on it (POST-A-343).
  async function loadBooksSchedules(filing: Filing, keep = false) {
    setBooksLoading(true);
    setBooksError(null);
    if (!keep) setBooksSchedules(null);
    setSheet(null);
    setSheetError(null);
    try {
      const res = await apiFetch(`/api/itr/filings/${filing.id}/books-schedules`);
      if (sheetFor.current !== filing.id) return;
      if (!res.success) { setBooksError(res.error ?? "Could not lay out the books"); return; }
      setBooksSchedules(objectWithLists<BooksSchedules>(res.data, "gaps"));
    } catch (err) {
      setBooksError(err instanceof Error ? err.message : "Could not lay out the books");
    } finally {
      setBooksLoading(false);
    }
  }

  // The step after Ready for Filing is Filed, and that is reached by recording the acknowledgement (the server refuses a
  // transition to it), so no "Move to" button is offered for it.
  const nextStatus = (current: string) => {
    const idx = STATUS_ORDER.indexOf(current);
    const next = idx >= 0 && idx < STATUS_ORDER.length - 1 ? STATUS_ORDER[idx + 1] : null;
    return next === "filed" ? null : next;
  };

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-4">
      {demo && (
        <FilingDemoWizard
          flow="itr"
          clientId={clientId}
          refData={{ filing_id: demo.id }}
          onClose={() => setDemo(null)}
        />
      )}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink">ITR Preparation</h2>
          <p className="text-xs text-ps-hint mt-0.5">IT Act §139 — Return of Income</p>
        </div>
        {mayCompute && (
          <button
            onClick={openCreate}
            className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover"
          >
            <Plus size={12} /> New Filing
          </button>
        )}
      </div>

      {calendarNote && (
        <Callout tone="note" title="Recorded as filed. The compliance calendar was not marked filed.">
          <span>{calendarNote}</span>{" "}
          <button onClick={() => setCalendarNote(null)} className="underline">Dismiss</button>
        </Callout>
      )}

      {lossNote && (
        <Callout tone="note" title="Recorded as filed. The brought-forward loss records:">
          <span>{lossNote}</span>{" "}
          <button onClick={() => setLossNote(null)} className="underline">Dismiss</button>
        </Callout>
      )}

      {/* CA Review Banner */}
      <div className="flex items-center gap-2 bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-2.5">
        <AlertTriangle size={13} className="text-state-problem flex-shrink-0" />
        <p className="text-xs font-medium text-state-problem">
          CA REVIEW REQUIRED — Partner review mandatory before Ready for Filing. DO NOT AUTO-SUBMIT.
        </p>
      </div>

      {/* Workflow Status Legend */}
      <div className="flex items-center gap-1 overflow-x-auto pb-1">
        {STATUS_ORDER.map((s, i) => (
          <div key={s} className="flex items-center gap-1 flex-shrink-0">
            <span className={`text-3xs px-2 py-0.5 rounded-full font-medium ${STATUS_COLOR[s]}`}>
              {STATUS_LABEL[s]}
            </span>
            {i < STATUS_ORDER.length - 1 && <ChevronRight size={10} className="text-ps-disabled" />}
          </div>
        ))}
      </div>

      {/* Create Form */}
      {showCreate && (
        <div className="bg-white border border-ps-border rounded-xl p-5 space-y-3 shadow-sm">
          <p className="text-xs font-semibold text-ps-body">New ITR Filing</p>
          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            <div>
              <label className="text-3xs text-ps-label mb-1 block">Form</label>
              <select aria-label="Form" value={form} onChange={e => setForm(e.target.value)}
                className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg">
                {forms.map(f => <option key={f}>{f}</option>)}
              </select>
            </div>
            <div>
              <label className="text-3xs text-ps-label mb-1 block">Financial Year</label>
              <YearPicker value={fy} onChange={setFy} size="sm" />
            </div>
            <div>
              <label className="text-3xs text-ps-label mb-1 block">{RETURN_YEAR_LABEL}</label>
              {/* Read-only: it follows the financial year beside it (§2(9)). */}
              <YearPicker kind="ay" value={ay} onChange={() => {}} disabled size="sm" />
              <p className="text-3xs text-ps-hint mt-1">Follows the financial year — IT Act §2(9)</p>
            </div>
          </div>
          <div>
            <label className="text-3xs text-ps-label mb-1 block">Kind of return</label>
            <select aria-label="Kind of return" value={kind} onChange={e => setKind(e.target.value)}
              className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg">
              {kinds.map(k => (
                <option key={k.return_type} value={k.return_type}>
                  {KIND_LABEL[k.return_type] ?? k.return_type} — {k.section}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="itr-computation" className="text-3xs text-ps-label mb-1 block">Computation this return is built on</label>
            <select id="itr-computation" value={snapshotId} onChange={e => setSnapshotId(e.target.value)}
              className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg">
              <option value="">None: computed outside this product</option>
              {snapshots.map(x => (
                <option key={x.id} value={x.id}>
                  {`Version ${x.version} · ${x.is_reviewed ? "reviewed" : "not yet reviewed"}`}
                </option>
              ))}
            </select>
            <p className="text-3xs text-ps-hint mt-1">
              Only a return built on a saved computation can record, when it is filed, how much of each brought-forward loss it used. A
              computation that is not yet reviewed holds the return at the review step until it is.
            </p>
          </div>

          {clientId && clientId !== "_placeholder" && (
            <ItrFormCheck clientId={clientId} financialYear={fy} snapshotId={snapshotId} form={form}
              facts={formFacts} onFacts={setFormFacts} onForm={setForm} />
          )}

          {/* The window, exactly as the server states it — both dates where the
              two readings of s. 139(8A) disagree, and every caveat. Rendering
              one date and dropping the caveat is how a CA comes to rely on a
              figure nobody verified. */}
          {selectedKind?.window && (
            <div className={`rounded-lg border px-3 py-2 space-y-1 ${
              selectedKind.window.is_open === false
                ? "bg-state-problem-surface border-state-problem-border"
                : selectedKind.window.is_open === null
                  ? "bg-state-attention-surface border-state-attention-border"
                  : "bg-ps-bg border-ps-border"
            }`}>
              <p className="text-2xs font-medium text-ps-body">
                {selectedKind.window.is_open === false
                  ? "This window has closed"
                  : selectedKind.window.is_open === null
                    ? "Whether this window is open is not settled"
                    : "Window open"}
                {selectedKind.window.closes_on && ` · closes ${formatDate(selectedKind.window.closes_on)}`}
                {selectedKind.window.alternative_closes_on
                  && ` (the other reading: ${formatDate(selectedKind.window.alternative_closes_on)})`}
              </p>
              {[...selectedKind.window.caveats, ...selectedKind.window.gaps].map((c, i) => (
                <p key={i} className="text-3xs text-ps-label">{c}</p>
              ))}
            </div>
          )}

          {selectedKind?.needs_the_earlier_receipt && (
            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              <div>
                <label className="text-3xs text-ps-label mb-1 block">
                  Earlier return&apos;s acknowledgement number
                </label>
                <input aria-label={"Earlier return's acknowledgement number"} value={originalAck} onChange={e => setOriginalAck(e.target.value)}
                  className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg font-mono"
                  placeholder="e.g. 123456789012345" />
              </div>
              <div>
                <label htmlFor="itr-original-filing-date" className="text-3xs text-ps-label mb-1 block">
                  Earlier return&apos;s filing date
                </label>
                <DateInput key={createKey} id="itr-original-filing-date" value={originalAckDate}
                  notAfter={todayIstISO()}
                  onChange={setOriginalAckDate}
                  onStateChange={createDates.watch("original", "Earlier return's filing date", { afterMax: true })}
                  className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg" />
              </div>
              <p className="col-span-2 max-sm:col-span-1 text-3xs text-ps-hint">
                Both are fields on the form itself, not bookkeeping: a revised
                or updated return re-declares a year already declared and quotes
                the earlier return&apos;s receipt.
              </p>
            </div>
          )}
          {createError && <p className="text-xs text-state-problem">{createError}</p>}
          <div className="flex gap-2 justify-end">
            <button onClick={closeCreate} className="text-xs px-3 py-1.5 border border-ps-border rounded">Cancel</button>
            <Button variant="plain" size="none" spinner={false} onClick={handleCreate} disabled={actionInFlight}
              className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded disabled:opacity-50 flex items-center gap-1">
              {creating && <Loader2 size={10} className="animate-spin" />} Create
            </Button>
          </div>
        </div>
      )}

      {/* Filing List */}
      {loading ? (
        <TransactionListSkeleton rows={3} />
      ) : loadError ? (
        <div className="bg-white rounded-xl border border-state-problem-border text-center py-16 space-y-2">
          <p className="text-sm text-state-problem font-medium">{loadError}</p>
          <button onClick={() => load()} className="text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      ) : filings.length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            icon={<FileText size={28} />}
            title="No ITR filings yet"
            description="A filing is one return for one year, taken from draft through review. It is prepared here; you file it on the income tax portal."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["income_tax", "compute"]} icon={<Plus size={14} />} label="New Filing"
                  onClick={openCreate} />
              </EmptyStateActions>
            }
          />
        </div>
      ) : (
        <div className="space-y-2">
          {filings.map(f => (
            <button
              key={f.id}
              onClick={() => chooseFiling(f)}
              className={`w-full bg-white rounded-xl border px-4 py-3 flex items-center gap-3 hover:bg-ps-bg text-left ${
                selectedFiling?.id === f.id ? "border-brand-light bg-brand-surface/30" : "border-ps-border"
              }`}
            >
              <FileText size={16} className="text-brand flex-shrink-0" />
              <div className="flex-1 min-w-0">
                <p className="text-xs font-semibold text-ps-ink flex items-center gap-1.5">
                  {f.itr_form} — FY {f.financial_year}
                  {/* Only where it is NOT the original: a badge on every row
                      says nothing, and the original is what a row without one
                      has always been. */}
                  {(f.return_type ?? "original") !== "original" && (
                    <span className="text-3xs font-medium px-1.5 py-0.5 rounded-full bg-state-attention-surface text-state-attention">
                      {KIND_LABEL[f.return_type as string] ?? f.return_type}
                    </span>
                  )}
                </p>
                <p className="text-3xs text-ps-hint">
                  {returnYearTitle(f.assessment_year)} · {formatDate(f.created_at)}
                  {f.acknowledgement_number && ` · Ack: ${f.acknowledgement_number}`}
                  {f.original_acknowledgement_number
                    && ` · supersedes ${f.original_acknowledgement_number}`}
                </p>
              </div>
              <span className={`text-3xs font-medium px-2 py-0.5 rounded-full flex-shrink-0 ${STATUS_COLOR[f.status]}`}>
                {STATUS_LABEL[f.status]}
              </span>
            </button>
          ))}
        </div>
      )}

      {/* Filing Detail Panel */}
      {selectedFiling && (
        <div className="bg-white border border-ps-border rounded-xl p-5 space-y-4 shadow-sm">
          <div className="flex items-center justify-between">
            <p className="text-xs font-semibold text-ps-body">
              {selectedFiling.itr_form} — FY {selectedFiling.financial_year}
            </p>
            <button onClick={() => chooseFiling(null)} className="text-3xs text-ps-hint hover:text-ps-label">Close</button>
          </div>

          {/* Workflow Progress */}
          <div className="flex items-center gap-1">
            {STATUS_ORDER.map((s, i) => (
              <div key={s} className="flex items-center gap-1 flex-1">
                <div className={`h-1.5 flex-1 rounded-full ${
                  STATUS_ORDER.indexOf(selectedFiling.status) >= i ? "bg-brand" : "bg-ps-border"
                }`} />
              </div>
            ))}
          </div>
          <div className="flex justify-between">
            {STATUS_ORDER.map(s => (
              <span key={s} className="text-3xs text-ps-hint">{STATUS_LABEL[s]}</span>
            ))}
          </div>

          {selectedFiling.status === "filed" && selectedFiling.acknowledgement_number && (
            <div className="flex items-center gap-2 bg-state-ready-surface border border-state-ready-border rounded-lg p-3">
              <CheckCircle size={14} className="text-state-ready" />
              <div>
                <p className="text-xs font-medium text-state-ready">Filed Successfully</p>
                <p className="text-3xs text-state-ready">Ack: {selectedFiling.acknowledgement_number} · {formatDate(selectedFiling.filing_date)}</p>
              </div>
            </div>
          )}

          {/* POST-A-908. Filed is not finished: the client has thirty days to verify it. */}
          {selectedFiling.status === "filed" && (
            <ItrVerificationPanel key={selectedFiling.id} filingId={selectedFiling.id} filedOn={selectedFiling.filing_date}
              mayRecord={mayApprove} mayAsk={permissionsRead} />
          )}

          {/* POST-A-368. A return recorded as filed writes, on each brought-forward loss, how much of it the return used. That happens when the
              acknowledgement is recorded; this is for the return whose write was refused, or that was made without a saved computation. */}
          {selectedFiling.status === "filed" && (selectedFiling.return_type ?? "original") !== "updated" && (
            <div className="rounded-lg border border-ps-border p-3 space-y-2">
              <p className="text-2xs font-medium text-ps-body">Brought-forward losses</p>
              {selectedFiling.computation_snapshot_id ? (
                <>
                  <p className="text-3xs text-ps-hint">
                    This return is built on a saved computation. Update the loss records to show how much of each loss it used; if they
                    already show it, nothing changes.
                  </p>
                  {mayApprove && (
                    <Button variant="plain" size="none" spinner={false} onClick={() => updateLossRecords(selectedFiling, null)}
                      disabled={actionInFlight}
                      className="text-xs px-3 py-1.5 border border-ps-border rounded-lg disabled:opacity-50 flex items-center gap-1">
                      {savingLosses && <Loader2 size={10} className="animate-spin" />} Update the loss records from this return
                    </Button>
                  )}
                </>
              ) : (
                <>
                  {mayApprove && (
                    <>
                      <label htmlFor="itr-pin-computation" className="text-3xs text-ps-label block">Saved computation this return is built on</label>
                      <select id="itr-pin-computation" value={pinChoice} onChange={e => setPinChoice(e.target.value)}
                        className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg">
                        <option value="">Choose a saved computation</option>
                        {pinChoices.map(x => (
                          <option key={x.id} value={x.id}>{`Version ${x.version} · ${x.is_reviewed ? "reviewed" : "not yet reviewed"}`}</option>
                        ))}
                      </select>
                    </>
                  )}
                  <p className="text-3xs text-ps-hint">
                    This return was made without one, so nothing says which losses it used. Choosing the computation it was built on
                    (it cannot be changed afterwards) updates the loss records from it.
                  </p>
                  {mayApprove && (
                    <Button variant="plain" size="none" spinner={false} onClick={() => updateLossRecords(selectedFiling, pinChoice)}
                      disabled={actionInFlight || !pinChoice}
                      className="text-xs px-3 py-1.5 border border-ps-border rounded-lg disabled:opacity-50 flex items-center gap-1">
                      {savingLosses && <Loader2 size={10} className="animate-spin" />} Use this computation and update the loss records
                    </Button>
                  )}
                </>
              )}
              {permissionsRead && !mayApprove && (
                <p className="text-3xs text-ps-hint">Updating the loss records needs permission to approve income-tax returns, so the buttons are not shown to you.</p>
              )}
            </div>
          )}

          {transitionError && <p className="text-xs text-state-problem">{transitionError}</p>}

          <div className="flex gap-2 flex-wrap">
            {(nextStatus(selectedFiling.status) || selectedFiling.status === "ready_for_filing") && selectedFiling.status !== "filed" && permissionsRead && !mayApprove && (
              <p className="text-xs text-ps-label">
                Moving this return on and recording its acknowledgement need permission to approve income-tax returns, so those buttons are not shown to you.
              </p>
            )}
            {nextStatus(selectedFiling.status) && selectedFiling.status !== "filed" && mayApprove && (
              <Button variant="plain" size="none" spinner={false}
                onClick={() => handleTransition(selectedFiling, nextStatus(selectedFiling.status)!)}
                disabled={actionInFlight}
                className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg disabled:opacity-50 flex items-center gap-1 hover:bg-gold-hover"
              >
                {transitioning && <Loader2 size={10} className="animate-spin" />}
                Move to {STATUS_LABEL[nextStatus(selectedFiling.status)!]}
              </Button>
            )}
            {/* Only on a return that is ready to file, and only where the
                server says the walk-through exists — the dead-control rule. */}
            {selectedFiling.status === "ready_for_filing" && demoFlows.includes("itr") && (
              <button
                onClick={() => setDemo({ id: selectedFiling.id })}
                className="text-xs px-4 py-2 border border-state-attention-border rounded-lg hover:bg-state-attention-hover text-state-attention"
              >
                Walk through the portal (demo)
              </button>
            )}
            {selectedFiling.status === "ready_for_filing" && !showAck && mayApprove && (
              <button
                onClick={openAckPanel}
                className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg"
              >
                Record Acknowledgement
              </button>
            )}
            {/* IT-17. Offered at EVERY status, not only when the return is
                ready: the sheet is what a CA works from while keying the
                Department's utility, and that happens before the return is
                signed off, not after. */}
            <button
              onClick={() => loadKeyingSheet(selectedFiling)}
              disabled={actionInFlight}
              className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-hover disabled:opacity-50 flex items-center gap-1"
            >
              {sheetLoading && <Loader2 size={10} className="animate-spin" />}
              Keying sheet
            </button>
            {/* POST-A-070. Part A of the return from the books: the balance sheet, the profit and loss account and the depreciation
                schedules. Offered at every status for the reason the keying sheet is, and for every form: the server refuses a
                form that carries no balance sheet in a sentence, which is more use to a CA than a button that is not there. */}
            <button
              onClick={() => loadBooksSchedules(selectedFiling)}
              disabled={actionInFlight}
              className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-hover disabled:opacity-50 flex items-center gap-1"
            >
              {booksLoading && <Loader2 size={10} className="animate-spin" />}
              Part A from the books
            </button>
          </div>

          {/* Two reads the buttons above start (POST-A-449). Each button keeps its own spinner; the place the sheet will be drawn
              says what is being read, and that the server may be waking up, while the read is out. */}
          {sheetLoading && (
            <LoadingRegion label="Building the keying sheet" className="text-xs text-ps-hint">
              <p>Building the keying sheet…</p>
            </LoadingRegion>
          )}
          {booksLoading && (
            <LoadingRegion label="Laying out Part A from the books" className="text-xs text-ps-hint">
              <p>Reading the books for Part A…</p>
            </LoadingRegion>
          )}

          {sheetError && (
            <p className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg p-3">
              {sheetError}
            </p>
          )}

          {sheet && <KeyingSheetPanel sheet={sheet} filing={selectedFiling} />}

          {booksError && (
            <p className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg p-3">
              {booksError}
            </p>
          )}

          {booksSchedules && (
            <BooksSchedulesPanel sheet={booksSchedules} filingId={selectedFiling.id} mayChangeHeads={permissionsRead && canDo("accounting", "write")}
              onHeadsSaved={() => loadBooksSchedules(selectedFiling, true)} />
          )}

          {showAck && (
            <div className="border border-ps-border rounded-xl p-4 space-y-3">
              <p className="text-xs font-medium text-ps-body">Record Filing Acknowledgement</p>
              <p className="text-3xs text-state-attention bg-state-attention-surface p-2 rounded">
                CA REVIEW REQUIRED — Only record after manually filing on Income Tax Portal
              </p>
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <div>
                  <label className="text-3xs text-ps-label mb-1 block">Acknowledgement Number</label>
                  <input aria-label="Acknowledgement Number" value={ackNumber} onChange={e => setAckNumber(e.target.value)}
                    className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg" />
                </div>
                <div>
                  <label htmlFor="itr-ack-filing-date" className="text-3xs text-ps-label mb-1 block">Filing Date</label>
                  <DateInput key={ackKey} id="itr-ack-filing-date" value={ackDate} notAfter={todayIstISO()} onChange={setAckDate}
                    onStateChange={ackDates.watch("filing", "Filing date", { afterMax: true })}
                    className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg" />
                </div>
              </div>
              <div className="flex gap-2">
                <button onClick={closeAckPanel} className="text-xs px-3 py-1.5 border border-ps-border rounded">Cancel</button>
                <Button variant="plain" size="none" spinner={false}
                  onClick={() => handleRecordAck(selectedFiling)}
                  disabled={actionInFlight || !ackNumber || !ackDate}
                  className="text-xs px-3 py-1.5 bg-state-ready hover:bg-state-ready/90 text-white rounded disabled:opacity-50 flex items-center gap-1"
                >
                  {savingAck && <Loader2 size={10} className="animate-spin" />}
                  Record as Filed
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** IT-17 — the keying sheet: every computed figure and the box it goes in.
 *
 *  WHAT IT REPLACED. `itr_field_placements` has said where each figure belongs
 *  since IT-17's first half, checked against the Department's own committed
 *  schemas — and no screen reached it, so transcription into the offline
 *  utility was done from memory. It is a READ: it computes nothing, saves
 *  nothing and produces no file (`generate_itr_json` refuses for two named
 *  reasons and is deliberately not reachable from any screen).
 *
 *  IT PRINTS. A CA keys with the utility open on one screen, so the sheet is
 *  built to come out of a printer: `print:` classes strip the chrome and the
 *  browser's own dialog is the control, which is one fewer thing to maintain
 *  than a PDF route for a page that is a table. (It claimed that for a while
 *  before it was true: Print printed the whole filing screen, with the
 *  filing's own forms above and below the table. The root is marked
 *  `data-print-scope` now, which makes the page print this and nothing else
 *  but the client's name — PRE-A-016.)
 */
function KeyingSheetPanel({ sheet, filing }: { sheet: KeyingSheet; filing: Filing }) {
  const rupees = (n: number) => n.toLocaleString("en-IN");
  // Grouped by the form's own schedule, in the order the placements arrive —
  // which `build_itr_payload` sets to the order of the FORM: heads, then
  // Schedule VI-A, then Part B-TTI. A CA works down the form, not down this
  // module's history.
  const groups: { schedule: string; rows: Placement[] }[] = [];
  for (const p of sheet.placements) {
    const last = groups[groups.length - 1];
    if (last && last.schedule === p.schedule) last.rows.push(p);
    else groups.push({ schedule: p.schedule, rows: [p] });
  }

  return (
    // `data-print-scope`: Print prints THIS and the client's name, not the whole
    // filing screen around it (the rule is in globals.css, PRE-A-016).
    <div data-print-scope className="border border-ps-border rounded-xl overflow-hidden">
      <div className="px-4 py-3 border-b border-ps-border flex items-center justify-between gap-3">
        <div>
          <p className="text-xs font-semibold text-ps-ink">
            Keying sheet — {sheet.form}, {returnYearText(sheet.assessment_year)}
          </p>
          <p className="text-3xs text-ps-label mt-0.5">
            FY {filing.financial_year} · every figure and the field it goes in.
            {sheet.snapshot_status === "reviewed"
              ? " Computed from the reviewed snapshot."
              : " ⚠ The pinned computation has not been reviewed."}
          </p>
        </div>
        <button
          onClick={() => window.print()}
          className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-hover print:hidden flex-shrink-0"
        >
          Print
        </button>
      </div>

      {/* THE PRODUCT DOES NOT FILE. Said on the sheet itself rather than only
          on the screen around it, because the sheet is what gets printed and
          carried to the desk where the utility is open. */}
      <p className="px-4 py-2 text-3xs text-state-attention bg-state-attention-surface border-b border-state-attention-border">
        Key these into the Income Tax Department&apos;s own offline utility. This
        software prepares; it does not file, and nothing here has been submitted.
        {!sheet.schema_is_verified
          && " The field paths for this form and year are NOT verified against a"
             + " committed schema — check each one in the utility."}
      </p>

      <div className="overflow-x-auto">
        <table className="w-full text-2xs">
          <thead>
            <tr className="border-b border-ps-border bg-ps-bg">
              <th className="px-3 py-2 text-left font-semibold text-ps-label uppercase text-3xs">Figure</th>
              <th className="px-3 py-2 text-right font-semibold text-ps-label uppercase text-3xs">₹</th>
              <th className="px-3 py-2 text-left font-semibold text-ps-label uppercase text-3xs">Field</th>
            </tr>
          </thead>
          <tbody>
            {groups.map(g => (
              <Fragment key={g.schedule}>
                <tr className="bg-ps-bg">
                  <td colSpan={3} className="px-3 py-1.5 text-3xs font-semibold text-ps-label uppercase"><div>
                    {g.schedule}
                  </div></td>
                </tr>
                {g.rows.map(p => (
                  <tr key={p.key} className="border-b border-ps-border align-top">
                    <td className="px-3 py-2">
                      <p className="text-ps-ink">{p.label}</p>
                      <p className="text-3xs text-ps-hint">{p.reference}</p>
                    </td>
                    {/* Whole rupees — the schemas take integers, and the
                        rounding happens once, at the server's payload
                        boundary. Nothing here converts anything. */}
                    <td className="px-3 py-2 text-right tabular-nums text-ps-ink whitespace-nowrap">
                      {rupees(p.amount_rupees)}
                    </td>
                    <td className="px-3 py-2">
                      {/* Each state named, never one left as the `else`: a
                          reader of this file has to be able to see which of
                          the three a branch renders. */}
                      {p.json_path ? (
                        <code className="text-3xs text-ps-body break-all">{p.json_path}</code>
                      ) : p.not_on_this_form ? (
                        <p className="text-3xs text-ps-hint">{p.absence_reason}</p>
                      ) : p.not_mapped ? (
                        <p className="text-3xs text-state-attention">
                          No field is mapped for this figure yet — find it in the
                          utility and key it by hand.
                        </p>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>

      <ScheduleRows schedules={sheet.schedules} />

      {/* The gaps and the notes, on the sheet rather than beside it, for the
          same reason the not-filed line is: this is the page that gets
          printed. */}
      {(sheet.gaps.length > 0 || sheet.notes.length > 0) && (
        <div className="px-4 py-3 border-t border-ps-border space-y-1.5">
          {sheet.gaps.map((g, i) => (
            <p key={`g${i}`} className="text-3xs text-state-attention">⚠ {g}</p>
          ))}
          {sheet.notes.map((n, i) => (
            <p key={`n${i}`} className="text-3xs text-ps-hint">{n}</p>
          ))}
        </div>
      )}
    </div>
  );
}

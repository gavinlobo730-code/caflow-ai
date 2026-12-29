"use client";

/**
 * ReturnsDesk — one return for every client: where each stands, what comes next, and the steps (POST-B-328).
 *
 * PREPARING IS THE ONLY STEP DONE FOR SEVERAL, one client after another with a way to stop, because a prepared return is a draft nobody has relied on. Approving one and recording
 * one as filed each take a press of their own (`ApproveReturns`, `RecordFiled`), and nothing is filed with anybody from here. CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
 *
 * Where a return stands and which steps are open are the server's words on the row; what a person may do is their own access, asked of the same permissions the doors ask.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { clientPageOf, prepareOne, readDesk, type DeskKind, type DeskPage, type DeskPeriod, type DeskRow, type DeskState } from "@/lib/api/returnsDesk";
import { ApproveReturns } from "@/components/deadlines/ApproveReturns";
import { RecordFiled } from "@/components/deadlines/RecordFiled";
import { PastedList } from "@/components/deadlines/PastedList";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { useShownSelection } from "@/lib/table/useList";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/states";
import { SectionPlaceholder } from "@/components/ui/page-frame";

const PAGE = 200;
const MODULE = { gstr1: "gst", gstr3b: "gst", tds: "tds", mca: "mca" } as const;
const INK: Record<DeskState, string> = {
  not_prepared: "text-ps-label", draft: "text-state-attention", ready: "text-ps-ink", approved: "text-ps-ink", filed: "text-state-ready", not_owed: "text-ps-hint" };

interface Run { nth: number; of: number; name: string }
interface Outcome { prepared: number; refused: number; left: number }

export function ReturnsDesk({ kind, at, onBusy }: {
  kind: DeskKind;
  at: DeskPeriod;
  /** Several returns are being prepared: the choice of month stands still meanwhile. */
  onBusy: (busy: boolean) => void;
}) {
  const { can } = usePermissions();
  const mayPrepare = kind !== "mca" && can(MODULE[kind], "compute");
  const mayDecide = can(MODULE[kind], "approve");
  const [page, setPage] = useState<DeskPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [state, setState] = useState<DeskState | null>(null);
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [run, setRun] = useState<Run | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  // What this sitting's builds said, by row: a refusal is not kept with a return, and neither is what a build left out of the file.
  const [said, setSaid] = useState<Record<string, string[]>>({});
  const [refused, setRefused] = useState<Record<string, string>>({});
  const [approving, setApproving] = useState<DeskRow[] | null>(null);
  const [recording, setRecording] = useState<DeskRow | null>(null);
  const [pasting, setPasting] = useState(false);
  const [notes, setNotes] = useState<string[]>([]);
  const stopped = useRef(false);

  useEffect(() => {
    if (typed.trim() === search) return;
    const wait = setTimeout(() => { setSearch(typed.trim()); setOffset(0); }, 300);
    return () => clearTimeout(wait);
  }, [typed, search]);
  // Leaving the page stops the run after the client in hand.
  useEffect(() => { stopped.current = false; return () => { stopped.current = true; }; }, []);

  const asked = useRef(0);
  const load = useCallback(async () => {
    const mine = ++asked.current;  // an answer that comes after a later question is not the answer to it
    try {
      const res = await readDesk(kind, at, { state: state ?? undefined, search: search || undefined, limit: PAGE, offset });
      if (mine !== asked.current) return;
      if (!res?.success) throw new Error(res?.error ?? "The returns could not be read.");
      setPage(objectWithLists<DeskPage>(res.data, "rows", "figure_labels", "beside"));
      setError(null);
    } catch (e) {
      if (mine !== asked.current) return;
      setError(failureSentence(e, "The returns could not be read.", "read"));
    }
  }, [kind, at, state, search, offset]);
  useEffect(() => { load(); }, [load]);

  const rows = useMemo(() => page?.rows ?? [], [page]);
  useShownSelection(rows.filter((r) => r.steps.includes("prepare")).map((r) => r.key), setChosen);
  const preparable = rows.filter((r) => r.steps.includes("prepare"));
  const waiting = preparable.filter((r) => r.state === "not_prepared");

  async function prepare(list: DeskRow[]) {
    if (list.length === 0) return;
    stopped.current = false;
    onBusy(true); setOutcome(null);
    let prepared = 0, turnedDown = 0;
    for (const [i, row] of list.entries()) {
      if (stopped.current) break;
      setRun({ nth: i + 1, of: list.length, name: row.client_name ?? "a client" });
      try {
        const left = await prepareOne(kind, row);
        prepared += 1;
        setSaid((s) => ({ ...s, [row.key]: left }));
        setRefused((s) => { const n = { ...s }; delete n[row.key]; return n; });
      } catch (e) {
        turnedDown += 1;
        setRefused((s) => ({ ...s, [row.key]: failureSentence(e, "This return was not prepared.", "write") }));
      }
    }
    setRun(null); onBusy(false); setChosen(new Set());
    setOutcome({ prepared, refused: turnedDown, left: list.length - prepared - turnedDown });
    await load();
  }

  function startApproving(row: DeskRow) {
    const ready = rows.filter((r) => r.steps.includes("approve"));
    setApproving([row, ...ready.filter((r) => r.key !== row.key)]);
  }

  function recorded(note: string | null) {
    if (note) setNotes((n) => (n.includes(note) ? n : [...n, note]));
  }

  function choose(next: DeskState | null) { setState(next); setOffset(0); }

  if (error && !page) return <Callout tone="problem">{error}</Callout>;
  if (!page) return <SectionPlaceholder label="Reading every client's return" shape="dashboard" rows={6} cols={6} />;

  const span = 5 + page.figure_labels.length + (mayPrepare ? 1 : 0);
  return (
    <div className="space-y-3">
      {error && <Callout tone="problem">{error}</Callout>}
      <div className="flex flex-wrap gap-2" role="group" aria-label="Where the returns stand">
        <Chip on={state === null} onClick={() => choose(null)}>All ({page.total})</Chip>
        {(Object.keys(page.counts) as DeskState[]).filter((k) => page.counts[k] > 0 || k === state).map((k) => (
          <Chip key={k} on={state === k} onClick={() => choose(k)}>{page.state_labels[k]} ({page.counts[k]})</Chip>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2 print:hidden">
        <input value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="Search the returns by client or number" placeholder="Search by client or number"
          className="w-56 max-w-full rounded-lg border border-ps-border bg-white px-3 py-1.5 text-sm" />
        {mayPrepare && !run && (
          <>
            <Button type="button" size="sm" disabled={chosen.size === 0} onClick={() => prepare(preparable.filter((r) => chosen.has(r.key)))}>
              {chosen.size === 0 ? "Prepare chosen" : `Prepare chosen (${chosen.size})`}
            </Button>
            {waiting.length > 0 && chosen.size === 0 && (
              <Button type="button" size="sm" variant="link" onClick={() => setChosen(new Set(waiting.map((r) => r.key)))}>
                Choose all not prepared ({waiting.length})
              </Button>
            )}
          </>
        )}
        {run && (
          <div className="flex items-center gap-3 rounded-lg border border-ps-border bg-white px-3 py-1.5 text-xs">
            <span role="status">Preparing {run.nth} of {run.of}: {run.name}</span>
            <button type="button" className="text-link hover:underline" onClick={() => { stopped.current = true; }}>Stop after this one</button>
          </div>
        )}
        {mayDecide && <Button type="button" size="sm" variant="outline" className="ml-auto" disabled={run !== null} onClick={() => setPasting(true)}>Paste reference numbers</Button>}
      </div>

      {outcome && (
        <Callout tone={outcome.refused ? "attention" : "note"}>
          {outcome.prepared} {outcome.prepared === 1 ? "return was" : "returns were"} prepared as drafts from the books.
          {outcome.refused > 0 && ` ${outcome.refused} could not be prepared: the reason is on each row.`}
          {outcome.left > 0 && ` ${outcome.left} ${outcome.left === 1 ? "was" : "were"} not reached.`}
        </Callout>
      )}
      {notes.map((n) => <Callout key={n} tone="attention">{n}</Callout>)}

      {rows.length === 0 ? (
        <EmptyState title={search ? `Nothing here matches “${search}”` : state ? "No return stands here" : "No return to show"}
          description={page.beside.length > 0 && !search && !state ? page.beside.join(" ") : "Choose another month or clear the search."} />
      ) : (
        <Card>
          <CardContent className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-ps-border bg-ps-bg text-xs text-ps-label">
                    {mayPrepare && (
                      <th className="w-8 px-3 py-2">
                        <input type="checkbox" aria-label="Choose every return shown that can be prepared" className="h-3.5 w-3.5" disabled={preparable.length === 0 || run !== null}
                          checked={preparable.length > 0 && chosen.size === preparable.length} onChange={(e) => setChosen(new Set(e.target.checked ? preparable.map((r) => r.key) : []))} />
                      </th>
                    )}
                    <th className="px-3 py-2 text-left font-semibold">Client</th>
                    <th className="px-3 py-2 text-left font-semibold">Where it stands</th>
                    {page.figure_labels.map((l) => <th key={l} className="px-3 py-2 text-right font-semibold">{l}</th>)}
                    <th className="px-3 py-2 text-left font-semibold">Due</th>
                    <th className="px-3 py-2 text-left font-semibold">Filed</th>
                    <th className="px-3 py-2"><span className="sr-only">Next step</span></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ps-border">
                  {rows.map((r) => (
                    <DeskLine key={r.key} kind={kind} row={r} left={said[r.key]} refused={refused[r.key]} span={span} mayPrepare={mayPrepare} mayDecide={mayDecide} busy={run !== null}
                      chosen={chosen.has(r.key)} onChoose={(on) => setChosen((s) => { const n = new Set(s); if (on) n.add(r.key); else n.delete(r.key); return n; })}
                      onPrepare={() => prepare([r])} onApprove={() => startApproving(r)} onRecord={() => setRecording(r)} />
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}
      {page.matching > PAGE && (
        <div className="flex items-center gap-3 text-xs text-ps-label">
          <span>Showing {page.offset + 1} to {Math.min(page.offset + rows.length, page.matching)} of {page.matching}</span>
          <button type="button" disabled={offset === 0 || run !== null} onClick={() => setOffset(Math.max(0, offset - PAGE))} className="underline disabled:opacity-40">Previous</button>
          <button type="button" disabled={offset + PAGE >= page.matching || run !== null} onClick={() => setOffset(offset + PAGE)} className="underline disabled:opacity-40">Next</button>
        </div>
      )}
      {rows.length > 0 && page.beside.map((b) => <p key={b} className="text-xs text-ps-label">{b}</p>)}

      {approving && <ApproveReturns kind={kind} queue={approving} figureLabels={page.figure_labels} onClose={() => { setApproving(null); load(); }} />}
      {recording && <RecordFiled kind={kind} row={recording} onRecorded={(note) => { recorded(note); setRecording(null); load(); }} onClose={() => { setRecording(null); load(); }} />}
      {pasting && <PastedList kind={kind} at={at} periodLabel={page.period_label} onRecorded={recorded} onClose={() => { setPasting(false); load(); }} />}
    </div>
  );
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => unknown; children: React.ReactNode }) {
  return (
    <Button type="button" variant="plain" size="none" aria-pressed={on} onClick={onClick}
      className={`rounded-full border px-3 py-1.5 text-xs ${on ? "border-brand bg-brand text-white" : "border-ps-border bg-white"}`}>
      {children}
    </Button>
  );
}

function DeskLine({ kind, row, left, refused, span, mayPrepare, mayDecide, busy, chosen, onChoose, onPrepare, onApprove, onRecord }: {
  kind: DeskKind; row: DeskRow; left?: string[]; refused?: string; span: number; mayPrepare: boolean; mayDecide: boolean; busy: boolean; chosen: boolean;
  onChoose: (on: boolean) => void; onPrepare: () => void; onApprove: () => void; onRecord: () => void;
}) {
  const [open, setOpen] = useState(false);
  // What this sitting's build left out of the file, or that the last one left something out, and then the findings kept with the return.
  const points = Array.from(new Set([...(left?.length ? left : row.left_out ? [row.left_out] : []), ...row.notes]));
  const canPrepare = row.steps.includes("prepare");
  const who = row.client_name ?? "this client";
  return (
    <>
      <tr className="align-top hover:bg-ps-bg">
        {mayPrepare && (
          <td className="px-3 py-2.5">
            {canPrepare && <input type="checkbox" aria-label={`Choose the return of ${who}`} className="h-3.5 w-3.5" checked={chosen} disabled={busy} onChange={(e) => onChoose(e.target.checked)} />}
          </td>
        )}
        <td className="px-3 py-2.5">
          <Link href={clientPageOf(kind, row)} className="font-medium text-ps-ink hover:underline">{row.client_name ?? "A client"}</Link>
          <p className="text-2xs text-ps-label">{[kind === "gstr1" || kind === "gstr3b" ? null : row.form_label, row.gstin ?? row.company_name ?? row.identifiers[0], row.period !== undefined && row.period_label.includes("quarter") ? row.period_label : null].filter(Boolean).join(" · ")}</p>
        </td>
        <td className="px-3 py-2.5 text-xs">
          <span className={`font-medium ${INK[row.state]}`}>{row.state_label}</span>
          {row.only_on_the_calendar && <span className="block text-2xs text-ps-label">Recorded on the calendar only</span>}
          {points.length > 0 && row.state !== "filed" && (
            <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="block text-link hover:underline">
              {points.length === 1 ? "1 point" : `${points.length} points`}
            </button>
          )}
        </td>
        {row.figures.map((f, i) => <td key={i} className="px-3 py-2.5 text-right text-xs tabular-nums">{f == null ? "—" : formatPaise(f)}</td>)}
        <td className="px-3 py-2.5 text-xs">
          <span className={row.overdue ? "font-medium text-state-problem" : undefined}>{formatDate(row.due_date)}</span>
          {row.overdue && <span className="block text-2xs text-state-problem">Overdue</span>}
          {!row.on_the_calendar && row.state !== "filed" && <span className="block text-2xs text-ps-label">Not on the calendar</span>}
        </td>
        <td className="px-3 py-2.5 text-xs">
          {row.state === "filed" ? (
            <>
              {row.filed_on ? formatDate(row.filed_on) : "Day not known"}
              {row.reference && <span className="block break-all font-mono text-2xs text-ps-label">{row.reference}</span>}
            </>
          ) : "—"}
        </td>
        <td className="whitespace-nowrap px-3 py-2.5 text-right">
          {mayPrepare && canPrepare && (
            <Button type="button" size="sm" variant="link" disabled={busy} onClick={onPrepare} aria-label={`Prepare the return of ${who}`}>
              {row.state === "not_prepared" ? "Prepare" : "Prepare again"}
            </Button>
          )}
          {mayDecide && row.steps.includes("approve") && (
            <Button type="button" size="sm" variant="outline" disabled={busy} onClick={onApprove} aria-label={`Look at and approve the return of ${who}`}>Approve…</Button>
          )}
          {mayDecide && row.steps.includes("record") && (
            <Button type="button" size="sm" variant="outline" disabled={busy} onClick={onRecord} aria-label={`Record the return of ${who} as filed`}>Record as filed…</Button>
          )}
        </td>
      </tr>
      {(refused || (open && points.length > 0)) && (
        <tr>
          <td colSpan={span}>
            <div className="space-y-1 px-3 pb-3 pt-1 text-xs">
              {refused && <p role="alert" className="text-state-problem">{refused}</p>}
              {open && points.length > 0 && (
                <ul className="list-disc space-y-0.5 pl-5 text-ps-body">
                  {points.map((p) => <li key={p}>{p}</li>)}
                </ul>
              )}
              {open && points.length > 0 && <p><Link href={clientPageOf(kind, row)} className="text-link hover:underline">Open the return</Link> to put these right and approve it there.</p>}
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

"use client";

/**
 * WHO OPENED A CLIENT'S PERSONAL DATA (POST-B-008, migration 799).
 *
 * The server records every read of an employee's payroll record or slips, a bank reconciliation, a stored document, and every
 * export, before it serves it (`services/personal_data_access`). This lists them for one client at a time, newest first, read from
 * `GET /api/audit/personal-data-reads`, which asks the audit log's own permission. It says how many there are and when it stopped,
 * and an answer it could not read is said as such, never shown as "nobody opened anything".
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type PersonalDataRead, type PersonalDataReadsPage, type ClientSummary } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatDateTime } from "@/lib/dates/format";
import { LoadingRegion, Skeleton } from "@/components/ui/skeleton";
import { Select } from "@/components/ui/field";

const PAGE = 50;

const KIND_LABEL: Record<PersonalDataRead["kind"], string> = {
  payroll: "Payroll",
  bank: "Bank",
  document: "Document",
  export: "Export",
};

export function PersonalDataReads() {
  const [clients, setClients] = useState<ClientSummary[] | null>(null);
  const [clientsError, setClientsError] = useState("");
  const [clientId, setClientId] = useState("");
  const [rows, setRows] = useState<PersonalDataRead[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");
  const asked = useRef(0);

  useEffect(() => {
    let live = true;
    api.clients.list()
      .then((r) => {
        if (!live) return;
        if (!r.success) { setClientsError(r.error ?? "The list of clients could not be read."); setClients([]); return; }
        setClients(arrayOrEmpty<ClientSummary>(r.data?.clients));
      })
      .catch((e: unknown) => {
        if (!live) return;
        setClientsError(e instanceof Error ? e.message : "The list of clients could not be read.");
        setClients([]);
      });
    return () => { live = false; };
  }, []);

  const read = useCallback(async (id: string, offset: number) => {
    const ticket = ++asked.current;
    if (offset === 0) { setLoading(true); setRows([]); setTotal(null); } else { setLoadingMore(true); }
    setError("");
    try {
      const r = await api.audit.personalDataReads(id, { limit: PAGE, offset });
      if (ticket !== asked.current) return;
      const page = r.success ? objectOrNull<PersonalDataReadsPage>(r.data) : null;
      if (!page) { setError(r.error ?? "Who opened this client's records could not be read."); return; }
      const got = arrayOrEmpty<PersonalDataRead>(page.rows);
      setRows((prev) => (offset === 0 ? got : [...prev, ...got]));
      setTotal(typeof page.total === "number" ? page.total : null);
    } catch (e) {
      if (ticket !== asked.current) return;
      setError(e instanceof Error ? e.message : "Who opened this client's records could not be read.");
    } finally {
      if (ticket === asked.current) { setLoading(false); setLoadingMore(false); }
    }
  }, []);

  useEffect(() => { if (clientId) void read(clientId, 0); }, [clientId, read]);

  return (
    <section className="bg-white rounded-xl border border-ps-border shadow-sm" aria-labelledby="personal-data-reads-title">
      <div className="px-5 py-4 border-b border-ps-border space-y-1">
        <h2 id="personal-data-reads-title" className="text-sm font-semibold text-ps-ink">Who opened personal data</h2>
        <p className="text-xs text-ps-label">
          Every time someone in the firm opens an employee&apos;s payroll record or salary slips, a bank reconciliation or a stored
          document, or exports a client&apos;s data, the server records who, what and when before it shows it. Nothing is ever removed
          from this record. It does not include a client or an employee looking at their own records on their portal.
        </p>
      </div>

      <div className="px-5 py-3 border-b border-ps-border flex flex-wrap items-center gap-3">
        <label htmlFor="personal-data-reads-client" className="text-xs font-medium text-ps-label">Client</label>
        <Select
          id="personal-data-reads-client"
          value={clientId}
          onChange={(e) => setClientId(e.target.value)}
          disabled={clients === null}
          className="min-w-[16rem] pl-2 py-1.5 w-auto"
        >
          <option value="">{clients === null ? "Loading clients…" : "Choose a client"}</option>
          {(clients ?? []).map((c) => <option key={c.id} value={c.id}>{c.client_name}</option>)}
        </Select>
        {clientsError && <p className="text-xs text-state-problem" role="alert">{clientsError}</p>}
      </div>

      {!clientId ? (
        <p className="px-5 py-6 text-sm text-ps-label">Choose a client to see who opened its payroll, bank or document records.</p>
      ) : loading ? (
        <LoadingRegion label="Loading who opened this client's records" noticeClassName="px-5">
          <div className="divide-y divide-ps-border">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="px-5 py-3"><Skeleton className="h-4 w-2/3" /></div>
            ))}
          </div>
        </LoadingRegion>
      ) : error ? (
        <div className="px-5 py-4 space-y-2" role="alert">
          <p className="text-sm text-state-problem">{error}</p>
          <button type="button" onClick={() => { void read(clientId, 0); }}
                  className="text-xs border border-ps-border text-ps-label px-3 py-1.5 rounded-md hover:bg-ps-bg">
            Try again
          </button>
        </div>
      ) : rows.length === 0 ? (
        <p className="px-5 py-6 text-sm text-ps-label">
          Nobody has opened this client&apos;s payroll, bank or document records, or exported its data, since this record began.
        </p>
      ) : (
        <div>
          <div className="ps-table-scroll">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-ps-label border-b border-ps-border bg-ps-bg">
                  <th scope="col" className="px-5 py-2 font-medium">When</th>
                  <th scope="col" className="px-5 py-2 font-medium">Who</th>
                  <th scope="col" className="px-5 py-2 font-medium">Kind</th>
                  <th scope="col" className="px-5 py-2 font-medium">What was opened</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td className="px-5 py-2 whitespace-nowrap text-ps-label">{formatDateTime(r.created_at)}</td>
                    <td className="px-5 py-2 text-ps-body">
                      {r.reader_email ?? "A member who has since left"}
                      {r.reader_role ? <span className="text-ps-hint"> · {r.reader_role}</span> : null}
                    </td>
                    <td className="px-5 py-2 text-ps-body">{KIND_LABEL[r.kind] ?? r.kind}</td>
                    <td className="px-5 py-2 text-ps-body">{r.what}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="px-5 py-3 flex items-center justify-between border-t border-ps-border">
            <p className="text-xs text-ps-label">
              {total === null ? `Showing ${rows.length}; the total could not be read.` : `Showing ${rows.length} of ${total}.`}
            </p>
            {total !== null && rows.length < total && (
              <button type="button" onClick={() => { if (!loadingMore) void read(clientId, rows.length); }}
                      disabled={loadingMore}
                      className="text-xs border border-ps-border text-ps-label px-3 py-1.5 rounded-md hover:bg-ps-bg disabled:opacity-40">
                {loadingMore ? "Loading…" : "Load more"}
              </button>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

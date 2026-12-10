"use client";

import { useState, useEffect, useCallback } from "react";
import { AlertTriangle, Building2, FileText, TrendingUp } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { getSupabaseClient } from "@/lib/supabase/client";
import { PageHeader } from "@/components/ui/page-header";
import { formatDate } from "@/lib/dates/format";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";
import { SectionPlaceholder } from "@/components/ui/page-frame";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function apiFetch(path: string, opts?: RequestInit) {
  const {
    data: { session },
  } = await getSupabaseClient().auth.getSession();
  const token = session?.access_token ?? "";
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  // A failed status is read by lib/api's `errorMessage`, the one reader of a refusal: FastAPI's `{detail}` carries no `error`, so the
  // server's sentence was lost and the screen said its own fallback or nothing (POST-A-650).
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

// ─── Types ────────────────────────────────────────────────────────────────────

interface Loan {
  id: string;
  client_id: string;
  entity_id: string;
  loan_type: string;
  principal_paise: number;
  interest_rate: number;
  sanction_date: string | null;
  due_date: string | null;
  section_185_flagged: boolean;
  section_186_flagged: boolean;
  notes: string | null;
}

interface Property {
  id: string;
  client_id: string;
  entity_id: string | null;
  address: string;
  property_type: string;
  cost_paise: number;
  annual_rent_paise: number;
  acquisition_date: string | null;
}

interface CrossClientMatch {
  id: string;
  entity_id: string;
  client_id_a: string;
  client_id_b: string;
  match_type: string;
  match_value: string;
  reviewed: boolean;
  confirmed: boolean | null;
}

interface ApiResponse<T> {
  success: boolean;
  data: T;
  error: string | null;
}

type Tab = "loans" | "properties" | "cross-client";

// ─── Helpers ──────────────────────────────────────────────────────────────────

function formatPaise(paise: number): string {
  // All amounts are integer paise — convert to rupees for display only
  const rupees = Math.floor(paise / 100);
  if (rupees >= 1_00_00_000) {
    return `₹${(rupees / 1_00_00_000).toFixed(2)} Cr`;
  }
  if (rupees >= 1_00_000) {
    return `₹${(rupees / 1_00_000).toFixed(2)} L`;
  }
  return `₹${rupees.toLocaleString("en-IN")}`;
}

const LOAN_TYPE_LABELS: Record<string, string> = {
  to_director: "To Director",
  from_director: "From Director",
  inter_company: "Inter-Company",
  other: "Other",
};

const PROPERTY_TYPE_COLORS: Record<string, string> = {
  residential: "bg-blue-100 text-blue-700",
  commercial: "bg-violet-100 text-violet-700",
  land: "bg-emerald-100 text-emerald-700",
  industrial: "bg-orange-100 text-orange-700",
};

// ─── Component ────────────────────────────────────────────────────────────────

export default function RelationshipIntelligencePage() {
  const [activeTab, setActiveTab] = useState<Tab>("loans");
  const [loans, setLoans] = useState<Loan[]>([]);
  // The Section 185 count is the SERVER's answer (its own report of flagged loans), not a filter run here: the browser
  // counted `section_185_flagged` itself while the report route sat unused (POST-A-156). null = not read; "error" = tried and
  // failed, which is said on screen and never shown as "none".
  const [sec185, setSec185] = useState<{ count: number; total_principal_paise: number } | null | "error">(null);
  const [properties, setProperties] = useState<Property[]>([]);
  const [crossMatches, setCrossMatches] = useState<CrossClientMatch[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadLoans = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res: ApiResponse<Loan[]> = await apiFetch(
        "/api/relationships/loans"
      );
      if (!res.success) throw new Error(res.error ?? "Failed to load loans");
      setLoans(res.data ?? []);
      try {
        const report: ApiResponse<{ count: number; total_principal_paise: number }> = await apiFetch(
          "/api/relationships/loans/section-185-report"
        );
        setSec185(report.success && report.data ? report.data : "error");
      } catch {
        setSec185("error");
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load loans");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadProperties = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res: ApiResponse<Property[]> = await apiFetch(
        "/api/relationships/properties"
      );
      if (!res.success)
        throw new Error(res.error ?? "Failed to load properties");
      setProperties(res.data ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load properties");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadCrossMatches = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res: ApiResponse<CrossClientMatch[]> = await apiFetch(
        "/api/relationships/cross-client-matches"
      );
      if (!res.success)
        throw new Error(res.error ?? "Failed to load cross-client matches");
      setCrossMatches(res.data ?? []);
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "Failed to load cross-client matches"
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (activeTab === "loans") loadLoans();
    else if (activeTab === "properties") loadProperties();
    else if (activeTab === "cross-client") loadCrossMatches();
  }, [activeTab, loadLoans, loadProperties, loadCrossMatches]);

  const sec185Count = sec185 !== null && sec185 !== "error" ? sec185.count : null;
  // There is deliberately no transfer-pricing flag on this screen. It used to count every "inter-company" loan of ₹1 crore or
  // more and say IT Act s.92 requires transfer pricing documentation for it, which asserts a statutory consequence about a
  // fact the record does not hold (whether the other party is a non-resident associated enterprise, so whether it is an
  // international transaction at all) on a threshold nobody had confirmed from the primary text. See POST-A-262.

  const tabs: { key: Tab; label: string; icon: React.ReactNode; count?: number }[] = [
    {
      key: "loans",
      label: "Loan Intelligence",
      icon: <AlertTriangle size={14} />,
      count: sec185Count ?? undefined,
    },
    {
      key: "properties",
      label: "Properties",
      icon: <Building2 size={14} />,
    },
    {
      key: "cross-client",
      label: "Cross-Client Links",
      icon: <TrendingUp size={14} />,
      count: crossMatches.filter((m) => !m.reviewed).length,
    },
  ];

  return (
    <div className="p-6 space-y-5 bg-ps-bg min-h-full">
      {/* Header */}
      <PageHeader
        icon={<FileText size={20} />}
        title="Relationship Intelligence"
        subtitle="Loans (Sec 185/186), properties, and cross-client entity links"
      />

      {/* Tabs */}
      <div className="flex gap-1 border-b border-gray-200 ps-tabs">
        {tabs.map((tab) => (
          <button
            key={tab.key}
            onClick={() => setActiveTab(tab.key)}
            className={`flex items-center gap-1.5 px-4 py-2.5 text-sm font-medium border-b-2 transition-colors ${
              activeTab === tab.key
                ? "border-brand text-brand"
                : "border-transparent text-gray-500 hover:text-gray-700"
            }`}
          >
            {tab.icon}
            {tab.label}
            {tab.count !== undefined && tab.count > 0 && (
              <span className="ml-1 bg-red-100 text-red-600 text-xs rounded-full px-1.5 py-0.5 leading-none">
                {tab.count}
              </span>
            )}
          </button>
        ))}
      </div>

      {loading && (
        <SectionPlaceholder label="Loading relationship intelligence" rows={6} cols={6} />
      )}

      {error && (
        <Card role="alert" className="bg-state-problem-surface border-state-problem-border">
          <CardContent className="p-4 text-sm text-state-problem">{error}</CardContent>
        </Card>
      )}

      {/* ── Loans Tab ─────────────────────────────────────────────────────── */}
      {!loading && !error && activeTab === "loans" && (
        <div className="space-y-4">
          {/* Section 185 alert banner */}
          {sec185 === "error" && (
            <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3 text-xs text-amber-800">
              The Section 185 report could not be read, so this screen cannot say whether any loan is flagged. The loans below
              still show the flag the server recorded on each.
            </div>
          )}
          {sec185Count !== null && sec185Count > 0 && (
            <div className="flex items-start gap-3 bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3">
              <AlertTriangle size={16} className="text-state-attention mt-0.5 shrink-0" />
              <div>
                <p className="text-sm font-medium text-amber-800">
                  Section 185 Alert — {sec185Count} loan
                  {sec185Count !== 1 ? "s" : ""} to director(s) detected
                </p>
                <p className="text-xs text-state-attention mt-0.5">
                  Companies Act Sec 185 prohibits loans to directors without
                  special resolution. CA review required before any action.
                </p>
              </div>
            </div>
          )}

          {loans.length === 0 ? (
            <div className="text-center py-16 text-ps-hint text-sm">
              No loans recorded yet.
            </div>
          ) : (
            <Card className="bg-white border-gray-200 shadow-sm">
              <CardContent className="p-0">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-gray-500 border-b border-gray-200">
                      <th className="px-5 py-3 text-left font-medium">Type</th>
                      <th className="px-3 py-3 text-left font-medium">Principal</th>
                      <th className="px-3 py-3 text-left font-medium">Rate</th>
                      <th className="px-3 py-3 text-left font-medium">Sanction Date</th>
                      <th className="px-3 py-3 text-left font-medium">Flags</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {loans.map((loan) => (
                      <tr
                        key={loan.id}
                        className={
                          loan.section_185_flagged
                            ? "bg-state-attention-surface/40"
                            : "hover:bg-gray-50"
                        }
                      >
                        <td className="px-5 py-3 text-gray-800 font-medium">
                          {LOAN_TYPE_LABELS[loan.loan_type] ?? loan.loan_type}
                        </td>
                        <td className="px-3 py-3 font-mono text-gray-700">
                          {formatPaise(loan.principal_paise)}
                        </td>
                        <td className="px-3 py-3 text-gray-600">
                          {loan.interest_rate}%
                        </td>
                        <td className="px-3 py-3 text-gray-500 text-xs">
                          {formatDate(loan.sanction_date)}
                        </td>
                        <td className="px-3 py-3">
                          <div className="flex gap-1 flex-wrap">
                            {loan.section_185_flagged && (
                              <Badge className="bg-state-attention-surface text-state-attention text-3xs">
                                Sec 185
                              </Badge>
                            )}
                            {loan.section_186_flagged && (
                              <Badge className="bg-orange-100 text-orange-700 text-3xs">
                                Sec 186
                              </Badge>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          )}
        </div>
      )}

      {/* ── Properties Tab ────────────────────────────────────────────────── */}
      {!loading && !error && activeTab === "properties" && (
        <div className="space-y-3">
          {properties.length === 0 ? (
            <div className="text-center py-16 text-ps-hint text-sm">
              No properties recorded yet.
            </div>
          ) : (
            properties.map((prop) => (
              <Card key={prop.id} className="bg-white border-gray-200 shadow-sm">
                <CardContent className="p-4">
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-gray-800 font-medium truncate">
                          {prop.address}
                        </span>
                        <Badge
                          className={
                            PROPERTY_TYPE_COLORS[prop.property_type] ??
                            "bg-gray-100 text-gray-600"
                          }
                        >
                          {prop.property_type}
                        </Badge>
                      </div>
                      <div className="flex gap-4 mt-2 text-xs text-gray-500">
                        <span>
                          Cost:{" "}
                          <span className="font-mono text-gray-700">
                            {formatPaise(prop.cost_paise)}
                          </span>
                        </span>
                        <span>
                          Annual Rent:{" "}
                          <span className="font-mono text-gray-700">
                            {formatPaise(prop.annual_rent_paise)}
                          </span>
                        </span>
                        {prop.acquisition_date && (
                          <span>Acquired: {formatDate(prop.acquisition_date)}</span>
                        )}
                      </div>
                    </div>
                  </div>
                </CardContent>
              </Card>
            ))
          )}
        </div>
      )}

      {/* ── Cross-Client Tab ──────────────────────────────────────────────── */}
      {!loading && !error && activeTab === "cross-client" && (
        <div className="space-y-3">
          {crossMatches.length === 0 ? (
            <div className="text-center py-16 text-ps-hint text-sm">
              No cross-client entity links found.
            </div>
          ) : (
            crossMatches.map((m) => (
              <Card key={m.id} className="bg-white border-gray-200 shadow-sm">
                <CardContent className="p-4">
                  <div className="flex items-center justify-between gap-4">
                    <div>
                      <p className="text-sm font-medium text-gray-800">
                        PAN{" "}
                        <span className="font-mono">{m.match_value}</span>{" "}
                        appears in multiple clients
                      </p>
                      <p className="text-xs text-gray-500 mt-0.5">
                        Client A: <span className="font-mono">{m.client_id_a}</span>
                        {" "}&rarr;{" "}
                        Client B: <span className="font-mono">{m.client_id_b}</span>
                      </p>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <Badge className="capitalize bg-gray-100 text-gray-600 text-3xs">
                        {m.match_type}
                      </Badge>
                      {m.reviewed ? (
                        <Badge
                          className={
                            m.confirmed
                              ? "bg-emerald-100 text-emerald-700"
                              : "bg-state-problem-surface text-state-problem"
                          }
                        >
                          {m.confirmed ? "Confirmed" : "Rejected"}
                        </Badge>
                      ) : (
                        <Badge className="bg-yellow-100 text-yellow-700">
                          Pending Review
                        </Badge>
                      )}
                    </div>
                  </div>
                </CardContent>
              </Card>
            ))
          )}
        </div>
      )}
    </div>
  );
}

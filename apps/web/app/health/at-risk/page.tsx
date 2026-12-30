"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { AlertTriangle } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { getSupabaseClient } from "@/lib/supabase/client";
import { formatDate } from "@/lib/dates/format";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Callout } from "@/components/ui/callout";
import { PageHeader } from "@/components/ui/page-header";
import { gradeBadgeClass, gradeOf, scoreTextClass } from "@/lib/health/vocabulary";
import { selectAll } from "@/lib/supabase/selectAll";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

interface ClientScore { id: string; client_id: string; client_name?: string; overall_score: number; health_grade: string | null; is_at_risk: boolean; is_critical?: boolean; last_calculated_at?: string; }


export default function AtRiskClientsPage() {
  const [clients, setClients] = useState<ClientScore[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        // Direct Supabase, not /api/health/scores?is_at_risk=true — plain
        // firm-scoped filtered select (routers/health.py:list_scores).
        // RLS (health_scores_assignment_scope, migration 084) enforces the
        // same can_access_client() assignment scoping list_scores applies
        // in Python via filter_by_client() — verified against the live DB.
        const supabase = getSupabaseClient();
        const { data, error: sbError } = await selectAll(() => supabase
          .from("health_scores")
          .select("id, client_id, client_name, overall_score, health_grade, is_at_risk, is_critical, last_calculated_at")
          .eq("is_at_risk", true)
          .eq("is_critical", false)
          .order("overall_score")
          .order("id"));
        if (sbError) throw sbError;
        // Exactly the clients the health engine flags at risk and not critical: the Health dashboard route lists the same
        // two flags, and the executive dashboard and the assistant count by them. This page used to drop anything under 40
        // and say "40-59", while the engine's own band is 35-49, so a client scoring 38 was at risk everywhere but here.
        setClients((data as ClientScore[]) ?? []);
      } catch (e) { setError(e instanceof Error ? e.message : "Failed"); }
      finally { setLoading(false); }
    })();
  }, []);

  const list = useList(clients, {
    client: (c) => c.client_name ?? c.client_id,
    score: (c) => c.overall_score,
    grade: (c) => gradeOf(c.health_grade, c.overall_score),
    calculated: (c) => c.last_calculated_at,
  });
  return (
    <div className="p-4 sm:p-6 space-y-5 bg-ps-bg min-h-full">
      <PageHeader
        icon={<AlertTriangle size={20} className="text-state-attention" />}
        title="At-Risk Clients"
        subtitle="Clients the health engine marks At Risk — monitor closely"
      />
      {error && <Callout tone="problem">{error}</Callout>}
      {loading ? (
        <TableSkeleton cols={5} rows={3} />
      ) : clients.length === 0 ? (
        <Card className="bg-white border-ps-border shadow-sm"><CardContent className="py-12 text-center"><p className="text-sm text-ps-hint">No at-risk clients</p></CardContent></Card>
      ) : (
        <Card className="bg-white border-ps-border shadow-sm">
          <CardContent className="p-0">
            <ListSearch list={list} label="Search the clients" of="the practice" />
            <div className="ps-table-scroll">
              <table className="w-full text-sm">
                <thead><tr className="text-xs text-ps-label border-b border-ps-border bg-ps-bg">
                  <SortTh list={list} by="client" className="px-5 py-3 text-left font-medium">Client</SortTh>
                  <SortTh list={list} by="score" className="px-3 py-3 text-left font-medium">Score</SortTh>
                  <SortTh list={list} by="grade" className="px-3 py-3 text-left font-medium">Grade</SortTh>
                  <SortTh list={list} by="calculated" className="px-3 py-3 text-left font-medium">Last Calculated</SortTh>
                  <th className="px-3 py-3 text-left font-medium"></th>
                </tr></thead>
                <tbody className="divide-y divide-ps-border">
                  {list.rows.map((c) => (
                    <tr key={c.id} className="hover:bg-brand-light/10">
                      <td className="px-5 py-3 text-ps-ink text-xs font-medium">{c.client_name ?? c.client_id.slice(0,12)}</td>
                      <td className="px-3 py-3"><span className={`font-bold ${scoreTextClass(c.overall_score)}`}>{c.overall_score}</span><span className="text-xs text-ps-hint">/100</span></td>
                      <td className="px-3 py-3"><Badge className={`text-3xs ${gradeBadgeClass(gradeOf(c.health_grade, c.overall_score))}`}>{gradeOf(c.health_grade, c.overall_score)}</Badge></td>
                      <td className="px-3 py-3 text-ps-hint text-xs">{formatDate(c.last_calculated_at)}</td>
                      <td className="px-3 py-3"><Link href={`/health/${c.client_id}`} className="text-xs text-brand hover:text-brand/70 hover:underline">View →</Link></td>
                    </tr>
                  ))}

                  <NoMatchRow list={list} span={5} />
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

"use client";

/** The UDIN of a signed set of statements: typed from ICAI's portal, kept with the year and printed on the statements. The server
 *  judges its shape and says what is wrong with it; nothing here makes one. */
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectOrNull } from "@/lib/api/shape";
import { yearEndApi, type YearEndEngagement } from "@/lib/api/yearEnd";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/dates/format";

export function UdinBox({ engagementId, recorded, recordedAt, onSaved }: {
  engagementId: string; recorded: string | null; recordedAt: string | null; onSaved: (engagement: YearEndEngagement) => void;
}) {
  const { can } = usePermissions();
  const [typed, setTyped] = useState(recorded ?? "");
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { setTyped(recorded ?? ""); }, [recorded]);

  async function save() {
    setProblem(null);
    try {
      const res = await yearEndApi.recordUdin(engagementId, typed.trim() || null);
      const saved = res.success ? objectOrNull<YearEndEngagement>(res.data) : null;
      if (!saved) throw new Error(res.error ?? "The UDIN was not saved.");
      onSaved(saved);
    } catch (e) {
      setProblem(failureSentence(e, "The UDIN was not saved.", "write"));
    }
  }

  return (
    <section className="space-y-3 rounded-xl border border-ps-border bg-white p-4 shadow-sm" aria-label="UDIN of the signed statements">
      <div>
        <h3 className="text-xs font-semibold text-ps-body">UDIN</h3>
        <p className="mt-0.5 text-xs text-ps-label">
          The member who signs takes this number from ICAI&apos;s UDIN portal. Record it here and it is printed on the statements you generate after that.
        </p>
      </div>
      {can("year_end", "write") ? (
        <div className="flex flex-wrap items-center gap-2">
          <Input aria-label="UDIN" size="sm" className="w-56 font-mono" value={typed} onChange={(e) => setTyped(e.target.value)} />
          <Button size="sm" variant="outline" disabled={typed.trim() === (recorded ?? "")} onClick={() => save()}>
            {recorded && !typed.trim() ? "Take it off" : "Save"}
          </Button>
        </div>
      ) : <p className="font-mono text-xs text-ps-ink">{recorded ?? "Not recorded"}</p>}
      {recorded && recordedAt && <p className="text-xs text-ps-hint">Recorded on {formatDate(recordedAt)}.</p>}
      {problem && <Callout tone="problem">{problem}</Callout>}
    </section>
  );
}

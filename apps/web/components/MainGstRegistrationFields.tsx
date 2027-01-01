"use client";

import { useEffect, useState } from "react";
import { DateInput } from "@/components/ui/date-input";
import { Select } from "@/components/ui/field";
import { api, type GstRegistrationKinds } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import type { CreateClientInput } from "@/lib/data/clients";
import type { useDateProblems } from "@/lib/dates/useDateProblems";

const LABEL = "block text-xs font-medium text-ps-body mb-1";

const pretty = (v: string) => { const s = v.replace(/_/g, " ").trim(); return s ? s[0].toUpperCase() + s.slice(1) : v; };

/** What the client's MAIN GST registration is, and the days it began and ended. The additional registrations are kept on GST > Registrations; the main one is
 *  the client's own GSTIN, so it is recorded here. Its type (POST-A-900) and its end date (POST-A-851) had no box on any screen: a composition dealer with one
 *  GSTIN could not be recorded as one, so its CMP-08 and GSTR-4 were never offered. The server's list of types is the only one there is. */
export function MainGstRegistrationFields({ form, set, watch, editing }: {
  form: Pick<CreateClientInput, "gst_registration_type" | "composition_category" | "gst_registration_date" | "gst_registration_end_date">;
  set: (field: keyof CreateClientInput, value: string) => void;
  watch: ReturnType<typeof useDateProblems>["watch"];
  editing: boolean;
}) {
  const [kinds, setKinds] = useState<GstRegistrationKinds | null>(null);
  const [unread, setUnread] = useState(false);
  useEffect(() => {
    let alive = true;
    api.clientGstRegistrations.kinds()
      .then((r) => { if (alive && r.success && r.data) setKinds(objectWithLists<GstRegistrationKinds>(r.data, "registration_types", "composition_categories")); else if (alive) setUnread(true); })
      .catch(() => { if (alive) setUnread(true); });   // the boxes keep the value already recorded, which is the one option they then hold
    return () => { alive = false; };
  }, []);

  const type = form.gst_registration_type || "";
  const offered = kinds?.registration_types ?? [];
  const chosen = offered.find((t) => t.value === type);
  const types = offered.length ? offered.map((t) => t.value) : type ? [type] : [];
  const category = form.composition_category ?? "";
  const categories = (kinds?.composition_categories ?? []).filter((c) => c.offered !== false || c.value === category);

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 max-sm:grid-cols-1">
        <div>
          <label htmlFor="client-gst-registration-type" className={LABEL}>GST registration type</label>
          <Select id="client-gst-registration-type" value={type} onChange={(e) => set("gst_registration_type", e.target.value)} className="border-ps-border-strong">
            {!type && <option value="">Choose</option>}
            {types.map((t) => <option key={t} value={t}>{pretty(t)}</option>)}
          </Select>
          {unread && <p role="alert" className="mt-1 text-xs text-state-problem">The list of registration types could not be read, so none can be chosen here. Close this form and open it again.</p>}
          {chosen?.other_return_form ? <p className="mt-1 text-xs text-ps-label">{chosen.other_return_form}. No GSTR-1 or GSTR-3B is prepared for it.</p> : null}
        </div>
        {chosen?.files_cmp08 ? (
          <div>
            <label htmlFor="client-composition-category" className={LABEL}>Which section 10 rate applies</label>
            <Select id="client-composition-category" value={category} onChange={(e) => set("composition_category", e.target.value)} className="border-ps-border-strong">
              <option value="">Not recorded yet</option>
              {categories.map((c) => <option key={c.value} value={c.value}>{c.label ?? pretty(c.value)} ({(c.rate_bps / 100).toFixed(0)}%)</option>)}
            </Select>
          </div>
        ) : null}
      </div>
      <div>
        <label htmlFor="client-gst-registration-date" className={LABEL}>GST registration effective from (optional)</label>
        <DateInput className="py-1.5 w-auto" id="client-gst-registration-date" aria-label="GST registration effective from"
          value={form.gst_registration_date ?? ""}
          onChange={(v) => set("gst_registration_date", v)}
          onStateChange={watch("gst_registration_date", "GST registration effective from")} />
        <p className="mt-1 text-xs text-ps-label">
          No GST return is put on the calendar for a month that ended before this day. Left blank, the whole year is.
        </p>
      </div>
      {editing ? (
        <div>
          <label htmlFor="client-gst-registration-end-date" className={LABEL}>GST registration ended on (only if it was cancelled or surrendered)</label>
          <DateInput className="py-1.5 w-auto" id="client-gst-registration-end-date" aria-label="GST registration ended on"
            value={form.gst_registration_end_date ?? ""}
            notBefore={form.gst_registration_date || null}
            onChange={(v) => set("gst_registration_end_date", v)}
            onStateChange={watch("gst_registration_end_date", "GST registration ended on")} />
          <p className="mt-1 text-xs text-ps-label">
            The last returns can then be recorded as filed before their period ends. Later periods come off the calendar, except one somebody has
            already worked on.
          </p>
        </div>
      ) : null}
    </div>
  );
}
